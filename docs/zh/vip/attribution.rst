归因体系（决策流水与归因）
================================

hikyuu 提供一套事件驱动的归因体系：回测运行时在决策发生点落盘 **决策流水**（DecisionLedger），
回测结束后由 **C++ 引擎** 读取 `run_dir` 计算归因；Python 侧只是薄绑定（组装参数、映射结果），
计算与 canonical 输出都只有一份实现。归因包含两段：**执行段**（损耗按系统部件归属）与
**因子段**（超额收益按因子拆解，需提供 `factor_input`），两段在同一次计算中闭合。

.. note::

   归因的记录侧（决策流水）与离线引擎均以捐赠用户插件形式提供（``hikyuu-plugin`` 的
   ``attribution`` 插件，``libattribution``），需要有效的插件许可。核心库只保留最小事件
   钩子接口与一层门面转发，不包含决策流水的格式、写入与参数快照实现。未安装插件时
   无法使用归因 API（抛出 ``Can not find plugin attribution``）；
   授权无效时，需要许可的记录创建、归因计算与分析产物接口返回空结果/空指针并打印
   warning，回测中开启记录时则关闭记录，回测与交易结果不受影响。归因的 Python 实现随核心库
   提供于 ``hikyuu.analysis.attribution``，其底层计算由 ``hikyuu.core`` 在调用时经 ``StockManager`` 从 ``attribution`` 插件解析。

记录侧：决策流水
----------------

一个顶层 SYS 回测即一个 run，对应一个 ``run_dir``。通过设置 System 的 ``decision_ledger_dir`` 参数开启：

.. code-block:: python

    my_sys.set_param("decision_ledger_dir", "/path/to/run_dir")

``decision_ledger_dir`` 非空即为唯一的开启条件（另外也支持从外部通过 ``setAttributionRecorder``
挂载一个已经建好的记录器）；不存在独立的开关参数与环境变量总开关。

``run_dir`` 内的产物（均为插件写入；其内部布局属实现细节，跨版本可能调整，读取请走归因
API 而不是直接解析二进制）：

``decision_ledger.header`` / ``decision_ledger.w<n>.<seq>.chunk``
    决策事件流（意图、裁剪、整手、延迟、成交、拒单、闸门出口），按 writer 分片
``target_position.w<n>.bin``
    目标持仓变更日志（多空两侧各自的绝对数量，非负、不写净额）
``trade_context.w<n>.bin``
    离线换序重算所需的上下文（费用模型、各标的交易规则（含最小交易量 lot）与配额快照），只供引擎使用
``trade_list.csv``
    逐笔真实成交（带 ``sys_sn`` / ``node_id``）
``params.json``
    参数快照与 hash，以及供 run 间比对的结构化参数图（见「对象图 diff」）
``market/``
    回测自产的账户事实：净值 ``nav.csv``、账户事件 ``account_events.csv``、可选收盘价快照
    ``prices.csv``。生产盯市价默认按 ``market_code`` 从 hikyuu KData 读取，``prices.csv``
    只服务 fixture 与历史 run；显式传入外部 ``market_data_dir`` 时以外部目录为准

记录中 ``side=0`` 为多头、``side=1`` 为空头，平仓记负值；``reason`` 使用固定原因码：
``CASH_INSUFFICIENT`` / ``MAX_POSITION`` / ``LOT_SIZE`` / ``T_PLUS_1`` / ``MIN_TRADE`` /
``EV_INVALID`` / ``CN_INVALID`` / ``DELAY`` / ``DELAY_EXCEEDED`` / ``SUSPENDED`` /
``LIMIT_UP`` / ``LIMIT_DOWN``。

使用约束：

- 并发执行多个顶层 SYS 时，每个 SYS 必须使用各自独立的 ``run_dir`` / ``run_id``；
  ``analysisSystemList`` 会自动为每个系统分配 ``run-<i>`` 子目录与 run 内唯一的 ``sys_sn``，
  调用结束后把这些系统的 ``decision_ledger_*`` 参数恢复原值，可以重复调用。
- 一个 ``run_dir`` 支持多个 writer（每个 SYS 一个），run 级产物（``header``、
  ``params.json``、``trade_list.csv``、``market/``）由最后一个 writer 结束时统一写出。
- 一个 `run_dir` 只归一个顶层 SYS 所有：目录仍被一次活跃运行写入时，第二次打开会直接报错，
  不会悄悄接入别人的 run（多 writer 只用于同一棵树内的父/子 SYS）。
- 多个系统共享同一个 MM（``shared_mm``）时不能并发跑：writer 挂在 MM 的运行期槽位上，
  并发会让记录串到别的 run。
- ``max_delay_count`` 大于 3 时拒绝开启流水。
- ``decision_ledger_nest_mode`` 与 ``decision_ledger_sys_sn`` / ``decision_ledger_node_id`` /
  ``decision_ledger_writer_id`` 是框架管理参数，用户不应直接设置；仅当把子系统脱离组合
  单独重跑、写回共享 ``run_dir`` 时才需手动对齐它们在组合中的原身份。
- ``decision_ledger_run_id`` 通常不建议设置：留空时 run_id 按时间生成，该目录归这一次运行
  所有，下次运行会覆盖重写。显式指定属于高级用法，用于把目录钉到固定身份：同 id 重跑原地
  重写，目录被其他 run 占用时拒开；与目录已有 id 不一致或长度超过 15 字节时流水不开启并
  打印 warning，回测照常跑完。
