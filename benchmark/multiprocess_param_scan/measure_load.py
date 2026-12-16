# -*- coding: utf-8 -*-
"""量一下 load_hikyuu 的规模效应：1 只 / 75 只 / 全 300 只。"""
import json
import os
import sys
import time

import hikyuu
import psutil
import bench_common as bc

BENCH = os.path.dirname(os.path.abspath(__file__))
pool = json.load(open(os.path.join(BENCH, 'pool.json'), encoding='utf-8'))

print('after import hikyuu: rss', round(psutil.Process().memory_info().rss / 1024 / 1024, 1), 'MB')

n = int(sys.argv[1]) if len(sys.argv) > 1 else len(pool)
stocks = pool[:n]
t0 = time.perf_counter()
hikyuu.load_hikyuu(stock_list=stocks, ktype_list=['day'],
                   load_history_finance=False, load_weight=False, start_spot=False)
dt = time.perf_counter() - t0
rss = psutil.Process().memory_info().rss / 1024 / 1024
print(f'n={n} load={dt:.3f}s rss={rss:.1f}MB peak={bc.peak_rss_mb()}MB')
print('first:', stocks[0], hikyuu.sm[stocks[0]].get_count(),
      'last:', stocks[-1], hikyuu.sm[stocks[-1]].get_count())