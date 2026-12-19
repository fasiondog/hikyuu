# -*- coding: utf-8 -*-
"""fork 场景（POSIX only）：父进程 load 一次全市场，os.fork 出 W 个子进程 COW 共享已加载数据。

Linux:
    python bench_fork.py --workers 4
Windows 没有 fork —— 直接报错退出（在 Windows 上只有 spawn，见 bench_spawn.py）。
"""
import argparse
import json
import os
import pickle
import sys
import time

import bench_common as bc


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('--workers', type=int, required=True)
    ap.add_argument('--repeat', type=int, default=1)
    args = ap.parse_args()

    if not hasattr(os, 'fork'):
        sys.exit('os.fork 不可用（Windows）—— fork 场景只能在 POSIX 上跑')

    pool = bc.load_pool()
    cs = bc.combos()
    W = args.workers

    # 父进程先 load 整个股票池（只做一次）
    load_secs = bc.do_load(pool)
    parent_rss = bc.peak_rss_mb()
    parent_pss = bc.pss_mb()

    for rep in range(args.repeat):
        t0 = time.perf_counter()
        children = []
        for i in range(W):
            r, w = os.pipe()
            pid = os.fork()
            if pid == 0:
                # 子进程：继承父进程已加载的数据（COW）
                os.close(r)
                pss = bc.pss_mb()
                res = [bc.run_combo((c, pool)) for c in cs[i::W]]
                payload = pickle.dumps({'wid': i, 'pss_mb': pss, 'results': res})
                with os.fdopen(w, 'wb') as f:
                    f.write(payload)
                os._exit(0)
            os.close(w)
            children.append((pid, r, i))

        out = []
        for pid, r, i in children:
            with os.fdopen(r, 'rb') as f:
                out.append(pickle.loads(f.read()))
            os.waitpid(pid, 0)
        wall = time.perf_counter() - t0

        allres = [r for o in out for r in o['results']]
        pss_list = [o['pss_mb'] for o in out if o['pss_mb'] is not None]
        row = {
            'scenario': 'fork_all',
            'workers': W,
            'repeat': rep,
            'wall_secs': round(wall, 2),
            'load_secs_list': [load_secs],
            'load_secs_max': load_secs,
            'comp_secs_max': None,
            'parent_rss_mb': parent_rss,
            'parent_pss_mb': parent_pss,
            'child_pss_mb_list': pss_list,
            'child_pss_mb_sum': round(sum(pss_list), 1) if pss_list else None,
            **bc.digest_of(allres),
        }
        bc.append_result(row)
        print(json.dumps(row, ensure_ascii=False))


if __name__ == '__main__':
    main()