- 决策流水与上下文按格式版本严格匹配（当前账本与上下文格式均为 v2，与 v1 不兼容）：
  用 v2 插件读取 v1 记录的旧目录会直接抛版本不支持的 ``RuntimeError``，不会降级计算；
  旧目录需用原版本插件读取，或重新运行生成新流水。
- 记录是 append-only 的事件流，任何情况下不中断或改变回测结果：流水开启失败只会留下错误
  日志或告警；未安装插件或授权无效时关闭记录并打印 warning，回测照常完成。

多系统与嵌套模式
----------------

组合（``MultiSystem``）有三种模式，子系统使用的账户形态不同，对归因读取的含义也不同：

- **模式 A**：子系统使用固定资金的影子账户（父级做信号聚合），成交不属于父级账户；
- **模式 B**：子系统使用每次调仓注入配额的账户（从 0 起），同样不属于父级账户；
- **模式 C**：子系统与父级共用真实账户（旧 Portfolio 行为），子系统的成交就是账户成交。

模式标记一般无需手设：独立 SYS 恒按模式 A 记录；``MultiSystem::run`` 期间由聚合会话自动
设置并在结束后恢复。读取端按层取数：

- **模式 A / B 取父层**：父层是唯一持有真实账户的层，子层的影子成交不参与重放与账户
  闭合，也不写入 ``trade_list.csv``。A 的父层目标由子层信号合成，子层裁剪已被吸收，
  父层损耗只是二次下单摩擦，标 ``mode_a_sub_clip_absorbed``；B 的父子一一对应，两层相加
  会双计。
- **模式 C 取叶层**：子系统共享父级真实账户，成交由子层直接记录，父层不再重复；C 是唯一
  「父 = 子之和」的模式。若同一标的上两个叶同时想买、其中一个因共享账户现金不足被砍，
  则标 ``cross_node_competition``——单节点归因会把根因记在被砍的那个叶的参数上。

因子段的权重口径默认取单系统目标持仓；多系统 run（模式 C）默认改用「各叶系统意图权重之和」
作为组合暴露（``weight_basis="intent"``，逐行 ``q=E``），仍然输出因子明细，但 G2b/G3/``closed``
不通过、``headline`` 为 ``null``；显式设置 ``allow_intent_weight=true`` 才允许该口径的闭合结论。
读端必须同时看 ``weight_basis`` 与 ``closed``。

归因侧：计算
------------

.. code-block:: python

    from hikyuu.analysis.attribution import run_attribution

    result = run_attribution(run_dir, market_data_dir,
                             out_dir="/path/to/out_dir")  # 算 + canonical 八件 + report.txt

    # 因子段：给出 factor_input 目录后一并计算，缺省只出执行段
    result = run_attribution(run_dir, market_data_dir,
                             factor_input_dir="/path/to/factor_input",
                             out_dir="/path/to/out_dir", personal=True, evidence=True)

``run_attribution`` 是常规入口：一次算出全部交付物（``out_dir`` 下的 canonical 八件、``report.txt``，
按需再加 ``report_personal.txt`` 与 ``evidence_pack.json``）。参数按关键字直接传入，无需拼装
options；也可传入 ``AttributionOptions``，``compute_attribution`` 只算不落盘，作为高级入口保留。
报表、证据包与 drill 以 ``AttributionResult`` 方法提供（``result.render_report()`` 等），常规使用
无需导入散装函数。两者都只跑一遍引擎，落盘不再触发第二次计算。

``price_source`` 取 ``auto``（有 ``prices.csv`` 用快照，否则 KData）、``csv``（强制快照）或
``kdata``（强制 hikyuu KData）。KData 用 ``NO_RECOVER`` 日线收盘价并按 run 的 NAV/成交日期窗口
取数；停牌或休市日取最后有效收盘价（``Δp=0``）。``market_data_dir`` 只提供 NAV 与账户事件，
可留空并回退到 ``run_dir/market``。

人读报表（只读 canonical，不重算）
----------------------------------------

给交易者看的结果不要直接读 ``summary.json``。``render_report`` 只消费 canonical 输出，把它排成
一页纸：总账、节点执行、因子贡献、执行归属、闸门与提示。表格与 UTF-8 列宽由 C++ 核心渲染，
Python 只把结果、summary mapping 或路径转给绑定，不在 Python 侧重写格式。

.. code-block:: python

    from hikyuu.analysis.attribution import render_report, write_report

    text = render_report(result)                   # 直接吃计算结果
    text = render_report("/path/to/out_dir")       # 也可以传目录、summary.json 或 summary mapping
    print(text)
    write_report(result, "/path/to/report.txt")

**闸门失败时，报表只写"归因不成立 + 失败项 + 原因"，不打印任何损益数字。** 这不是排版选择：
未通过闸门的分解不能进入决策，避免读者从失败结果里挑一个数字当真。

归因行按 ``(stock_id, sys_sn, node_id, part, event, side)`` 分行：一条记录只带 run 内局部的
``stock_id``，引擎会经 header 的 stock 表把它反查成 ``market_code`` 一并返回。跨 run 对比请用
``market_code``，不要用 ``stock_id`` 对齐。多标的 run 的同一 ``part``/``event`` 会各占一行。
``E_FILL`` 的手续费行由成交成本产生、没有对应的决策环节，``part`` 记为 ``PART_INVALID``（11），
不代表记录非法。融资利息与借/还费用另出 ``stock_id=0``、``market_code=ACCOUNT``（纯账户）或
对应标的的行。缺口按原因链归因（见 caveat ``gap_attribution=cause_chain``）；没有任何记录能
解释的缺口单独成行，记 ``part=12``（``UNALLOCATED``，Python 侧为
``hikyuu.analysis.attribution.PART_UNALLOCATED``），不会被摊进 ``PART_INVALID``——它意味着
埋点有漏，必须看得见。

