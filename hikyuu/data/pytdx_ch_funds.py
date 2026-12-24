"""Corroborate listed funds for the ClickHouse security master."""
import datetime
from functools import lru_cache
import re

import akshare as ak
import pandas as pd

from hikyuu.data.common import MARKET, g_extra_fund_list
from hikyuu.util import hku_info, hku_warn, timeout


def _fund_frame(issues, label, fn, columns, **kwargs):
    """A failed or malformed directory contributes no listing evidence."""
    try:
        frame = getattr(ak, fn)(**kwargs)
        if frame.empty or not set(columns).issubset(frame.columns):
            raise ValueError("empty or incomplete directory")
        return frame
    except Exception as exc:
        issues.append(f"{label}名单不可用（{type(exc).__name__}），已保留原状态")
        hku_warn("基金目录 {} 不可用，AKShare {}，接口 {}，{}，保留原记录",
                 label, getattr(ak, '__version__', '?'), fn, type(exc).__name__)
        return pd.DataFrame(columns=columns)


def _fund_rows(frame, code_col, name_col, pattern):
    """Reject all ambiguous rows for a code within this source."""
    seen, conflicts = {}, set()
    for code, name in frame[[code_col, name_col]].dropna().itertuples(index=False, name=None):
        code, name = str(code).strip().upper(), str(name).strip()
        if not re.fullmatch(pattern, code) or name.lower() in ('', 'nan', 'none', '--', 'null'):
            continue
        if seen.setdefault(code, name) != name:
            conflicts.add(code)
    for code in conflicts:
        del seen[code]
    return seen


@timeout(60)
def _fund_directories(now):
    # NAV coverage and listing evidence serve different purposes.
    nav, listed = {}, {}
    issues = []
    sse_day = now
    for kind, pattern in [('ETF', r'(?:15[89]|5[123568][0-9])[0-9]{3}'),
                          ('LOF', r'(?:16|50)[0-9]{4}')]:
        frame = _fund_frame(issues, '同花顺' + kind, 'fund_etf_category_ths',
                            ['基金代码', '基金名称'], symbol=kind)
        entries = _fund_rows(frame, '基金代码', '基金名称', pattern)
        if not frame.empty and not entries:
            issues.append(f"同花顺{kind}名单没有可用代码")
        nav.update(entries)
        if kind == 'ETF' and '最新-交易日' in frame:
            # Without a date AKShare 1.18.64 requests 2025-01-15. Use the
            # predominant recent NAV date, never a future or ancient date.
            days = pd.to_datetime(frame['最新-交易日'], errors='coerce').dt.date.dropna()
            recent = [d for d in days if 0 <= (now - d).days <= 14]
            if recent:
                sse_day = pd.Series(recent).mode().max()

    sh = _fund_frame(issues, '上交所ETF', 'fund_etf_scale_sse', ['基金代码', '基金简称', '统计日期'],
                     date=sse_day.strftime('%Y%m%d'))
    if not sh.empty:
        if pd.to_datetime(sh['统计日期'], errors='coerce').dt.date.eq(sse_day).all():
            listed.update(_fund_rows(sh, '基金代码', '基金简称', r'5[123568][0-9]{4}'))
            if not listed:
                issues.append("上交所ETF名单没有可用代码")
            hku_info("上交所ETF统计日 {}，取得 {} 个代码", sse_day, len(listed))
        else:
            issues.append(f"上交所ETF统计日期与 {sse_day} 不符，未使用该名单")
            hku_warn("上交所ETF统计日期与请求 {} 不一致，忽略该批", sse_day)

    sz = _fund_frame(issues, '深交所上市基金', 'fund_etf_scale_szse',
                     ['基金代码', '基金简称', '基金类别', '上市日期'])
    if not sz.empty:
        dates = pd.to_datetime(sz['上市日期'], errors='coerce')
        for kind, pattern in [('ETF', r'15[89][0-9]{3}'), ('LOF', r'16[0-9]{4}')]:
            subset = sz[(sz['基金类别'] == kind) & (dates <= pd.Timestamp(now))]
            entries = _fund_rows(subset, '基金代码', '基金简称', pattern)
            if not entries:
                issues.append(f"深交所{kind}名单没有可用代码")
            listed.update(entries)

    # Shanghai LOFs and some money-market ETFs do not appear in its
    # ETF scale feed. Require corroboration for these secondary matches.
    for kind, pattern in [('封闭式基金', r'(?:SH50|SZ18)[0-9]{4}'),
                          ('LOF基金', r'SH50[0-9]{4}'), ('ETF基金', r'SH511[0-9]{3}')]:
        if kind != '封闭式基金' and not any(re.fullmatch(pattern, 'SH' + c) for c in nav):
            continue
        frame = _fund_frame(issues, '新浪' + kind, 'fund_etf_category_sina', ['代码', '名称'], symbol=kind)
        for symbol, name in _fund_rows(frame, '代码', '名称', pattern).items():
            code = symbol[2:]
            if kind == '封闭式基金' or code in nav or code in g_extra_fund_list[MARKET.SH]:
                listed.setdefault(code, name)
    # Scale files can continue to contain suspended ETFs. Require two
    # directories for ETF/LOF candidates, retaining the REIT directory.
    confirmed = {c: name for c, name in listed.items()
                 if c in nav or c in g_extra_fund_list[MARKET.SH] or c.startswith(('508', '18'))}
    return confirmed, tuple(issues)


@lru_cache(maxsize=1)
def _snapshot(today):
    # Publish only in the caller, even if a timed-out worker finishes later.
    try:
        return _fund_directories(today)
    except Exception as exc:
        issue = f"基金名单获取失败（{type(exc).__name__}），已保留原状态"
        hku_warn("{}", issue)
        return {}, (issue,)


def get_listed_funds(market, issues=None):
    if market not in (MARKET.SH, MARKET.SZ):
        return []
    listed, warnings = _snapshot(datetime.date.today())
    if issues is not None:
        issues.extend(msg for msg in warnings if msg not in issues)
    prefix = '5' if market == MARKET.SH else '1'
    return [dict(code=k, name=v) for k, v in listed.items() if k.startswith(prefix)]
