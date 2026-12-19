# -*- coding: utf-8 -*-
"""hikyuu 多进程参数扫描 benchmark —— 共用部分

对比三条"拿到数据"的路径（参数扫描本身的算法与工作量完全相同）：
  A) spawn_all      每个子进程各自 load_hikyuu(全部 A 股)
  B) spawn_subset   每个子进程只 load_hikyuu(本 benchmark 的股票池)
  C) fork_all       (POSIX) 父进程 load 一次，os.fork 子进程 COW 共享

测量：整体墙钟、每个 worker 的 load 耗时、每个 worker 的峰值内存(RSS/PSS)、
以及结果校验码（三条路必须给出完全相同的 digest）。

用法（由 bench_spawn.py / bench_fork.py 调用）：
  python bench_spawn.py --mode all --workers 4
  python bench_spawn.py --mode subset --workers 8
"""
import os
import json
import time

BENCH_DIR = os.path.dirname(os.path.abspath(__file__))
POOL_FILE = os.path.join(BENCH_DIR, 'pool.json')
RESULT_FILE = os.path.join(BENCH_DIR, 'results.jsonl')

START_DATE = 20190101
INIT_CASH = 100000.0

FAST_GRID = (5, 10, 15, 20)
SLOW_GRID = (30, 45, 60, 90)   # 16 个组合，能被 4 和 8 整除


def combos():
    return [(f, s) for f in FAST_GRID for s in SLOW_GRID]


def shards(pool, w):
    """把股票池切成 w 份（交错切，大小差 ≤1）。"""
    return [list(pool[i::w]) for i in range(w)]


def load_pool():
    with open(POOL_FILE, encoding='utf-8') as fp:
        return json.load(fp)


def peak_rss_mb():
    """返回本进程峰值内存，单位 MB（Windows 用 peak_wset，Linux 用 /proc）。"""
    try:
        import psutil
        info = psutil.Process().memory_info()
        peak = getattr(info, 'peak_wset', None)
        if peak is not None:
            return round(peak / 1024 / 1024, 1)
        return round(info.rss / 1024 / 1024, 1)
    except Exception:
        return None


def pss_mb():
    """Linux /proc/self/smaps_rollup 的 Pss（含共享页按比例分摊），MB。"""
    try:
        with open('/proc/self/smaps_rollup') as f:
            for line in f:
                if line.startswith('Pss:'):
                    return round(int(line.split()[1]) / 1024.0, 1)
    except Exception:
        return None
    return None


def do_load(pool=None):
    """pool=None → 全市场（stock_list='ALL'）；否则只 load 池内股票。返回耗时(s)。"""
    import hikyuu
    t0 = time.perf_counter()
    if pool is None:
        hikyuu.load_hikyuu(stock_list='ALL', ktype_list=['day'],
                           load_history_finance=False, load_weight=False, start_spot=False)
    else:
        hikyuu.load_hikyuu(stock_list=list(pool), ktype_list=['day'],
                           load_history_finance=False, load_weight=False, start_spot=False)
    return round(time.perf_counter() - t0, 3)


def run_combo(args):
    """跑一个 (fast, slow) 组合，返回 (combo, digest, n_trades)。"""
    import hikyuu
    from hikyuu import (crtTM, SYS_Simple, SG_Flex, EMA, CLOSE, Query,
                        MM_FixedCount, Datetime, TC_FixedA2017)
    combo, pool = args
    fast, slow = combo
    sm = hikyuu.sm
    q = Query(Datetime(START_DATE * 10000))
    d = 0.0
    nt = 0
    for code in pool:
        stk = sm[code]
        tm = crtTM(Datetime(START_DATE * 10000), init_cash=INIT_CASH, cost_func=TC_FixedA2017())
        sg = SG_Flex(EMA(CLOSE(), n=fast), slow_n=slow)
        mm = MM_FixedCount(100)
        sys_ = SYS_Simple(tm=tm, sg=sg, mm=mm)
        sys_.run(stk, q)
        d += tm.current_cash
        nt += len(tm.get_trade_list())
    return combo, round(d, 2), nt


def digest_of(results):
    """把 (combo, digest, nt) 按组合汇总（同一组合可能来自多个 worker 的股票分片），
    返回一个跨场景可比较的校验串。"""
    agg = {}
    for c, d, nt in results:
        key = (int(c[0]), int(c[1]))
        cur = agg.setdefault(key, [0.0, 0])
        cur[0] += float(d)
        cur[1] += int(nt)
    items = sorted((f, s, round(v[0], 2), v[1]) for (f, s), v in agg.items())
    h = 0
    for f, s, d, nt in items:
        h = (h * 1000003 + f * 131 + s * 17 + int(round(d * 100)) % 1000003 + nt) % (2 ** 61 - 1)
    return {'hash': h, 'n_combos': len(items), 'total_cash': round(sum(x[2] for x in items), 2),
            'total_trades': sum(x[3] for x in items)}


def append_result(row):
    with open(RESULT_FILE, 'a', encoding='utf-8') as fp:
        fp.write(json.dumps(row, ensure_ascii=False) + '\n')