闸门：

=======  ==========================================================
闸门      含义
=======  ==========================================================
G1       重放一致性：按 ``(date, stock_id, side)`` 汇总的成交重放与 ``trade_list`` 一致
         （影子记录不参与）
G2a      内部闭合：持仓路径 + 成本递推与 ``nav.csv`` 闭合（含分红、送转、出入金等账户事件）
G2b      因子段单期恒等式，残差 < 1e-9
G3       区间闭合：因子 + 特质 + 执行 = 实际相对基准超额，残差 < 1e-3 pp（字段为小数口径，
         即 1e-5）且无真缺价（``price_missing``）。停牌取最后有效价、``Δp=0``，不算缺价；
         账户事件缺价导致无法桥接时标 ``account_bridge=unavailable``、不宣称 G3 通过
=======  ==========================================================

G0 是外部的 golden 回归（canonical 输出与基线逐项一致），不在引擎输出的 ``gates`` 里。

``closed`` 是 G1、G2a、G2b、G3 全部通过的总判定，且只在给出 ``factor_input`` 时求值；只出
执行段时恒为 ``False``。

因子段需要外部 ``factor_input``（``factors.csv`` / ``exposures.bin`` /
``benchmark_weights.bin``，可选 ``market_cap.bin``，``stock_id`` 用本次 run 的 stock 表）。给定
时按目标持仓派生权重、横截面回归估计因子收益（有 ``market_cap.bin`` 时按 ``√自由流通市值``
加权，缺失或不齐时退化为等权 OLS 并标 ``factor_regression_ols``；截距项单列为 ``MARKET`` 因子，
把市场收益与现金拖累分开）。因子贡献与执行损耗按同一多期链接系数折算到区间、在根节点闭合。
``factor_rows.csv`` 除合计 ``contribution`` 外另给 ``static_contribution``（配置）与
``timing_contribution``（时机），两者之和为因子择时部分；``factor_contribution`` 是合计值，
不重复相加。``factor_rows.csv`` 按记录里的 ``node_id`` 出节点行；账户有持仓时节点行按因子求和
等于根节点净贡献，空仓期或跨节点反向持仓时不成立（标 ``node_rows_mismatch``，见 caveat 清单）。

不给 ``factor_input`` 时只出执行段：``actual_excess`` / ``factor_contribution`` /
``specific_return`` / ``residual`` 返回 ``None``，不用 0 冒充"该段没有贡献"。

因子输入的生产端
~~~~~~~~~~~~~~~~

已有配置好的 ``MultiFactor``（因子集合、归因用 universe、标准化/行业/风格中性化规则）时，
可用 ``build_factor_input`` 直接导出三份必需产物（``factors.csv`` / ``exposures.bin`` /
``benchmark_weights.bin``）与可选的 ``market_cap.bin``，不需要手工拼二进制：

.. code-block:: python

    from hikyuu.analysis.attribution import build_factor_input

    result = build_factor_input(
        mf, run_dir, factor_dir,
        benchmark_weights={code: 0.2 for code in codes},  # 或 {date: {code: weight}}
        market_cap={code: cap for code in codes},        # 可选
    )

函数会逐一检查暴露值，任何 NaN/Inf 都会报 ``non-finite exposure``；传入的
``MultiFactor`` 必须覆盖归因回归的全市场横截面，不能直接复用策略那个只有候选池的实例，否则
标准化与中性化是在候选池内做的，因子收益估计会有选择偏差。

命令行只需要一条：

.. code-block:: bash

    hikyuu-factor-input --run-dir <dir> --out <dir> \
        --mf-factory mypkg.factories:build_attrib_mf \
        [--dates 20260101,20260102] [--factor-names F1,F2] \
        [--benchmark-block 指数板块:沪深300] [--benchmark-weights weights.json] \
        [--market-cap cap.json] [--config hikyuu.ini]

``--mf-factory`` 指向无参工厂，返回已经配好日期、标的域与标准化规则的真实 ``MultiFactor``；
JSON 文件按市场代码给出权重或自由流通市值。``--benchmark-block`` 直接取
``sm.get_block(类别, 名称)`` 的当前成分：成分代码补登进 run 的 stock 表，未给显式权重时按等权，
并固定输出 ``benchmark_static_current`` / ``benchmark_lookahead`` / ``benchmark_weighting=equal``
caveat；显式 ``--benchmark-weights`` 优先，此时标 ``benchmark_weighting=provided``。这是当前
静态成分基准，不是同期指数超额；历史成分权重仍不纳入。独立 CLI 需要 ``--config`` 初始化
StockManager 才能查板块；MultiFactor 宇宙必须覆盖补登后的整个 stock 表。

**当前边界**：``factor_input`` 的 ``stock_id`` 是 run 内局部 ID。不使用 ``--benchmark-block``
时，基准权重仍只能覆盖 run 的 stock 表里已有的标的，否则显式拒绝；不会静默生成"缺失基准"的
闭合报表。

