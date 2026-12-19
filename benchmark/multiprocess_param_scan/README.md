# hikyuu 多进程参数扫描 benchmark

对比 hikyuu 3.0.3 做参数扫描时，几种多进程数据加载方式的开销（总工作量固定：16 个参数组合 × 300 只 A 股 = 4,800 次 `SYS_Simple.run`）。

## 场景

| 场景 | 做法 |
|---|---|
| 单进程基线 | load 一次，跑 16 个组合 |
| `spawn_all` | 每个 worker 各自 `load_hikyuu(整个股票池)`（300 只），按**参数组合**切（W 个 worker 各跑 16/W 个组合） |
| `spawn_subset` | 每个 worker 只 `load_hikyuu(自己那份股票分片)`（300/W 只），各自跑全部 16 个组合 |
| `fork_all` | POSIX：父进程 load 一次后 `os.fork`，子进程 COW 共享已加载数据（Windows 不可用） |

## 结果（Windows 11，Python 3.13.11，hikyuu 3.0.3，8 逻辑 CPU，两次重复）

| 场景 | W | wall (s) | load max (s) | 计算 max (s) | RSS/worker (MB) | RSS 合计 (MB) |
|---|---:|---:|---:|---:|---:|---:|
| 单进程基线 | 1 | 11.99 | 0.13 | 7.98 | 203 | 203 |
| spawn_all | 4 | 9.47 / 11.05 | 0.31 / 0.35 | 3.82 / 4.25 | 203 | 807–808 |
| spawn_subset | 4 | 9.36 / 13.67 | 0.20 / 0.35 | 3.72 / 5.11 | 202 | 808–813 |
| spawn_all | 8 | 17.67 / 19.37 | 0.52 / 0.67 | 3.40 / 3.78 | 203 | 1618–1635 |
| spawn_subset | 8 | 18.60 / 20.19 | 0.16 / 0.35 | 3.53 / 3.87 | 203 | 1616–1617 |

所有场景结果校验一致：`hash = 1862227682029472229`，`total_cash = 474,207,763.50`，`total_trades = 195,078`。

`load_hikyuu` 的规模效应（`measure_load.py`，同一进程内依次 load）：

| 只 load 的股票数 | load (s) | RSS (MB) |
|---:|---:|---:|
| 0（`import hikyuu` 之后） | — | 189.2 |
| 1 | 0.036 | 193.5 |
| 75 | 0.086 | 195.3 |
| 300 | 0.165 | 197.2 |

## 结论

1. **load 不是瓶颈**：300 只 / 46.4 万根日线 load 0.165 s，数据本体约 8 MB；~190 MB 的底是 import hikyuu / NumPy 本身。"只 load 需要的股票"在这个量级上省不出东西。
2. **开销大头是起进程**：spawn 一个 worker 要重新 import hikyuu，8 个 worker 光启动就吃掉十几秒，墙钟 17.7–20.2 s 反而比 4 进程的 9.4–11.1 s 慢。小池子 4 进程就够。
3. **fork 未实测**：Windows 没有 `os.fork`；在 glibc 2.35 的 Ubuntu 上装 3.0.3 manylinux 轮子导入失败（要求 `GLIBC_2.38` / `GLIBCXX_3.4.32`）。`bench_fork.py` 留作 POSIX 环境复跑用。

## 文件

| 文件 | 说明 |
|---|---|
| `bench_common.py` | 参数网格、`run_combo()`、digest |
| `bench_spawn.py` | spawn 场景：`--mode all|subset --workers W [--repeat N]` |
| `bench_fork.py` | POSIX fork 场景（未实测） |
| `measure_load.py` | load 规模效应：`python measure_load.py 300` |
| `pool.json` | 300 只 A 股（沪 125 / 深 156 / 北 19；含科创 33、创业 76） |
| `results.jsonl` | 原始结果，每行一个场景 |

## 复现

```bash
pip install hikyuu==3.0.3 psutil
# 前提：本地已有 A 股日线库且 load_hikyuu 能读
python bench_spawn.py --mode all    --workers 1
python bench_spawn.py --mode all    --workers 4 --repeat 2
python bench_spawn.py --mode subset --workers 4 --repeat 2
python bench_spawn.py --mode all    --workers 8 --repeat 2
python bench_spawn.py --mode subset --workers 8 --repeat 2
python bench_fork.py  --workers 4        # 仅 POSIX
python measure_load.py 300
```

数据：300 只 A 股，2019-01-02 起日线，463,894 根（SH 199,822 / SZ 253,320 / BJ 10,752）。
负载：`SG_Flex(EMA(CLOSE), n=fast, slow_n=slow)`，fast ∈ {5,10,15,20} × slow ∈ {30,45,60,90}；`MM_FixedCount(100)`，`TC_FixedA2017`，初始资金 10 万，`Query(Datetime(20190101))`。