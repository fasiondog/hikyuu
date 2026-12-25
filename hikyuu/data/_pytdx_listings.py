"""Merge exchange listings without deleting or guessing missing securities."""
import datetime
import re

import akshare as ak

from hikyuu.data.common import (
    MARKET, STOCKTYPE, get_a_stktype_list, get_fund_code_name_list,
    get_index_code_name_list, get_stk_code_name_list, get_stktype_list,
)
from hikyuu.data.common_clickhouse import from_ch_timestamp, get_codepre_list
from hikyuu.util import hku_warn


COLUMNS = ('market', 'code', 'name', 'type', 'valid', 'startDate', 'endDate')
_SELECT = 'SELECT ' + ', '.join(COLUMNS) + ' FROM hku_base.stock'
_STOCKS = set(get_a_stktype_list()) - {STOCKTYPE.INDEX}
_FUNDS = {STOCKTYPE.FUND, STOCKTYPE.ETF}


def _existing(connect):
    # Include unselected types: a second row of another type is still a duplicate.
    known = {}
    for row in connect.query(_SELECT).result_rows:
        key = row[0].strip().upper(), row[1].strip()
        if key in known:
            if known[key] is not None:
                reason = '重复' if known[key] == tuple(row) else '冲突'
                hku_warn("{}{} 证券记录{}，保留原行，跳过更新", *key, reason)
            known[key] = None
        else:
            known[key] = tuple(row)
    return known


def _update(connect, old, new):
    if old == new:
        return
    params = dict(zip(COLUMNS, new))
    params.update(zip(('old_name', 'old_type', 'old_valid', 'old_start', 'old_end'), old[2:]))
    connect.command(
        'ALTER TABLE hku_base.stock UPDATE name=%(name)s, type=%(type)s, valid=%(valid)s, '
        'startDate=%(startDate)s, endDate=%(endDate)s WHERE market=%(market)s AND code=%(code)s '
        'AND name=%(old_name)s AND type=%(old_type)s AND valid=%(old_valid)s '
        'AND startDate=%(old_start)s AND endDate=%(old_end)s',
        parameters=params, settings={'mutations_sync': 1})
    rows = connect.query(_SELECT + ' WHERE market=%(market)s AND code=%(code)s LIMIT 2',
                         parameters=dict(zip(COLUMNS[:2], old[:2]))).result_rows
    if len(rows) != 1 or tuple(rows[0]) != new:
        raise RuntimeError(f'{old[0]}{old[1]} 证券信息更新后核对不符')


def _names(rows, market=None):
    names = {}
    for row in rows:
        key = str(row.get('market_code', '')) if market is None else market + str(row.get('code', '')).strip()
        name = str(row.get('name', '')).strip()
        if not re.fullmatch(r'(SH|SZ|BJ)[0-9]{6}', key) or name.lower() in ('', 'nan', 'none', 'null', '--'):
            continue
        pair = key[:2], key[2:]
        if names.setdefault(pair, name) != name:
            hku_warn("{} 名单名称冲突，跳过", key)
            names[pair] = None
    return {key: name for key, name in names.items() if name}


def _delisted(market):
    if market == MARKET.SH:
        frame, column = ak.stock_info_sh_delist(), '公司代码'
    elif market == MARKET.SZ:
        frame, column = ak.stock_info_sz_delist('终止上市公司'), '证券代码'
    else:
        return set()
    return set() if frame.empty else {str(code).strip() for code in frame[column].dropna()}


def _merge(connect, names, allowed, rules, delisted=()):
    known = _existing(connect)
    today = int(datetime.date.today().strftime('%Y%m%d'))
    new_rows = []
    for (market, code), name in names.items():
        key = market, code
        kind = next((kind for prefix, kind in rules if code.startswith(prefix)), None)
        if key in known:
            old = known[key]
            if not old or old[3] not in allowed:
                continue
            # A missing rule does not justify changing a known security's type.
            kind = kind if kind in allowed else old[3]
            _update(connect, old, (*old[:2], name, kind, 1, old[5], 99999999))
        elif kind in allowed:
            new_rows.append((market, code, name, kind, 1, today, 99999999))
    for key in delisted:
        old = known.get(key)
        if old and old[3] in allowed and old[4] and key not in names:
            _update(connect, old, (*old[:4], 0, *old[5:]))
    if new_rows:
        connect.insert('hku_base.stock', new_rows, column_names=COLUMNS)
    return len(new_rows)


def import_index_name(connect):
    """Refresh listed indices and keep the original start date on reactivation."""
    names = _names(get_index_code_name_list())
    if names:
        _merge(connect, names, {STOCKTYPE.INDEX}, [('', STOCKTYPE.INDEX)])
    return len(names)


def import_stock_name(connect, api, market, quotations=None):
    """Return the number of new securities. Missing names never imply delisting."""
    if market not in (MARKET.SH, MARKET.SZ, MARKET.BJ):
        raise ValueError('未知市场')
    selected = set(get_stktype_list(quotations))
    rules = get_codepre_list(connect, market, quotations)
    count = 0
    for group, fetch in ((_STOCKS, get_stk_code_name_list), (_FUNDS, get_fund_code_name_list)):
        allowed = group & selected
        if not allowed or (group == _FUNDS and market == MARKET.BJ):
            continue
        try:
            names = _names(fetch(market), market)
        except Exception as exc:
            hku_warn("{} 名单读取异常 {}", market, type(exc).__name__)
            names = {}
        if not names:
            hku_warn("{} {} 名单不可用，保留原状态", market, "基金" if group == _FUNDS else "股票")
            continue
        delisted = set()
        if group == _STOCKS:
            try:
                delisted = {(market, code) for code in _delisted(market)}
            except Exception as exc:
                hku_warn("{} 退市名单不可用 {}", market, type(exc).__name__)
        count += _merge(connect, names, allowed, rules, delisted)
    return count


def update_stock_info(connect, market):
    """Refresh coverage dates without mutating duplicate master rows."""
    known = _existing(connect)
    rows = connect.query(
        'SELECT code, toUInt32(min(date)), toUInt32(max(date)) FROM hku_data.day_k '
        'WHERE market=%(market)s GROUP BY code', parameters={'market': market}).result_rows
    for code, first, last in rows:
        old = known.get((market, code))
        if not old:
            continue
        start, end = from_ch_timestamp(first).ymd, from_ch_timestamp(last).ymd
        if (old[4] and old[5] != start) or (not old[4] and old[6] != end):
            _update(connect, old, (*old[:5], start, 99999999 if old[4] else end))
        if code == {MARKET.SH: '000001', MARKET.SZ: '399001', MARKET.BJ: '830799'}.get(market):
            connect.command('ALTER TABLE hku_base.market UPDATE lastDate=%(end)s WHERE market=%(market)s',
                            parameters={'market': market, 'end': end})