canonical 输出与结果字段
~~~~~~~~~~~~~~~~~~~~~~~~

canonical 输出目录固定八个文件：``summary.json``、``exec_rows.csv``、``factor_rows.csv``、
``specific_rows.csv``、``path_rows.csv``、``rebalance_rows.csv``、``gates.json``、
``caveats.json``。行按固定键排序，浮点统一保留 12 位小数。

``AttributionResult`` 与各 CSV 的字段（读取契约）：

- ``exec_rows``：``stock_id`` / ``market_code`` / ``sys_sn`` / ``node_id`` / ``part`` /
  ``event`` / ``reason`` / ``side`` / ``loss``；``part`` 见「部件与原因码」，``loss`` 为收益率
  口径（乘 100 得 pp）。``reason=14`` 为滑点、``15`` 为费用（二者同属 ``SP`` 与 ``E_FILL``，
  靠它保持分行）；缺口行带成因记录的 ``reason``，未记录时为 0。
- ``factor_rows``：``node_id`` / ``factor_name`` / ``exposure`` / ``contribution`` /
  ``static_contribution`` / ``timing_contribution``。
- ``specific_rows``：``node_id`` / ``contribution`` / ``q``。
- ``path_rows``：``exit_date`` / ``exit_price`` / ``exit_qty`` / ``horizon_date`` /
  ``horizon_price`` / ``market_code`` / ``node_id`` / ``notional`` / ``opportunity`` / ``part`` /
  ``stock_id`` / ``q``（``q`` 恒为 ``S``，见「路径型部件的影子归因」）。
- ``rebalance_rows``：``date`` / ``node_id`` / ``trigger`` / ``source`` / ``trades`` /
  ``turnover`` / ``cost`` / ``cost_bp`` / ``target_change`` / ``gap_notional`` / ``unfinished`` /
  ``cost_pp`` / ``gap_loss`` / ``l5_effect`` / ``net_effect`` / ``q``（见「再平衡批次」）。
- ``q``（度量等级）：``M`` 实测、``A`` 分摊、``E`` 估计、``S`` 假设；``intent`` 权重口径下的
  收益字段标 ``E``，有路径型行时 ``path_rows`` 标 ``S``。
- ``summary.json`` 另给 ``rebalance``（见「再平衡批次」）、``part_stability``（见「排序稳定性」）、
  ``loss_tiers``（见「执行损耗六档与不可优化下限」）、``period``（实际统计窗口 ``[起始, 结束]``，
  右开区间，数字覆盖 ``(起始, 结束]``，``yyyymmdd`` 整数）、``weight_basis``（``target`` /
  ``intent``）、``price_gap_share``（因缺价无法判定的缺口金额 / 全部缺口金额，反映可判定性，
  不是收益贡献）、``rows_consistent``（执行行之和与 ``execution_loss`` 是否一致）、
  ``quality``（逐字段的度量等级）、``risk_total`` 与 ``risk_rows``（主动暴露的风险贡献，
  ``risk_total`` 为样本期内的主动波动，不年化）、``headline``（仅 ``closed=true`` 时给对象，
  否则 ``null``）与 ``anomalies``（未闭合时与 ``headline`` 一起为 ``null``）。嵌套 run 另给
  ``node_parts``（按 ``node × part`` 折叠的执行损耗矩阵），单系统不输出。
- ``factor_diagnostics``：``factor_names`` / ``correlation``（回归实际使用权重下的相关矩阵）/
  ``correlation_raw``（原始暴露相关矩阵，仅供描述、不参与判定）/ ``vif_max``（``> 5`` 标
  ``factor_collinear``；无法计算时为 ``-1``）/ ``collinear`` / ``weighting``（``wls`` / ``ols`` /
  ``mixed``）。

部件与原因码
~~~~~~~~~~~~

``part`` 是系统部件编号（与 ``SystemPart`` 一致）：``0=EV``、``1=CN``、``2=SG``、``3=ST``、
``4=TP``、``5=MM``、``6=PG``、``7=SP``、``10=SYS``、``11=INVALID``（如手续费行）、
``12=UNALLOCATED``（无记录可解释的缺口）。``8`` / ``9`` 为已废弃值。证据包与叙事中的部件
名使用同一缩写。

``caveats`` 的取值（固定顺序）：

- ``price_missing``：请求日期及此前均无该标的有效正价格，导致缺口损耗或成交滑点无法可靠计算；
- ``ledger_incomplete``：chunk 数或记录数与 header 计数不一致，或 writer 数超出 header 记录
  （多为回测中断）；能读到的记录仍照常参与计算；
- ``unallocated_gap``：出现了 ``part=12`` 的行，即有缺口找不到任何原因记录；
- ``unallocated_before_window``：未分配的缺口形成于窗口首日之前，属于窗口截断而不是埋点缺失；
  放宽窗口即可消除；
- ``params_missing`` / ``params_hash_mismatch``：参数快照缺失或与 header 不符，结果不可声称
  可复现；
- ``rows_mismatch``：``exec_rows`` 的费用/滑点之和与 ``execution_loss`` 不一致，``closed``
  随之为 ``false``；
- ``node_rows_mismatch``：节点行按因子或特质求和与根节点不一致；根节点数字仍然成立、
  ``closed`` 不受影响，但节点列不能当合计使用；
