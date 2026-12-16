# -*- coding: utf-8 -*-
"""spawn 场景（Windows/Linux 通用，默认 spawn）。

两种"参数扫描"任务切法，总工作量完全相同（16 个参数组合 × 300 只股票）：
  --mode all    : 每个 worker load 整个股票池，按【参数组合】切分（W 个 worker 各跑 16/W 个组合）
  --mode subset : 每个 worker 只 load 自己那份【股票分片】（300/W 只），每个 worker 跑全部 16 个组合
"""
import argparse
import json
import time
from multiprocessing import get_context

import bench_common as bc


def _worker(task):
    wid, combos_w, stocks_w = task
    load_secs = bc.do_load(stocks_w)
    rss = bc.peak_rss_mb()
    t0 = time.perf_counter()
    res = [bc.run_combo((c, stocks_w)) for c in combos_w]
    comp = time.perf_counter() - t0
    return {'wid': wid, 'load_secs': load_secs, 'rss_mb': rss,
            'comp_secs': round(comp, 3), 'results': res}


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('--mode', choices=['all', 'subset'], required=True)
    ap.add_argument('--workers', type=int, required=True)
    ap.add_argument('--repeat', type=int, default=1)
    ap.add_argument('--tag', default='')
    args = ap.parse_args()

    pool = bc.load_pool()
    cs = bc.combos()
    W = args.workers
    ctx = get_context('spawn')

    if args.mode == 'all':
        tasks = [(i, cs[i::W], pool) for i in range(W)]
    else:
        parts = bc.shards(pool, W)
        tasks = [(i, cs, parts[i]) for i in range(W)]

    for rep in range(args.repeat):
        t0 = time.perf_counter()
        with ctx.Pool(W) as p:
            out = p.map(_worker, tasks)
        wall = time.perf_counter() - t0

        allres = [r for o in out for r in o['results']]
        rss_list = [o['rss_mb'] for o in out if o['rss_mb'] is not None]
        row = {
            'scenario': f'spawn_{args.mode}' + (f'_{args.tag}' if args.tag else ''),
            'workers': W,
            'repeat': rep,
            'wall_secs': round(wall, 2),
            'load_secs_list': [o['load_secs'] for o in out],
            'load_secs_max': max(o['load_secs'] for o in out),
            'comp_secs_list': [o['comp_secs'] for o in out],
            'comp_secs_max': max(o['comp_secs'] for o in out),
            'rss_mb_list': rss_list,
            'rss_mb_max': max(rss_list) if rss_list else None,
            'rss_mb_sum': round(sum(rss_list), 1) if rss_list else None,
            **bc.digest_of(allres),
        }
        bc.append_result(row)
        print(json.dumps(row, ensure_ascii=False))


if __name__ == '__main__':
    main()