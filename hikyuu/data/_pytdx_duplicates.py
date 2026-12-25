"""Read-only recent duplicate warning shared by the ClickHouse import paths."""
from hikyuu.data.common_clickhouse import get_table
from hikyuu.util import hku_debug, hku_error, hku_warn


def warn_duplicate_dates(connect, market, kind):
    try:
        table = get_table(connect, market, '000001', kind)[0]
        rows = connect.query(
            'SELECT code, count(), sum(n) FROM ('
            f'SELECT code, date, count() AS n FROM {table} WHERE market=%(market)s '
            'AND date >= toInt32(toUnixTimestamp(now() - INTERVAL 5 DAY)) '
            'GROUP BY code, date HAVING count() > 1) GROUP BY code ORDER BY count() DESC, sum(n) DESC',
            parameters={'market': market}).result_rows
        if rows:
            hku_warn("{} {} 近 5 天出现重复数据，共 {} 只，{} 条", market, kind, len(rows), sum(r[2] for r in rows))
            for code, dates, records in rows[:20]:
                hku_warn("{}{} {} 个重复时间点，共 {} 条", market, code, dates, records)
        else:
            hku_debug("{} {} 近 5 天未发现重复数据", market, kind)
    except Exception as exc:
        hku_error("检查重复数据失败：{}", exc)