- ``positive_exec_contribution``：至少一行执行贡献为正（少亏）。符号不预设，但每个正贡献
  都要能对回具体成交；它本身不是错误；
- ``target_over_leverage``：目标持仓按毛名义额超过 ``Vpre``，多为目标生成侧的杠杆/单位错误；
  执行损耗仍照常输出，但不能据此声称目标路径可执行；
- ``multi_sys_unaggregated``：run 内有多个 sys 但没有可用的节点表，损耗只能按 sys 并列相加；
- ``multi_sys_events_unscaled``：多 sys run 带数量变化账户事件，事件无 ``sys_sn`` 归属，
  无法按系统缩放目标/回放持仓；
- ``mode_a_sub_clip_absorbed``：模式 A 的父层目标由子层信号合成，子层的裁剪已被吸收进父层
  目标，父层损耗只反映二次下单摩擦；
- ``mode_a_netting``：模式 A 的叶层在同一标的、同一日同时持有多头与空头信号，父层按净暴露
  合成目标、两侧会互相抵消；
- ``cross_node_competition``：模式 C 下同一标的、同一方向有多个叶系统在同日被裁剪，且当日
  出现过资金不足的拒单——单节点归因会把根因记在被砍的那个叶的参数上；
- ``gap_attribution=cause_chain``：缺口按原因链归因（新增部分记当日裁剪与延迟、未变部分
  沿用前一日）；
- ``fx_live_rate_unattributed`` / ``fx_static_rate_folded``：汇率口径说明；
- ``factor_regression_ols``：``market_cap.bin`` 缺失或当期样本不全，因子收益按等权最小二乘估计；
- ``factor_collinear``：``vif_max > 5``，或 VIF 无法计算，单因子贡献的分配不可靠（总量仍然
  可加）；
- ``factor_rank_deficient``：暴露矩阵秩亏，回归系数不唯一；
- ``risk_unavailable``：因子收益样本不足或协方差为零/奇异，Euler 风险分解无定义；不出
  ``risk_total`` / ``risk_rows``，不用 0 冒充无风险；
- ``factor_segment=unavailable``：未给 ``factor_input``，或因子段被拒绝（多 sys 未开启
  ``allow_intent_weight``、样本不足等），原因见对应闸门 reason；
- ``account_bridge=unavailable``：账户事件在当期缺价，无法把外部流量从实际收益中扣掉；
  G2b 可单独报告，但 G3/``closed`` 不通过；
- ``account_bridge=legacy_assumed_external``：历史五列事件没有 ``kind``，统一按外部流量扣除；
  信息性提示，不阻塞 G3，但假设必须可见；
- ``path_fill_unavailable=N``：N 条路径型退出在 ``trade_list`` 中找不到成交后持仓相符的
  减仓成交，这些退出不出行；
- ``path_horizon_unavailable=N``：N 条路径型退出没有可用的 T+n 价，不出行；
- ``path_segment_shadow_excluded``：A/B 嵌套 run 的叶层成交是影子成交、不在 ``trade_list``，
  路径型行只覆盖单系统与模式 C 叶节点；
- ``path_hold_days=N``：影子持有期为 N 个交易日（实际生效值，已钳制最小为 1）。

路径型部件的影子归因
~~~~~~~~~~~~~~~~~~~~

路径型部件（ST/TP/PG）的退出不是执行损耗：它们按策略意图出场，出场后一段时间的走势不属于
执行环节。归因把它们作为**反事实证据**单独报告，不并入执行段，也不进入闭合公式。

引擎把每条路径型退出与 ``trade_list`` 中成交后持仓相符的减仓成交配对，认领后影子持有
``path_hold_days``（默认 ``10``）个交易日，计算 ``opportunity = |exit_qty| × (exit_price −
horizon_price)``（多头；空头取反），正数表示"退出是好决策"；``notional = |exit_qty| ×
exit_price``，只按名义额取 Top ``path_top_n``（默认 ``50``，``0`` 为全量，排序保证可复现）。
``summary.json`` 在存在路径型退出时给出 ``path_exit_total`` / ``path_fill_unavailable`` /
``path_horizon_unavailable`` 与 ``path_rows`` 数组（字段同 CSV）。窗口 ``start_date`` /
``end_date`` 同样约束路径型退出。

再平衡批次
~~~~~~~~~~

再平衡不是第四个分项，而是同一笔执行损耗按"哪次交易"切的另一种分法。引擎把同一天同一节点的
订单与目标变更聚成一个批次（键为 ``(date, node, trigger)``），``trigger`` 取
``periodic`` / ``threshold`` / ``cash_flow`` / ``signal`` / ``stoploss`` / ``gate``；当日只有
成交而没有意图时标 ``within_band``（被动成交，不算主动再平衡）。

每个批次输出在 ``AttributionResult.rebalance_rows``（与 ``rebalance_rows.csv`` 和
``summary.json`` 的 ``rebalance`` 块同源）：``trades`` / ``turnover``（换手金额）/ ``cost``
（滑点与费用的金额）/ ``cost_bp``（成本按换手金额归一化成 bp，跨批次可比）/ ``target_change``
（目标变动名义额）/ ``gap_notional`` 与 ``unfinished``（``|gap| / |目标变动|``）/ ``cost_pp``
（与执行行同期的收益率口径）。因子段可用时另给 ``l5_effect``（批次开启期该节点的择时项，
q=E）与 ``net_effect = l5 − cost_pp − gap_loss``（带符号，可能为正）；因子段未跑时两者为
``null``，报表只声称成本。人读报表的【再平衡】块与证据包的 ``rebalance`` 块同口径；闸门
失败时 ``rebalance`` 块为 ``null``。

drill 查询
~~~~~~~~~~

``attribDrill`` / ``hikyuu.analysis.attribution.drill`` 在已算出的结果上按维度过滤聚合，不重算：
``segment`` 取 ``exec`` / ``factor`` / ``specific`` / ``path``（空串只返回执行段）；``node_id`` /
``stock_id`` 为 ``0`` 时不限，``part`` / ``reason`` 为 ``0xFFFF`` 时不限；``factor_name`` 精确
匹配；``date_start`` / ``date_end`` 按 ``exit_date`` 过滤路径型行；``max_rows`` 限制明细条数
（默认 ``100``）。返回 ``rows``（命中条数）、``sum_pp``（贡献之和，收益率口径；路径型段为
机会损益金额）、``share_of_item``（本段分母：执行段为 ``execution_loss``，因子/ 特质段为对应
总量，路径型段为全部路径行之和）与 ``q``（``M`` 或 ``S``）。

过滤维度按段不同：执行段为 ``node_id`` / ``part`` / ``reason`` / ``stock_id``；因子段为
``node_id`` / ``factor_name``；特质段只有 ``node_id``；路径型段为 ``node_id`` / ``part`` /
``stock_id`` / 日期窗口。``rows`` 是**全量命中条数**，``detail`` 只保留前 ``max_rows`` 条样本，
两者不等。

证据包（evidence pack）
~~~~~~~~~~~~~~~~~~~~~~~

给 AI 消费者的不是报表而是**索引**：``basis`` → ``gates`` → 数字区，顺序固定。数字
（``h1`` 总超额、``h2`` 因子、``h3`` 特质、``h4`` 执行、``eN`` 执行子项、``fN`` 因子子项）带全包
唯一的 ``ref``；``caveats`` 与 ``drill`` 用的是 ``id``（``cN`` / ``dN``），不是 ``ref``。
``gates`` 每项统一为 ``{passed, reason}`` 对象，另有 ``verdict``（``PASS`` / ``UNUSABLE``）与聚合
``reason``。``basis`` 暴露口径本身：``period``（实际统计窗口，ISO 日期或 ``null``；右开区间，
数字只覆盖 ``(起始, 结束]``）、``right_open=true``、``run_id``、``writer_count``、``nest_mode``、
``weight_basis``（``target`` / ``intent``，未跑因子段时为 ``null``）、``decision_ledger_available``，
以及 ``exec_basis`` 的 ``method`` / ``gap_alloc`` / ``price_gap_share``——这三项不改数字大小、只改
数字含义，缺了它们不同口径的数会被并列比较。

闸门未通过时 ``headline`` / ``breakdown`` / ``anomalies`` 一起为 ``null``，只保留 ``basis`` /
``gates`` / ``caveats`` / ``drill``：失败包里只指"能查什么"（条数，不带损益），不递一个看起来像
结论的数字。通过时 ``breakdown`` 按 ``part × reason``（执行）与因子名聚合子项，数字取 canonical
原值（行级合计与总额不符时保留总额并靠 ``rows_consistent`` 提示）；``anomalies`` 只可能含
``unallocated_gap``。子项按 ``|pp|`` 降序取前 20 项、全文不超 8000 字符，截断时写
``truncated: {shown, total, caveats_shown?, by}``——不写就会被读成"只有这些"。未知原因码输出
``UNKNOWN_<n>``、未知部件输出 ``INVALID``，不折叠成合法枚举。通过包另带 ``part_stability``
（``leader`` / ``gap_pp`` / ``sortable`` / ``shapley_available`` / ``covered_days`` /
``excluded_chains`` / ``untried_chains`` / ``leader_covered`` / ``flipped``；失败包该块为
``null``）与 ``loss_tiers``（六档金额与 ``rule_given_share``，ref 为 ``t1``..``t7``，``t1`` 为
不可优化下限；失败包该块为 ``null``）。一个 ref 只对应一个数，叙述引用金额或占比不会二义。

入口：``build_evidence_pack(source)`` 由结果（也可直接给 options，内部算一遍）组装；
``write_evidence_pack(source, out_dir)`` 写 ``evidence_pack.json``。归档回放用
``build_evidence_pack_from_canonical(run_dir, canonical_dir)`` 读 canonical 目录，与直接组装
逐字节一致。

叙事校验（validate_narrative）
~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~

``validate_narrative(text, pack, lang="auto")`` 是 AI 叙事的机器闸门：结论只有 ``PASS`` 或
``REJECT``，没有"改一改再发"；返回 ``{"verdict", "lang", "reasons": [{check, detail}]}``
（每条 ``detail`` 指明违反的检查）。语言按 CJK 占比自动识别，可用 ``lang="zh"`` /
``lang="en"`` 覆盖，其他取值直接报错、不静默回退自动识别。检查类别（细则以实现为准）：

- **数字可溯**：正文出现的数字必须能在 pack 中按原值找到（百分比改写、pack 之外的数一律
  拒收）；首次引用的数字所在句须带 ``[ref]``；
- **措辞分级**：``q=E/A/S`` 的数字必须分别写明"估算 / 分摊 / 假设"（英文 ``estimat`` /
  ``allocat`` / ``assum``），因果句还必须带"分摊"；
- **失败包纪律**：闸门未通过的叙事禁数字、禁"结论 / 建议"类章节；
- **提示转写**：至少转写一条 caveat（``[cN]``）；
- **建议绑定**：给出的建议必须绑定 drill 批次（``[dN]``；"现在不能给的建议"仅标题行豁免）；
- **词汇边界**：正文不得出现 pack 之外的字段名/枚举（snake_case / UPPER_SNAKE 标识符须能在
  pack 里找到），黑话（``pp`` / ``MM`` / ``AF`` / 因子 / 特质 / 暴露 / 缺口 / 闭合 / 闸门及英文
  对应词）出现即拒，同句有括号补充视为已解释；
- **篇幅与称呼**：正文不超过 350（中文按汉字计、英文按词计）、不同数值不超过 8 个，通过包
  必须出现"你 / 您" / ``you``，不得出现"本报告 / 综上所述"；
- **附录豁免**：``【证据附录】`` / ``appendix`` 标题行之后是附录，不参与正文检查。

C++ 独立引擎（位于插件仓 ``hku_plugin``，不依赖 Python）：

.. code-block:: bash

    hikyuu-attribution --run-dir <dir> [--market-data-dir <dir>] \
        [--price-source auto|csv|kdata] [--config <hikyuu.ini>] \
        [--factor-input <dir>] [--start-date <yyyymmdd>] [--end-date <yyyymmdd>] --out <dir>

未显式给出 ``--market-data-dir`` 时，CLI 用 ``run_dir/market`` 提供 NAV 与账户事件；价格默认
由 ``--price-source auto`` 决定：有 ``prices.csv`` 用快照，否则从 hikyuu KData 读取（需初始化
StockManager，独立 CLI 可传 ``--config``）。若两处都没有 ``nav.csv``，引擎按 ``nav_unavailable``
报错。盘点窗口 ``start_date`` / ``end_date`` 各自独立生效（``0`` 表示该侧不设边界）。

异常产物处理：``target_position`` 缺失或截断时执行段拒绝计算（``target_unavailable``）；决策
流水没有任何记录时拒绝计算（``ledger_unavailable``），不把"未采集"当 0；``params.json`` 缺失
或与 header 的 ``params_hash`` 不符时只标 caveat，不阻塞出数；``nav.csv`` 缺少某个交易日、
CSV 行格式错误时直接报错并指明日期或原始行，不做静默跳过。

叙事发布与 prompt 组装（publish_narrative）
~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~

AI 层是**可选增强且默认关闭**：本仓不做任何自动调用，也不内置 LLM 客户端。两个入口：

- ``compose_narrative_prompt(pack, lang="zh")``：按提示词模板组装（规则在前、闸门与数字在
  后），``{{PACK_JSON}}`` 填入序列化后的 pack；
- ``publish_narrative(pack, narrative=None, narrator=None, lang="auto")``：发布闸门。
  ``narrative`` 缺省时可注入 ``narrator`` 回调（pack → 文本，由调用方自带 LLM 客户端），
  回调抛异常或返回非字符串均记为 ``ERROR``。结果返回
  ``{published, verdict, lang, reasons, narrative, prompt, fallback}``：

  - ``verdict`` 取 ``PASS`` / ``REJECT`` / ``ERROR`` / ``NO_NARRATIVE``；只有 ``PASS`` 时
    ``published`` 为真、``narrative`` 为待发文本；
  - 其余一律 ``published=false``，``fallback="human_report"``——调用方须改发人读表
    （``write_report``），不发 AI 叙事。

  ``narrative`` 与 ``narrator`` 同时给出时以 ``narrative`` 为准；``narrative`` 传入非字符串时
  只记 ``ERROR`` 而不抛异常；``pack`` 缺 ``gates.verdict`` 抛 ``RuntimeError``，``lang`` 非法抛
  ``ValueError``。

.. _Loss tiers:

执行损耗六档与不可优化下限
^^^^^^^^^^^^^^^^^^^^^^^^^^^^^

``summary.json`` 的 ``loss_tiers`` 块按「有没有旋钮」拆分执行损耗，而不是按 part 值拆分：

- ``rule_given``：规则/市场给定档。**只有这一档是不可优化的下限**。
- ``node_adjustable``：节点层可调档，旋钮在配额与节点权重上。
- ``part_adjustable``：部件层可调档（MM / SP / ST / TP / PG 的参数）。
- ``gate_reject``：门控拒绝档。它们可由参数或配置避免，因此**不得计入下限**。
- ``unallocated`` / ``account_cost``：无记录解释的缺口与账户融资费用，单列。
- 各档配对 ``*_share``（该档 ``|loss|`` 占六档 ``|loss|`` 之和）。报表【损耗三档】同口径分列
  并给出不可优化下限。**不要把 ``PART_INVALID`` 或「非部件」占比当成下限**：下限只取规则/
  市场给定档。无执行行时不下发该块，六档净额全零时仍下发（份额均为 0，表示"测到但相抵"而非
  "无行"）。
- 与【排序稳定性】的口径不同：排序按部件净额、六档表按桶净额，两处分母不同源，不可相加或
  相互校验。

排序稳定性（换序重算）
^^^^^^^^^^^^^^^^^^^^^^^^^^^^^

``summary.json`` 的 ``part_stability`` 块回答「谁亏得最多」这一排序在裁剪链换序后是否仍成立：

- ``rows`` 按执行损耗绝对值降序；``gap`` 为最大与次大部件之差（比率单位，``0.005`` 即 0.5pp）；
  ``sortable=false`` 表示差距落在误差内，不得声称排序。
- ``shapley_share`` 是换序重算后逐部件平均的损耗占比（重算依赖 ``trade_context.w<n>.bin``
  精确复现费用、最小交易量对齐与配额判定；无法复现的链计入 ``excluded_chains``，未写该文件的
  run 则为 ``shapley_available=false``）。未被链覆盖的部件为 ``null``（未度量，不是零）。
- ``leader_covered=false`` 表示顺序首位没有参与任何被度量的日：此时 ``flipped`` 不作判定，
  不得读成「未翻转」；``flipped=true`` 表示换序平均后的首位与顺序首位不同。

.. _Object-graph diff:

对象图 diff（改了参数哪些 trade 变了）
^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^

``params.json`` 除 ``hash`` 与 ``params`` 文本外还落一份结构化 ``graph``：节点列表与每个节点的
``sys`` 及各部件（``tm``（含 ``margin``）/ ``mm`` / ``sg`` / ``st`` / ``tp`` / ``pg`` / ``cn`` /
``ev`` / ``sp``）的类名与参数。``hash`` 只能判等，``graph`` 才能判差。

``diff_runs(run_a, run_b)`` 读两边的 ``params.json`` 与 ``trade_list.csv``，返回 ``RunDiff``：

- ``param_changes``：按 ``node_id`` / 部件 / 参数名定位，带新旧值；单侧缺失的项记为
  ``<absent>``。旧 run 无 ``graph`` 时退回按快照文本逐项比对，以 ``graph_available=false``
  标明，此时没有节点身份。
- ``trade_changes``：按 ``(date, sys_sn, market_code, side)`` 键控，分类为 ``added`` /
  ``removed`` / ``changed``；股票以市场代码标识（无 header 时显示 ``#<id>``）。畸形行按行
  跳过并计入 ``trade_list_skipped``，不静默少报。
- ``pointer_available``：所有参数差异落在同一节点同一部件时才为真，``pointer_trades`` 给出该
  ``sys_sn`` 的成交差异；涉及多个节点/部件时为 ``pointer_ambiguous=true`` 且不给指向——差异
  不能归到某一套参数上，也不构成因果结论。仅运行级字段（``nest_mode``）变化时同样不给指向。
  缺 ``trade_list.csv`` 时 ``trades`` 为 ``null``，不写成空数组冒充"无成交变化"。

``params_hash_equal`` 需结合 ``params_available`` 读：任一侧缺 ``params.json`` 时
``params_available=false``，含义是"没得比"而非"不一致"。``node_id`` / ``sys_sn`` 是按树的
遍历顺序分配的位置身份：两 run 之间增删子系统会让后续节点整体重编号，需先确认节点结构未变
再当作策略差异读。

``diff_runs(run_a, run_b, out_dir=None)`` 给出 ``out_dir`` 时同时写 ``run_diff.json``（``schema``
为 ``attribution.run_diff/v1``），``diff.text`` 是人读文本。

个人版一页纸
^^^^^^^^^^^^

``render_personal_report(source)`` / ``write_personal_report(source, path)`` 用同一份 canonical
``summary.json``（路径、输出目录或映射，同 ``render_report``）出个人版。个人版只换版式：压掉
节点树、风险段与逐行 ``q`` 展开，不重算任何数字；闸门失败时与完整版一样只输出失败项、不给损益。

八块内容：

- **一句话**：q 取 ``actual_excess``；超额与因子 / 选股 / 执行的一句话结论；只有 ``q=M/A`` 的
  分量才写进句子，``E/S`` 改写成「拆分含估算」。
- **钱从哪来**：因子按名称汇总（最多 6 项，其余指向完整版），末尾给「合计（不含交易）」。
- **交易吃掉多少**：``loss_tiers`` 六档按「能不能调」换成个人措辞（钱不够 / 整手 / 部件裁剪 /
  闸门拒单 / 未归因 / 账户费用），合计等于 ``execution_loss``。
- **再平衡值不值**：触发次数按 trigger 拆分、未交易天数、消耗 = 缺口 + 滑点费用；全部批次都有
  ``l5_effect`` 时给净效果，任一批次缺失时写「不声称」并给出未计入的批次数。它与执行段是
  同一笔损耗的两种切法，两栏不能相加。
- **一个具体例子**：取 ``exec_rows`` 中 ``|loss|`` 最大的一行，点名标的、持仓方向、部件、
  事件与原因。
- **最该先看的一件事**：按 ``loss_tiers`` 绝对值最大的档给下一步建议——市场约束不可调、节点层
  查资金 / 配额、部件层查参数、门控查闸门、未归因先补数据、账户费用与策略无关。
- **三件必须知道的事**：选股不属执行归因、因子贡献是共同特征收益、报告只覆盖「目标 → 成交」。
- **想自己复核**：打开本次 run 的 ``params.json`` 核对 ``params_hash`` / hikyuu 版本；想看某笔
  用 drill 按日期与标的下钻；带 ``E/S`` 的数字是估算或假设，本页默认不写进一句话。

任一块数据缺失时保留块标题并写「未采集」、不填 0；``caveats`` 以「提示」保留。个人版不替代
完整版：跨策略比较、拆子策略 / 因子差异、查看逐行 ``q`` 需回到完整版。
