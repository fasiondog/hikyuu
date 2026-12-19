归因体系（决策流水与执行归因）
================================

hikyuu 提供一套事件驱动的归因体系：回测运行时在决策发生点落盘 **决策流水** （DecisionLedger），
回测结束后由 **C++ 引擎** 读取 `run_dir` 计算执行段归因；Python 侧只是薄绑定（组装参数、
映射结果），计算与 canonical 输出都只有一份实现。

.. note::

   归因的记录侧（决策流水）与离线引擎均以捐赠用户插件形式提供（``hikyuu-plugin`` 的
   ``attribution`` 插件，``libattribution``），需要有效的插件许可。核心库只保留最小事件
   钩子接口与一层门面转发，不包含决策流水的格式、写入与参数快照实现。未安装插件或接口
   版本不匹配时无法使用归因 API（插件缺失时抛出 ``Can not find plugin attribution``）；
   授权无效时，需要许可的记录创建、归因计算与分析产物接口返回空结果/空指针并打印
   warning，回测中开启记录时则关闭记录，回测与交易结果不受影响。Python 入口
   ``hikyuu.analysis.attribution`` 保留原导入路径，内部转发到 ``hikyuu_plugin.attribution``。

记录侧：决策流水
----------------

一个顶层 SYS 回测即一个 run，对应一个 ``run_dir``。通过设置 System 的 ``decision_ledger_dir`` 参数开启：

.. code-block:: python

    my_sys.set_param("decision_ledger_dir", "/path/to/run_dir")

``decision_ledger_dir`` 非空即为唯一的开启条件（另外也支持从外部通过 ``setAttributionRecorder``
挂载一个已经建好的记录器）；不存在独立的开关参数与环境变量总开关。

`run_dir` 内的原始事实产物：

``decision_ledger.header``
    256B 文件头：版本、run_id、params_hash、基础币种与汇率模式
    （``base_currency`` / ``fx_mode``，前者当前固定为 ``CNY``）、writer 数、节点表
    与共享 stock 表。单个 run 的
    writer 共同维护同一张 stock 表与同一棵节点树，因此 ``stock_id`` 在整个 run 内唯一
``decision_ledger.w<n>.<seq>.chunk``
    56B 定长决策记录（按 writer 分片，含 CRC32）；一个 SYS 一个 writer
``target_position.w<n>.bin``
    目标持仓 ``q_target`` 变更日志（多空两侧，含 CRC32）；每个 writer 一份。两侧是各自的绝对
    数量，必须非负，不允许写净额。每条记录带触发类型 ``trigger``（``0`` 周期 / ``1`` 阈值 /
    ``2`` 现金流 / ``3`` 区间带 / ``4`` 信号 / ``5`` MM 止损清算 / ``6`` 闸门 / ``7`` 路径型
    部件退出）与 ``flags``。``trigger=7`` 由 ST/TP/PG 在成交后实际减仓或平仓时写入，``flags``
    高半字节编码触发部件（``1`` 止损 / ``2`` 止盈 / ``3`` 盈利目标），低半字节保留给影子成交等
    既有标记。路径型记录只作影子归因的证据，不进入目标状态与缺口链（见「路径型部件的影子归因」）。
``trade_context.w<n>.bin``
    换序重算的上下文（含 CRC32）：费用模型快照（账户精度与内建费率参数）、每股
    ``{lot, unit, precision, type}`` 规则，以及各交易日 ``(date, node_id, sys_sn)`` 的 ``quota`` /
    权重 / 得分 / 累计收益 / 子账户资金。mode B 的调仓日落配额校准行、mode A 的调仓日落零配额
    镜像行，其余交易日落连续镜像行；文件只供离线重跑裁剪链使用，不参与归因闭合。
``trade_list.csv``
    逐笔成交（带 ``sys_sn`` / ``node_id``），由 run 级合并后写出，只含真实账户成交
``params.json``
    参数快照与 hash（含 ``nest_mode``：同一套参数在 A/B/C 下是不同的 run），以及供 run 间比对的
    结构化参数图 ``graph``：hash 只能判等，图才能判差，详见「对象图 diff」
``market/``
    回测自产的账户事实：净值 ``nav.csv``、账户事件 ``account_events.csv``，以及可选的收盘价
    快照 ``prices.csv``。生产盯市价默认按 ``market_code`` 从 hikyuu KData 读取，``prices.csv``
    只服务 fixture 与历史 run；``price_source="csv"`` 强制读快照。调用方显式传入外部
    ``market_data_dir`` 时以外部目录为准，两者必须一致；该目录只含账户所有者的曲线，不得写入
    A/B 影子账户的净值

新生成的 ``account_events.csv`` 使用 ``date,stock_id,side,qty_change,cash,kind`` 六列；
``kind`` 区分分红、分红补偿、送转/缩股、空头持仓调整、现金/股票转入转出、融资利息与借还费用。
``cash`` 是**净资产桥接量**，不一定是现金余额变动：利息增加借入现金负债时记负值；借入/归还
本金的现金与负债相抵，仅费用记负值。借券数量调整不等于实际空头持仓，不能写成 ``side=1``；
保证金结算记录中的价格、数量与现金是快照，也不能当作事件增量重复入账。历史五列文件仍可读，
未分类事件按外部流量从区间实际收益中扣除并标 ``account_bridge=legacy_assumed_external``（见 G3）。
股票转入转出按 G2a 同一估值从实际收益中扣除，只回放实际持仓、不按转入数量自动缩放策略目标；
空头持仓调整是除权公司行为，与送转同口径计入收入。

决策记录覆盖的链路：``E_INTENT``（MM 原始意图）→ ``E_CUT`` / ``E_LOT_ROUND``（MM 裁剪与整手
调整）→ ``E_DELAY``（延迟，``part`` 记发起它的决策环节）→ ``E_FILL``（成交）/ ``E_REJECT``
（拒单），另有 ``E_GATE_EXIT``（EV/CN 闸门出口，只改写 ``q_target``，不产生损耗项）。组合父层
额外把 AF 合成（L1 加权后经 L2 换算）对父层建议的最终改写记为 ``E_CUT``：``part=PART_SYSTEM``
只作来源标签，``layer=2`` 标明它属于节点轴。归因不把它计入 ``part`` 排名与缺口原因链——它回答
的是「父层目标怎么来的」，不是「执行时丢了多少」。L1 配额只改子系统账户，其效果已体现在叶层
成交里，不另记节点级记录。``layer=3``（父层 L3 二次下单的规模约束）不同：它是真实执行摩擦，
进缺口原因链（``PART_SYSTEM`` 行、节点轴），只是不进 ``part`` 排名。

记录语义：

- 数量按**持仓变动**编码：``(side, qty)`` 中 ``side=0`` 为多头、``side=1`` 为空头，
  平多/平空记负值。因此卖出意图记成 ``(0, -qty)``，买回平空记成 ``(1, -qty)``。
- ``intent_id`` 环形取值 ``1~65535``，**``0`` 恒表示"无意图"**。每次 MM 决策入口都新起一个
  意图；被外层丢弃的请求（延迟超限、EV/CN 强制清仓、闸门丢弃）在终结点用该意图号落
  ``E_REJECT``/``E_DELAY``，不留下无法回溯的悬空意图。
- 全量卖出（MM 返回 ``MAX_DOUBLE``）时，``qty`` 记实际落地的持仓数量，而不是被截断的哨兵值。
- ``reason`` 只会写入确有产生者的原因码：``CASH_INSUFFICIENT`` / ``MAX_POSITION`` /
  ``LOT_SIZE`` / ``T_PLUS_1`` / ``MIN_TRADE`` / ``EV_INVALID`` / ``CN_INVALID`` ，延迟与延迟
  超限另有 ``DELAY`` / ``DELAY_EXCEEDED``；父级下单路径无法成交时写 ``SUSPENDED`` /
  ``LIMIT_UP`` / ``LIMIT_DOWN``（part 记 ``PART_INVALID``）。``AF_REJECT`` 目前没有产生者，
  编号仅预留。
- ``params_hash`` 为参数快照的 XXH64（16 位十六进制），跨平台稳定，可用于跨版本对账。
  快照含 TM 标量参数（``margin_accounting`` / ``currency_rates`` / ``precision`` 等）与保证金
  模型 ``MG`` 的名称与参数（``|mg:name(params)``——MG 是挂 TM 的对象，不在 TM 标量参数里）；
  市场注册属性（``dataLag`` 等）属数据集状态，不进快照。

说明：

- 并发执行多个顶层 SYS 时，每个 SYS 必须使用各自独立的 ``run_dir`` / ``run_id``；
  ``analysisSystemList`` 会自动为每个系统分配 ``run-<i>`` 子目录与 run 内唯一的 ``sys_sn``，
  调用结束后把这些系统的 ``decision_ledger_*`` 参数恢复原值，可以重复调用。
- 一个 ``run_dir`` 支持**多个 writer**（每个 SYS 一个）：各 writer 只写自己的
  ``decision_ledger.w<n>.<seq>.chunk`` 、 ``target_position.w<n>.bin`` 与
  ``trade_context.w<n>.bin``，
  ``stock_id`` 由 run 级共享分配器统一分发；``decision_ledger.header``、``params.json``、
  ``trade_list.csv`` 与 ``market/`` 是 run 级单例产物，由最后一个 writer 结束时统一写出。
  单 writer 的既有产物与旧版本逐字节一致。
- 一个 `run_dir` 只归一个顶层 SYS 所有：目录仍被一次活跃运行写入时，第二次打开会直接报错，
  不会悄悄接入别人的 run（多 writer 只用于同一棵树内的父/子 SYS）。
- 多个系统共享同一个 MM（``shared_mm``）时不能并发跑：writer 挂在 MM 的运行期槽位上，
  并发会让记录串到别的 run。同一组合内共享 MM 的子系统也无法各自记录，检测到槽位被占用会
  告警并保留先挂载的 writer。
- ``max_delay_count`` 大于 3 时拒绝开启流水（意图号可能在环形槽位上串链）。
- ``decision_ledger_nest_mode`` 与 ``decision_ledger_sys_sn`` / ``decision_ledger_node_id`` /
  ``decision_ledger_writer_id`` 是框架管理参数，用户不应直接设置：nest_mode 在组合运行期间
  被聚合会话覆盖为组合模式、结束后恢复，三个身份坐标由 run 级分配器分配；仅当把子系统
  脱离组合单独重跑、写回共享 ``run_dir`` 时才需手动对齐它们在组合中的原身份。
- 通过 ``setAttributionRecorder`` 从外部挂载的记录器不会被回测结束时丢弃，由挂载方
  自行调用 ``finish``。
- ``decision_ledger_run_id`` 通常不建议设置：留空时 run_id 按时间生成，该目录归这一次运行所有，
  下次运行会覆盖重写。显式指定属于高级用法，用于把目录钉到固定身份：同 id 重跑原地重写，
  目录被其他 run 占用时拒开。显式给出的 ``run_id`` 与目录里已有的不一致、或长度超过 15 字节
  时，流水不开启并打印 warning，回测照常跑完；目录不可写时同样处理。
- 记录是 append-only 的事件流，任何情况下不中断或改变回测结果：流水开启失败只会留下
  错误日志或告警；未安装插件或授权无效时关闭记录并打印 warning，回测照常完成。

多系统与嵌套模式
----------------

组合（``MultiSystem``）有三种模式，子系统使用的账户形态不同，对流水与归因的含义也不同：

- **模式 A**：子系统使用固定资金的影子账户（父级做信号聚合），成交不属于父级账户，需打
  shadow 标记；
- **模式 B**：子系统使用每次调仓注入配额的账户（从 0 起），同样不属于父级账户，需打 shadow
  标记；
- **模式 C**：子系统与父级共用真实账户（旧 Portfolio 行为），子系统的成交就是账户成交。

流水里的模式标记一般无需手设：独立 SYS 恒按模式 A 记录；``MultiSystem::run`` 期间，聚合会话会把
``decision_ledger_nest_mode`` 自动覆盖为组合自身的模式并在结束后恢复；子系统的模式由父树推导
盖章。只有把子系统脱离组合单独重跑、写回共享的 ``run_dir`` 时，才需要手动把它设成与组合实际
模式一致，否则整片记录会被按错误的模式解读。

归因在每个节点上都成立，但并非任意两个节点可相加，因此读取端按层取数：

- **模式 A / B 取父层**：父层是唯一持有真实账户的层，子层的影子成交带 ``SHADOW`` 标记、不参与
  重放与账户闭合，也不写入 ``trade_list.csv``。A 的父层目标由子层信号合成，子层裁剪已被吸收，
  父层损耗只是二次下单摩擦，标 ``mode_a_sub_clip_absorbed``；B 的父子一一对应，两层相加会双计。
- **模式 C 取叶层**：子系统共享父级真实账户，成交由子层直接记录，父层不再重复。C 是唯一
  「父 = 子之和」的模式，叶层数字可直接相加，因此**不**标 ``multi_sys_unaggregated``；若同一
  标的上两个叶同时想买、其中一个因共享账户现金不足被砍，则标 ``cross_node_competition``——
  单节点归因会把根因记在被砍的那个叶的参数上。

记录侧：``MultiSystem::run`` 为父层和整棵子树的每个 SYS 各建一个 writer（同一 ``sys_sn`` 不跨
writer），节点表落整棵树：64B 定长条目
（``node_id`` / ``parent_id`` / ``kind`` / ``mode`` / ``sub_init_cash`` / ``name`` / ``sys_sn``），
``writer_count`` 与 ``node_count`` 和实际一致。``sys_sn`` 是记录归节点的唯一键；``mode`` 是节点
所属聚合自身的模式（嵌套中间层可以和外层不同）；``sub_init_cash`` 只对拥有独立账户的节点非零，
共享父账户的叶节点填 0。header flags bit0（``parent_mm_overridden``）的语义是「调用方给
父层配置了真实 MM」：预置组合默认父层是 ``MM_Nothing``，该位为 0。该位只作说明——父层在三种
模式下都不经 MM 决策（A 由 L2 合成、B 由 quota、C 由叶层自己的 MM 在共享账户上决定），所以父层
MM 行为空是正常现象，不产生 caveat；单系统该位恒 0。父层目标在下单前按净建议与当前持仓换算
记录；父层成交在 run 结束时从父账户增量回放为 FILL 记录，因此父层 G1 与 ``trade_list`` 一致。
父层二次下单的执行缺口同样记账：不可交易/拒单记 ``E_REJECT``，现金不足缩放、保证金购买力缩减、
整手不足记 ``E_CUT``，统一 ``part=PART_SYSTEM``、``layer=3``（属 L3 指令合成，归节点轴、不进
``part`` 排名，但损耗计入执行段总量）。嵌套组合的中间聚合层只进节点表
（``kind=PF``）：它对外层而言是影子信号源，其父层决策不单独入账，故中间层不产生成交与目标记录。

账户事件只由持有真实账户的层写出；单系统的数量事件回放持仓、公司行为缩放目标，A/B 的影子
叶层不带账户事件。多 sys 且发生数量变化时标 ``multi_sys_events_unscaled``；纯利息或融资费
仅在账户层记一次成本，不标该项。因子段的权重口径默认取单系统目标持仓；多系统 run（Mode C）
默认改用「各叶系统意图权重之和」作为组合暴露（``summary.json`` 的 ``weight_basis="intent"``，
逐行 ``q=E``），仍然输出因子明细，但 G2b/G3/``closed`` 不通过、``headline`` 为 ``null``，因为
意图权重不保证与真实账户权重一致；显式设置 ``allow_intent_weight=true`` 才允许该口径的闭合结论。
父层二次下单摩擦仍只出现在执行段。读端必须同时看 ``weight_basis`` 与 ``closed``。

归因侧：计算
------------

.. code-block:: python

    from hikyuu.analysis.attribution import (AttributionOptions, compute_attribution,
                                             run_attribution)

    options = AttributionOptions(run_dir, market_data_dir, price_source="auto")
    result = compute_attribution(options)                 # 只算，不落盘
    result = run_attribution(options, "/path/to/out_dir")  # 算 + canonical 八件 + report.txt

    # 因子段：给出 factor_input 目录后一并计算，缺省只出执行段
    factor_options = AttributionOptions(run_dir, market_data_dir,
                                        factor_input_dir="/path/to/factor_input")
    result = run_attribution(factor_options, "/path/to/out_dir",
                             personal=True, evidence=True)

``run_attribution`` 是常规入口：一次算出全部交付物（``out_dir`` 下的 canonical 八件、``report.txt``，
按需再加 ``report_personal.txt`` 与 ``evidence_pack.json``），``compute_attribution`` 只返回结果。
两者都只跑一遍引擎，落盘不再触发第二次计算。

``price_source`` 取 ``auto``（有 ``prices.csv`` 用快照，否则 KData）、``csv``（强制快照）或
``kdata``（强制 hikyuu KData）。两种价格源都在读取端按 ``×1e4`` 定点；``prices.csv`` 覆盖 run
所需标的时，同一 run 在两种模式下输出一致。KData 用 ``NO_RECOVER`` 日线收盘价并按 run 的
NAV/成交日期窗口取数，窗口首日无 bar 的标的会补前置收盘价，停牌取最后有效价；
``market_data_dir`` 仍只提供 NAV 与账户事件，可留空并回退到 ``run_dir/market``。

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

**闸门失败时，报表只写“归因不成立 + 失败项 + 原因”，不打印任何损益数字。** 这不是排版选择：
未通过闸门的分解不能进入决策，避免读者从失败结果里挑一个数字当真。节点表的因子列由
``factor_rows.csv`` 的 ``node_id`` 填充，特质列由 ``specific_rows.csv`` 填充；两类节点行按因子和特质
求和等于根节点贡献，但需每期期初账户有非零目标名义额、且同一标的不被不同节点反向持有——节点
份额是节点毛名义额占账户毛名义额的比例，全空仓的一期没有节点承担基准暴露，这类情况下节点行之和
不等于根，出现时标 ``node_rows_mismatch``。没有目标暴露的节点相应列留 ``—`` 并明确标注。

读取端用**复用缓冲顺序读**：56B 定长记录每次读入约 1MB 缓冲后按偏移解析，不做整块拷贝，
也不把原始记录物化进容器——一遍扫描只建 ``(date, stock, side)`` 的原因索引（裁剪、整手、拒单
与延迟）与成交索引。因此进程内存取决于成交数与原因记录数，而不是记录总数，也不随单个 chunk 的大小增长。

归因行按 ``(stock_id, sys_sn, node_id, part, event, side)`` 分行：一条记录只带 run 内局部的
``stock_id``（从 1 起、按首次出现顺序分配、不跨 run 稳定），引擎会经 header 的 stock 表把它
反查成 ``market_code`` 一并返回。跨 run 对比请用 ``market_code``，不要用 ``stock_id`` 对齐。
多标的 run 的同一 ``part``/``event`` 会各占一行，不再被合并。``node_id`` 取自记录本身（一个
writer 只记一个节点），因此嵌套 run 可以按节点核对。``E_FILL`` 的手续费行由成交成本产生、没有
对应的决策环节，``part`` 记为 ``PART_INVALID``（11），不代表记录非法。

缺口按**原因链**归因。某日缺口相对前一日新增加的部分记到当日的原因记录上：裁剪
（``E_CUT`` / ``E_LOT_ROUND``）、被丢弃的请求（``E_REJECT``，按被拒数量在终点结算一次）与延迟
请求（``E_DELAY``）按各自挡住的数量分摊，所以止损延迟出场的成本落在止损上、信号延迟的落在信号
上，资金不足被拒的记在 ``PART_MONEYMANAGER``；没有变大的缺口沿用前一日的归因——资金不够而少买
的那部分，此后每一天都记在造成它的那一跳裁剪上；缺口缩小时后加入的原因先退出，延迟单成交后
剩下的缺口回到它下面的裁剪上。窗口起点处已经存在的缺口，回溯到该标的、该方向最近一次有原因
记录的那一天，缺口没有变就沿用其归因；有原因记录、但缺口此后已变化的不沿用，并标
``unallocated_before_window``。没有任何记录能解释的部分单独成行，记 ``part=12``
（``UNALLOCATED``，Python 侧为 ``hikyuu.analysis.attribution.PART_UNALLOCATED``），不会被摊进
``PART_INVALID``——它意味着埋点有漏，必须看得见。

``q_target`` 的两个边界：止损或强制平仓（价格已穿过止损价、保证金强平、外部 ``sellForce``）
把目标记成 **0**（清仓意图）。若当日受 T+1、停牌或涨跌停限制只能成交一部分，未成交的持仓会
形成缺口，原因链把它归到制度约束（``T_PLUS_1`` 等），而不是把目标改写成残量来抹平——后者会把
「想平但没平掉」的后续盈亏错误地记成主动持仓决策。送股、转增、缩股改变持仓数量时，目标按同一
比例换算，不会因为股数变了而出现假缺口（仅限单系统的 run；多 sys 的嵌套 run 里账户事件无法按
系统拆分，见「多系统与嵌套模式」）。

执行段闭合公式（多空分账、禁止净额化）::

    gap[t-1][d] = q_target[t-1][d] − q_actual[t-1][d]    d ∈ {long, short}
    L[t]        = Σ gap[t-1]·Δp + cost[t]                空头侧 Δp 取反
    cost[t]     = 滑点 + fee                             滑点 = Σ|Δq|·|p_fill − p_close|
    Vpre[t-1]   = NAV[t-1]                               收盘净资产 Σq·p+cash；fee 取自 trade_list.csv
    exec[t]     = −L[t] / Vpre[t-1]

``cost[t]`` 是区间末日（第 ``t`` 日）成交的摩擦，落在 ``(t−1, t]`` 的末日一侧：
它已体现在
``nav.csv`` 第 ``t`` 日收盘净资产与前一日的差额里（成交价与收盘价之差即滑点，
``fee`` 随现金扣减），与 G2a 的 NAV 递推同区间，不得记到 ``(t−2, t−1]``。
``trade_list.csv`` 的 ``price`` 列是实际成交价（与 FILL 记录的 ``price_out`` 同源），
不是当日收盘价。

融资利息与借/还费用按 ``account_events.csv`` 的实际日期进入相应 NAV 区间的账户成本，
另出 ``stock_id=0``、``market_code=ACCOUNT``（纯账户）或对应标的的 ``event=7`` 行；
``event=7`` 只用于 canonical 归因行，不是决策流水的第八种事件。因子与执行贡献
按同一 Carino 系数链接。

闸门：

=======  ==========================================================
闸门      含义
=======  ==========================================================
G1       重放一致性：按 ``(date, stock_id, side)`` 汇总的成交重放与 ``trade_list`` 一致
         （影子记录不参与）
G2a      内部闭合：持仓路径 + 成本递推与 ``nav.csv`` 闭合（含分红、送转、出入金等账户事件）
G2b      因子段单期恒等式：Σ(x_p−x_b)·f + u = r_p−r_b，残差 < 1e-9
G3       区间闭合：因子 + 特质 + 执行 = 实际相对基准超额，残差 < 1e-3 pp（字段为小数口径，
         即 1e-5）且无真缺价（``price_missing``）；停牌取最后有效价、Δp=0，不算缺价。
         真缺价时标 ``price_missing: undecidable``；外部转入转出、股票划转按 G2a 同一估值从
         ``ra`` 扣除，空头持仓调整按送转同口径计入收入，历史五列事件按外部流量扣除并标
         ``account_bridge=legacy_assumed_external``；缺价导致无法桥接才标
         ``account_bridge=unavailable``、不宣称 G3 通过；单 sys 的现金分红与送转已桥接，
         可参与闭合
=======  ==========================================================

G0 是外部的 golden 回归（canonical 输出与基线逐项一致），不在引擎输出的 ``gates`` 里。

``closed`` 是 G1、G2a、G2b、G3 全部通过的总判定，且只在给出 ``factor_input`` 时求值；只出
执行段时恒为 ``False``。

G2a 的递推需要 ``market/account_events.csv`` 里的账户事件：分红/出入金按净资产桥接量记入，
送转、缩股与股票转入转出按持仓数量计入（当前仅对单位与本位币估值系数均为 1 的股票口径可直接
闭合）。事件日期落在两个 NAV 日期之间时，归入 ``(前日, 当日]`` 区间。容差为
``1e-6 × max(1, max|NAV|/1e5)``（元，CSV 保留 6 位小数）。停牌或休市日没有有效新收盘价时
取该标的最后有效收盘价；正价格缺少首个历史值才是真缺失，G2a 报
``price missing at <date>``。非有限 NAV/账户事件拒绝计算，不以 NaN 冒充闭合。

因子段的区间实际收益按 TWR 扣除外部流量：
``ra[t] = (NAV[t] − NAV[t−1] − Σflow[t]) / NAV[t−1]``，其中 ``flow`` 是现金事件的 ``cash``
加上数量事件的 ``signed_qty × close(t)``（``t`` 为区间末日 NAV 日期，与 G2a 同一估值）。
数量事件先按标的与多空两侧净额再取价，净额为零（如当日转入又转出）不取价、不计流量；
分红与送转作为投资收入计入
``r_p``，不从流量中扣除；非零净额的事件标的缺价时无法桥接，G3 不通过。
当前五/六列账户事件没有合约乘数与逐标的汇率：非 1 合约单位或未预换算的跨币种持仓，
即使 G2a 失败也不能据此判为归因算法错误，须提供统一本位币估值输入或升级事件契约。

因子段需要外部 ``factor_input``（``factors.csv`` / ``exposures.bin`` /
``benchmark_weights.bin``，可选 ``market_cap.bin``，``stock_id`` 用本次 run 的 stock 表）。给定
时按目标持仓派生权重、横截面回归估计因子收益（有 ``market_cap.bin`` 时按 ``√自由流通市值`` 做
WLS，缺失或不齐时退化为等权 OLS 并标 ``factor_regression_ols``；截距项单列为 ``MARKET`` 因子，
把市场收益与现金拖累分开）。五层结构逐期展开为：
L1 组合权重 × 因子收益、L2 基准权重 × 因子收益、L3 期初主动暴露 × 因子收益、L5 暴露变化 ×
因子收益、L4 交易/成本（执行段单独报告），前四项按 Carino ``k_t/K`` 链接到区间，并与执行段共用
同一个 ``k_t/K``。``factor_rows.csv`` 除合计 ``contribution`` 外另给
``static_contribution``（L3）与 ``timing_contribution``（L5），两者之和为因子择时部分；
``factor_contribution`` 仍是含 L1/L2 的合计值，不重复相加。``factor_rows.csv`` 按记录里的
``node_id`` 出节点行（一个 writer 只记一个节点；ledger 无该 sys 的记录时回退 ``trade_list.csv`` 的
``node_id``，``target_position`` 的 ``node_id`` 只用于校验 writer 一致）：各节点的目标市值份额同时
拆分基准暴露，因子收益与 Carino 平滑因子全树共用根节点估计；账户有持仓时节点行按因子求和等于
根节点净贡献，不另出 root 聚合行。``specific_rows.csv`` 用同一份额拆分个股残差与账户级公司行为
收益，同样在有持仓时节点行求和等于根特质收益；特质不拆配置/时机（根节点也没有该拆分）。

**节点行恒等的前提**：份额是「节点毛名义额 / 账户毛名义额」，因此①全空仓的一期（含期初尚未建仓
的第一期）没有节点持有目标——份额缺失或全为 0——根节点的基准暴露 ``−x_b·f`` 与 ``−Σw_b·u`` 没有
节点承担；②同一标的在不同节点持反向净头寸时 ``Σ|节点净额| > |账户净额|``，份额之和大于 1。两种
情况下每行本身都对，但节点列加起来不等于根，引擎标 ``node_rows_mismatch``；报表照常给根节点结论，
节点列不得当合计使用。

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

函数在 C++ 核心里先调用 ``mf.get_all_scores()`` 触发计算，再取 ``get_all_src_factors()``（已标准化/中性化
的逐日原始因子），由 ``buildFactorInputFromRaw`` 统一按 ``decision_ledger.header`` 的 run 内
``stock_id`` 映射并写出；Python 侧只转发，不维护第二套映射或写盘逻辑。传入的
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
JSON 文件按市场代码给出权重或自由流通市值。命令只解析参数并调用 ``build_factor_input``，不复制
映射、校验与写盘逻辑。

``--benchmark-block`` 直接取 ``sm.get_block(类别, 名称)`` 的当前成分：成分代码补登进 run 的 stock
表（只补身份，价格仍从 KData 按 ``market_code`` 读），未给显式权重时按等权，并固定输出
``benchmark_static_current`` / ``benchmark_lookahead`` / ``benchmark_weighting=equal`` caveat。
显式 ``--benchmark-weights`` 优先，此时标 ``benchmark_weighting=provided``。这是当前静态成分基准，
不是同期指数超额；历史成分权重仍不纳入。独立 CLI 需要 ``--config`` 初始化 StockManager 才能查
板块；MultiFactor 宇宙必须覆盖补登后的整个 stock 表。

**当前边界**：``factor_input`` 的 ``stock_id`` 是 run 内局部 ID。不使用 ``--benchmark-block``
时，基准权重仍只能覆盖 run 的 stock 表里已有的标的，否则显式拒绝；不会静默生成“缺失基准”的
闭合报表。

canonical 输出目录固定八个文件：``summary.json``、``exec_rows.csv``、``factor_rows.csv``、
``specific_rows.csv``、``path_rows.csv``、``rebalance_rows.csv``、``gates.json``、
``caveats.json``。行按固定键排序，浮点统一保留 12 位小数。
``specific_rows.csv`` 的列为 ``node_id`` / ``contribution`` / ``q``（``q`` 随 ``weight_basis``
为 ``M`` 或 ``E``）。
``path_rows.csv`` 的列为 ``exit_date`` / ``exit_price`` / ``exit_qty`` / ``horizon_date`` /
``horizon_price`` / ``market_code`` / ``node_id`` / ``notional`` / ``opportunity`` / ``part`` /
``stock_id`` / ``q``，``q`` 恒为 ``S``（影子持仓依赖假设，见下）。
``rebalance_rows.csv`` 的列为 ``date`` / ``node_id`` / ``trigger`` / ``source`` / ``trades`` /
``turnover`` / ``cost`` / ``cost_bp`` / ``target_change`` / ``gap_notional`` / ``unfinished`` /
``cost_pp`` / ``gap_loss`` / ``l5_effect`` / ``net_effect`` / ``q``（行级 ``q``：带 L5 的行为
``E``，否则 ``M``；无 L5 时两列为空），见「再平衡批次」。
``exec_rows.csv`` 在 ``part``/``event`` 后给 ``reason``（``14`` 滑点、``15`` 费用，二者同属
``SP`` 与 ``E_FILL``，靠它保持分行；缺口行带成因记录的 ``reason``，未记录时为 0），末列 ``q`` 为 ``M``；``factor_rows.csv``
末列 ``q`` 在 ``weight_basis="target"`` 时为 ``M``、在 ``"intent"`` 时为 ``E``。``summary.json`` 除
``factor_diagnostics`` 外还给出 ``rebalance``（批次行与 ``trading_days``，见「再平衡批次」）、
``part_stability``（排序稳定性与换序校验，见「排序稳定性（换序重算）」）、``loss_tiers``
（执行损耗三档与不可优化下限，见「执行损耗三档与不可优化下限」）与 ``period``（实际统计窗口 ``[起始, 结束]``（右开区间，数字覆盖 ``(起始, 结束]``），``yyyymmdd`` 整数）、``weight_basis``（``target`` / ``intent``）、``price_gap_share``
（因缺价无法判定的缺口金额 / 全部缺口金额，金额按 ``abs(gap) × p`` 计，取值 0~1；反映的是可判定性，不是收益贡献，也不是缺价格数）、``rows_consistent``（执行行之和与
``execution_loss`` 是否一致）、``quality``（逐字段的度量等级：``M`` 实测、``A`` 分摊、``E`` 估计、``S`` 假设；
``intent`` 权重口径下的收益字段标 ``E``，``node_rows`` 在嵌套 run 标 ``A``、单节点标 ``M``，
``risk_total`` 标 ``E``，有路径型行时 ``path_rows`` 标 ``S``）、``risk_total`` 与 ``risk_rows``（期均主动暴露 ×
因子收益样本协方差得到的 Euler 风险贡献，``risk_total`` 为样本期内的主动波动（不年化））、``headline``（仅 ``closed=true`` 时给对象，否则 ``null``）与
``anomalies``（按 ``unallocated_gap`` / ``rows_mismatch`` / ``price_missing`` 生成；未闭合时与
``headline`` 一起为 ``null``——诊断数字同样来自未通过的分解，不能留在包里）。
嵌套 run 另在 ``summary.json`` 输出 ``node_parts``：按 ``node × part`` 折叠的执行损耗矩阵
（``node_id`` / ``parent_id`` / ``mode`` / ``part`` / ``loss``），与 ``exec_rows`` 同源；单系统
不输出该字段。

``factor_diagnostics`` 给出两套视角：``correlation`` 按回归实际使用的权重（``√自由流通市值``）
加权，``vif`` 是其逆矩阵对角线，``vif_max > 5`` 标 ``factor_collinear``——判定跟随估计量本身；
``correlation_raw`` 是原始暴露的相关矩阵，仅供描述，不参与判定。``weighting`` 记录实际口径：
``wls`` 表示各期都加权，``ols`` 表示各期都缺 ``market_cap.bin``（此时两套矩阵相同），``mixed``
表示部分期缺市值、按各期实际权重混合。某因子暴露无方差时相关矩阵不可逆，``vif`` 置 ``-1``、
``correlation`` 为空。

不给 ``factor_input`` 时只出执行段：``actual_excess`` / ``factor_contribution`` /
``specific_return`` / ``residual`` 返回 ``None``，不用 0 冒充"该段没有贡献"。

``caveats`` 的取值（固定顺序）：

- ``price_missing``：请求日期及此前均无该标的有效正价格，导致缺口损耗或成交滑点无法可靠计算；
  无当日 K 线的停牌/休市、零价占位均取此前最后有效收盘价，Δp=0 时不标本项；
- ``ledger_incomplete``：chunk 数或记录数与 header 计数不一致，或 writer 数超出 header 记录
  （多为回测中断，header 未回填），能读到的记录仍照常参与计算；
- ``unallocated_gap``：出现了 ``part=12`` 的行，即有缺口找不到任何原因记录；
- ``unallocated_before_window``：未分配的缺口形成于窗口首日之前——该标的、该方向在窗口外确有
  原因记录，但缺口此后已变化、无法沿用，属于窗口截断而不是埋点缺失；放宽窗口即可消除；
- ``params_missing`` / ``params_hash_mismatch``：参数快照缺失或与 header 不符（含按快照文本重算
  哈希仍不一致，或调用方给出的 ``expect_params_hash`` 不符），结果不可声称可复现；
- ``rows_mismatch``：``exec_rows`` 的费用/滑点之和与 ``execution_loss`` 不一致，通常意味着成交
  行被截断或同一成交被重复分摊，``closed`` 随之为 ``false``；
- ``node_rows_mismatch``：节点行按因子或特质求和与根节点不一致——空仓期的基准暴露没有节点承担，
  或同一标的跨节点反向持仓使份额之和不为 1。根节点数字仍然成立、``closed`` 不受影响，但节点列
  不能当合计使用；
- ``positive_exec_contribution``：至少一行执行贡献为正（少亏）。符号不预设，但每个正贡献都要能
  对回具体成交；它本身不是错误，只是提示读端不要拿"执行损耗必须为负"当判据；
- ``target_over_leverage``：目标持仓按毛名义额（`Σ|q| × p`）超过 `Vpre`，多为目标生成侧的
  杠杆/单位错误；执行损耗仍照常输出，但不能据此声称目标路径可执行；
- ``multi_sys_unaggregated``：run 内有多个 sys 但**没有可用的节点表**（旧 run 或节点表残缺），
  损耗只能按 sys 并列相加，未能按父子层级归位；模式 C 的「父 = 子之和」是精确的，不标此项；
- ``multi_sys_events_unscaled``：多 sys run 带数量变化账户事件，事件无 ``sys_sn`` 归属，
  无法按系统缩放目标/回放持仓；纯利息和融资费单列为账户成本，不误标此项；
- ``mode_a_sub_clip_absorbed``：模式 A 的父层目标由子层信号合成，子层的裁剪已被吸收进父层目标，
  父层损耗只反映二次下单摩擦，不含子层自身的裁剪损失；
- ``mode_a_netting``：模式 A 的叶层在同一标的、同一日同时持有多头与空头信号——父层用净暴露合成
  目标，两侧会互相抵消（未开融券时负值被钳为 0），父层不会按叶层原意分别下单；
- ``cross_node_competition``：模式 C 下同一标的、同一方向有多个叶系统在同日被裁剪，且当日出现过
  资金不足的拒单——单节点归因会把根因记在被砍的那个叶的参数上，而钱是先被另一个叶用掉的；
- ``gap_attribution=cause_chain``：缺口按原因链归因（新增部分记当日裁剪与延迟、未变部分沿用前一日）；
- ``fx_live_rate_unattributed`` / ``fx_static_rate_folded``：汇率口径说明；
- ``factor_regression_ols``：``market_cap.bin`` 缺失或当期样本不全，因子收益按等权最小二乘估计；
- ``factor_collinear``：``vif_max > 5``，或 VIF 无法计算（零方差因子/矩阵不可逆，``vif_max = -1``），
  单因子贡献的分配不可靠（总量仍然可加）；
- ``factor_rank_deficient``：暴露矩阵秩亏，回归系数不唯一；
- ``risk_unavailable``：因子收益样本不足或协方差为零/奇异，Euler 风险分解无定义；不出
  ``risk_total`` / ``risk_rows``，不用 0 冒充无风险；
- ``factor_segment=unavailable``：未给 ``factor_input``，或因子段被拒绝（多 sys 未开启
  ``allow_intent_weight``、样本不足等），原因见对应闸门 reason；
- ``account_bridge=unavailable``：账户事件在当期缺价，无法把外部流量从 ``ra`` 扣掉；G2b 可单独
  报告，但 G3/``closed`` 不通过，不能冒充已桥接；
- ``account_bridge=legacy_assumed_external``：历史五列事件没有 ``kind``，无法区分分红/费用/划转，
  统一按外部流量从 ``ra`` 扣除；这是信息性提示，不阻塞 G3，但假设必须可见，不冒充"已分类"，
  仅在因子段闭合时输出。单 sys 的现金分红与送转已桥接，不触发本项；
- ``path_fill_unavailable=N``：N 条路径型退出在 ``trade_list`` 中找不到成交后持仓相符的
  减仓成交（多为卖出被拒或流水不完整），这些退出不出行；
- ``path_horizon_unavailable=N``：N 条路径型退出没有可用的 T+n 价（无价格序列、T+n 越界或
  缺价），不出行；
- ``path_segment_shadow_excluded``：A/B 嵌套 run 的叶层成交是影子成交、不在 ``trade_list``，
  路径型行只覆盖单系统与模式 C 叶节点；本项为结构性提示，不影响其他段；
- ``path_hold_days=N``：影子持有期为 N 个交易日（实际生效值，已钳制最小为 1）。

路径型部件的影子归因
~~~~~~~~~~~~~~~~~~~~

路径型部件（ST/TP/PG）的退出不是执行损耗：它们按策略意图出场，出场后一段时间的走势不属于
执行环节。归因把它们作为**反事实证据**单独报告，不并入执行段，也不进入闭合公式。

证据链：ST/TP/PG 成交后写入 ``trigger=7`` 的 target 记录（成交后实际持仓 + 触发部件），引擎
按 ``(stock, sys_sn)`` 重放 ``trade_list`` 的成交前缀持仓，减仓成交的成交后持仓与某条路径型
记录相符时才认领该笔退出——同日多次减仓按各自不同的成交后水平区分，与文件顺序无关。认领后
影子持有 ``path_hold_days``（默认 ``10``）个交易日，计算
``opportunity = |exit_qty| × (exit_price − horizon_price)``（多头；空头取反），正数表示“退出
是好决策”。``notional = |exit_qty| × exit_price``，只按名义额取 Top ``path_top_n``（默认
``50``，``0`` 为全量，全序按名义额降序、同额按退出日期与 ``stock_id`` 升序，保证可复现）。
路径型 target 被排除出目标状态、``lookback`` 与节点轴：它是证据，若混进目标链会抹掉 T+1
锁定等真实缺口。

``summary.json`` 在存在路径型退出时给出 ``path_exit_total``（窗口内路径型 target 总数，含未
产出行者）、``path_fill_unavailable``（无匹配成交）、``path_horizon_unavailable``（无 T+n
价）与 ``path_rows`` 数组（字段同 CSV）。窗口 ``start_date`` / ``end_date`` 同样约束路径型
退出，与执行段口径一致。A/B 模式的叶层成交是影子成交、不进 ``trade_list``，路径型行只覆盖
单系统与模式 C 叶节点，A/B 嵌套 run 无条件标 ``path_segment_shadow_excluded``。

再平衡批次
~~~~~~~~~~

再平衡不是第四个分项，而是同一笔执行损耗按“哪次交易”切的另一种分法。引擎把同一天同一节点的
订单与目标变更聚成一个批次，键为 ``(date, node, trigger)``：``trigger`` 取当日首个意图类
``target`` 记录（``periodic`` / ``threshold`` / ``cash_flow`` / ``signal`` / ``stoploss`` /
``gate``）；当日只有成交而没有意图 ``target`` 时标 ``within_band``，即被动成交（延迟补单、分红再投
等，不算主动再平衡）；既无成交、目标也没有变化的维持日不产生批次。

每个批次输出在 ``AttributionResult.rebalance_rows``（与 ``rebalance_rows.csv`` 和
``summary.json`` 的 ``rebalance`` 块同源）：``trades`` / ``turnover``（换手金额）/ ``cost``
（滑点与费用的金额）/ ``cost_bp``（成本按换手金额归一化成 bp，跨批次可比）/ ``target_change``（目标变动
名义额）/ ``gap_notional`` 与 ``unfinished``（``|gap| / |目标变动|``，只统计当日记录真正动过的
标的）/ ``cost_pp``（与执行行同期的收益率口径）。因子段可用时另给 ``l5_effect``（批次开启期
该节点的择时项，q=E）与 ``net_effect = l5 − cost_pp − gap_loss``（带符号，可能为正）；因子段
未跑时两者为 ``null``，报表只声称成本。

对账口径：批次 ``cost_pp`` 之和不超过执行段成本行之和；``gap_loss``（未完成缺口的机会损耗）按
批次开启期计，缺口本身继续按逐日盯市留在执行段。人读报表新增【再平衡】块（触发次数 / 未交易
天数 / 消耗 = 缺口 + 滑点费用 / L5 影响 / 净效果 / 按 ``trigger_reason`` 计数）；证据包通过时
新增 ``rebalance`` 块（``batches`` / ``passive`` / ``cost_pp`` ``r1`` / ``gap_loss_pp`` ``r2`` /
``l5_pp`` ``r3`` / ``net_pp`` ``r4``），闸门失败时同样整体为 ``null``。
L5/净效果只在具备择时项的批次上聚合：窗口末日的批次没有后续期，其成本不计入这组
数（报表注明排除个数，pack 写 ``excluded_batches``）——四个数因此保持闭合。

drill 查询
~~~~~~~~~~

``attribDrill`` / ``hikyuu.analysis.attribution.drill`` 在已算出的结果上按维度过滤聚合，不重算：
``segment`` 取 ``exec`` / ``factor`` / ``specific`` / ``path``（空串只返回执行段）；``node_id`` /
``stock_id`` 为 ``0`` 时不限，``part`` / ``reason`` 为 ``0xFFFF`` 时不限；``factor_name`` 精确
匹配；``date_start`` / ``date_end`` 按 ``exit_date`` 过滤路径型行；``max_rows`` 限制明细条数
（默认 ``100``）。返回 ``rows``（命中条数）、``sum_pp``（贡献之和，收益率口径； 路径型段为
机会损益金额）、``share_of_item``（本段分母：执行段为 ``execution_loss``，因子/ 特质段为对应
总量，路径型段为全部路径行之和）与 ``q``（``M`` 或 ``S``）。

过滤维度按段不同：执行段为 ``node_id`` / ``part`` / ``reason`` / ``stock_id``；因子段为
``node_id`` / ``factor_name``；特质段只有 ``node_id``；路径型段为 ``node_id`` / ``part`` /
``stock_id`` / 日期窗口。``date_start`` / ``date_end`` 仅在路径型段生效，其余段忽略。
``rows`` 是**全量命中条数**，``detail`` 只保留前 ``max_rows`` 条样本，两者不等。
Python 侧 ``drill`` 只组装 filter 并转发到 C++ ``drill_attribution``，过滤与聚合只有一套实现。

证据包（evidence pack）
~~~~~~~~~~~~~~~~~~~~~~~

给 AI 消费者的不是报表而是**索引**：``basis`` → ``gates`` → 数字区，顺序固定。数字
（``h1`` 总超额、``h2`` 因子、``h3`` 特质、``h4`` 执行、``eN`` 执行子项、``fN`` 因子子项）带全包
唯一的 ``ref``；``caveats`` 与 ``drill`` 用的是 ``id``（``cN`` / ``dN``），不是 ``ref``。
``gates`` 每项统一为 ``{passed, reason}`` 对象，另有 ``verdict``（``PASS`` / ``UNUSABLE``）与聚合
``reason``。``basis`` 暴露口径本身：``period``（实际统计窗口，ISO 日期或 ``null``；右开区间，数字
只覆盖 ``(起始, 结束]``）、``right_open=true``、``run_id``、``writer_count``、``nest_mode``、
``weight_basis``（``target`` / ``intent``，未跑因子段时为 ``null``）、``decision_ledger_available``，
以及 ``exec_basis`` 的 ``method`` / ``gap_alloc`` / ``price_gap_share``——这三项不改数字大小、只改
数字含义，缺了它们不同口径的数会被并列比较；``price_gap_share=0`` 也照常输出。旧 canonical 无
``period`` 时输出 ``null`` 并补 ``period_unavailable`` 提示，不写空日期。

闸门未通过时 ``headline`` / ``breakdown`` / ``anomalies`` 一起为 ``null``，只保留 ``basis`` /
``gates`` / ``caveats`` / ``drill``：失败包里只指“能查什么”（条数，不带损益），不递一个看起来像
结论的数字，也不写 ``truncated``（没有任何子项被展示）。通过时 ``breakdown`` 按
``part × reason``（执行）与因子名聚合子项，数字一律取 canonical 原值（builder 不重算总额；行级
合计与总额不符时保留总额并靠 ``rows_consistent`` 提示）；``anomalies`` 只可能含
``unallocated_gap``，其余异常码必然伴随闸门失败、其说明读 ``gates``。子项按 ``|pp|`` 降序取前 20
项、全文不超 8000 字符，超限先减子项再减 ``caveats``，截断时写
``truncated: {shown, total, caveats_shown?, by}``（``by`` 为 ``abs_contribution`` 或
``abs_contribution+caveats``）——不写就会被读成“只有这些”。未知原因码输出 ``UNKNOWN_<n>``、未知
部件输出 ``INVALID``，不折叠成合法枚举。通过包另带 ``part_stability``：``leader`` / ``gap_pp`` /
``sortable`` / ``shapley_available`` / ``covered_days`` / ``excluded_chains`` / ``untried_chains`` /
``leader_covered`` / ``flipped``；失败包该块为 ``null``，不留半个排序结论。通过包另带
``loss_tiers``：六档金额（pp，``t1``..``t6``，``t1`` 为规则/市场档即不可优化下限）与
``rule_given_share``（``t7``）；失败包该块为 ``null``。一个 ref 只对应一个数，叙述引用金额或
占比不会二义，重名 ref 在包校验时抛错。

入口：``build_evidence_pack(source)`` 由结果（也可直接给 options，内部算一遍）组装；
``write_evidence_pack(source, out_dir)`` 写 ``evidence_pack.json``。归档回放用
``build_evidence_pack_from_canonical(run_dir, canonical_dir)`` 读 canonical 目录，与直接组装
逐字节一致（同等 12 位量化）。``writer_count`` / ``nest_mode`` / ``decision_ledger_available`` 取自
``decision_ledger.header``（无 header 时最后一项为 ``false``，不冒充已采集）；``portfolio`` /
``benchmark`` / ``allow_intent_weight`` / 停牌天数暂无 canonical 来源，包里不虚构这些字段。

叙事校验（validate_narrative）
~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~

``validate_narrative(text, pack, lang="auto")`` 是 AI 叙事的机器闸门：结论只有 ``PASS`` 或
``REJECT``，没有“改一改再发”；返回 ``{"verdict", "lang", "reasons": [{check, detail}]}``。
扫描前先做归一化：全角数字、``．``、``％``、全角与 Unicode 正负号（``－`` / ``＋`` / ``−`` /
``–`` / ``—`` / ``﹣``）转半角，零宽字符剔除。千分位不在归一化范围，会被拆成两段而拒收（宁严勿宽）；
中文数字扫不到，由抽样复核（§6.3 第三票）兜底。
正文括号必须配对，不配对即整篇拒收——否则后续句子会被吞入同一句，ref 与 q 措辞检查失效。
十项检查：① 数字必须能按原值在 pack 中找到（数值恒等、``2.30`` 与 ``2.3`` 视为同值；日期、年份、
``[ref]`` 内数字、行首序号（``N.`` / ``N)`` / ``N、`` / ``（N）``，序号点后须非数字，行首
``8.06`` 不当序号）不计，但日期须落在 pack ``period`` 或 drill ``window`` 的时间范围内，
越界即拒（pack 无可比对时间范围时跳过）；百分比改写一律拒收）；
② 首次引用的数字，所在句内必须有 ``[ref]``（同一数字重复引用不必再带；句界是 ``。！？!?``，
换行不切分——设计样例按窄栏硬换行，括号 ``（）`` 内的句号也不切分）；③ ref 必须可解析
（``h/e/f`` 带数字与 ``q``，``c`` 是 caveat、``d`` 是 drill）；④ 不许重算（等价于 ①，
pack 之外的数一律拒收）；⑤ ``q=E/A/S`` 分别必须出现“估算 / 分摊 / 假设”（英文 ``estimat`` /
``allocat`` / ``assum``），因果句（“造成的 / 归因到 / 就是因为”/ ``causes``）还必须带“分摊”；
⑥ 闸门失败的叙事禁数字、禁“结论 / 建议 / 最值得”章节（英文 ``conclusion`` / ``recommend``）；
⑦ 至少转写一条 caveat（``[cN]``）；⑧ 建议必须绑定 drill 批次（“现在不能给的建议”仅标题行豁免，
挂在它下面的真实建议仍须绑定）；
⑨ 正文不得出现 pack 之外的字段名或枚举（snake_case / UPPER_SNAKE 标识符须能在 pack 里找到）；
⑩ 正文不超过 350（中文按汉字计、英文按词计，仅短的章节标题行与 ``[ref]`` 不计，标题行内数字也不计；
设计 §7 样例实测 248 字）、不同数值不超过 8 个、通过包必须出现“你 / 您”/``you``、
不得出现“本报告 / 综上所述”（英文 ``this report`` / ``in summary``），黑话（``pp`` / ``MM`` / ``AF`` /
因子 / 特质 / 暴露 / 缺口 / 闭合 / 闸门 及英文对应词）出现即拒，同句有括号补充视为已解释。
``【证据附录】`` / ``appendix`` 标题行之后是附录，不参与正文检查；标题须整行匹配（允许尾随
半角/全角冒号与加粗 ``**``），正文里一句“附录见下”不会吞掉后续内容。语言按 CJK 占比自动识别（>30% 为中文），可用
``lang="zh"`` / ``lang="en"`` 覆盖，其他取值直接报错、不静默回退自动识别。设计 §7 合格输出与 §8 合格回答的原文逐字收录为双侧正控
测试。

C++ 独立引擎（位于插件仓 ``hku_plugin``，不依赖 Python，默认不编译，需显式构建）：

.. code-block:: bash

    cd ../hku_plugin
    xmake -b hikyuu-attribution
    hikyuu-attribution --run-dir <dir> [--market-data-dir <dir>] \
        [--price-source auto|csv|kdata] [--config <hikyuu.ini>] \
        [--factor-input <dir>] [--start-date <yyyymmdd>] [--end-date <yyyymmdd>] --out <dir>

未显式给出 ``--market-data-dir`` 时，CLI 用 ``run_dir/market`` 提供 NAV 与账户事件；价格默认
由 ``--price-source auto`` 决定：有 ``prices.csv`` 用快照，否则从 hikyuu KData 读取。KData 模式
需要先初始化 StockManager（Python API 通常已初始化；独立 CLI 可传 ``--config``）。显式传入的
外部目录优先。若两处都没有 ``nav.csv``，引擎按 ``nav_unavailable`` 报错，而不是要求调用方准备
行情目录。

盘点窗口 ``start_date`` / ``end_date`` 各自独立生效（取值为 ``yyyymmdd`` 整数，与 run_dir 内的
日期同口径，``0`` 表示该侧不设边界）。该目标不随核心库一起链接：重新编译 ``core`` 之后需再执行
一次 ``xmake -b hikyuu-attribution``。产物在插件仓的 ``build/<mode>/<plat>/<arch>/attribution/``：macOS 下
after_build 把所需动态库拷贝到该目录并改写**副本**的加载路径，不动构建树里共享的库；Linux 下
rpath 为 ``$ORIGIN``。

异常产物处理：``target_position`` 缺失或截断时执行段拒绝计算（``target_unavailable``）；决策
流水没有任何记录时拒绝计算（``ledger_unavailable``），不把"未采集"当 0；``params.json`` 缺失
或与 header 的 ``params_hash`` 不符时只标 caveat，不阻塞出数。``nav.csv`` 缺少某个交易日、CSV
行格式错误时直接报错并指明日期或原始行，不做静默跳过；header 不足 256 字节时直接报
``truncated decision_ledger.header``。

叙事发布与 prompt 组装（publish_narrative）
~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~

AI 层是**可选增强且默认关闭**：本仓不做任何自动调用，也不内置 LLM 客户端。两个入口：

- ``compose_narrative_prompt(pack, lang="zh")``：按设计手册的提示词模板组装（规则在前、
  闸门与数字在后），``{{PACK_JSON}}`` 填入序列化后的 pack；
- ``publish_narrative(pack, narrative=None, narrator=None, lang="auto")``：发布闸门。
  ``narrative`` 缺省时可注入 ``narrator`` 回调（pack → 文本，由调用方自带 LLM 客户端），
  回调抛异常或返回非字符串均记为 ``ERROR``。结果返回
  ``{published, verdict, lang, reasons, narrative, prompt, fallback}``：

  - ``verdict`` 取 ``PASS`` / ``REJECT`` / ``ERROR`` / ``NO_NARRATIVE``；只有 ``PASS`` 时
    ``published`` 为真、``narrative`` 为待发文本；
  - 其余一律 ``published=false``，``fallback="human_report"``——调用方须改发人读表
    （``write_report``），不发 AI 叙事；设计手册的语义人工检查与抽样复核（第二、三票）
    仍由人工执行，机器闸门不替代。

  ``narrative`` 与 ``narrator`` 同时给出时以 ``narrative`` 为准；``lang`` 在未进入校验
  （``NO_NARRATIVE`` / ``ERROR``）时是 prompt 语言（``auto`` 解析为 ``zh``），校验后是
  validator 检测出的叙事语言。
  ``narrative`` 传入非字符串时同样只记 ``ERROR``（``check=0``）而不抛异常；``pack`` 缺
  ``gates.verdict`` 抛 ``RuntimeError``（与 ``validate_narrative`` 一致），``lang`` 非法抛
  ``ValueError``。

执行损耗三档与不可优化下限
^^^^^^^^^^^^^^^^^^^^^^^^^^^^^

``summary.json`` 的 ``loss_tiers`` 块按「有没有旋钮」拆分执行损耗，而不是按 part 值拆分：

- ``rule_given``：规则/市场给定档——整手对齐与整手裁剪（事件 ``E_LOT_ROUND`` 或理由码
  ``LOT_SIZE``，含父级下单时的整手截断）、最小交易量（``MIN_TRADE``）与停牌/涨跌停/无行情跳过
  （理由码 ``SUSPENDED`` / ``LIMIT_UP`` / ``LIMIT_DOWN``，由父级下单路径按 ``PART_INVALID``
  记录）。判定按理由码而非 part，理由码缺失的行不按规则处理。**只有这一档是不可优化的下限**。
- ``node_adjustable``：节点层可调档（``PART_SYSTEM`` 中不属规则档的裁剪，如资金缩放与交易
  管理器拒绝），旋钮在配额与节点权重上。
- ``part_adjustable``：部件层可调档（MM / SP / ST / TP / PG 的参数）。
- ``gate_reject``：门控拒绝档（资金不足、延迟超限、EV/CN 门控等的 ``PART_INVALID`` 拒绝）。
  它们可由参数或配置避免，因此**不得计入下限**，也不归属任何部件旋钮。
- ``unallocated`` / ``account_cost``：无记录解释的缺口与账户融资费用，单列，不混进上面各档。
- 各档配对 ``*_share``（该档 ``|loss|`` 占六档 ``|loss|`` 之和）；报表【损耗三档】同口径分列
  并给出不可优化下限。**不要把 ``PART_INVALID`` 或「非部件」占比当成下限**：下限只取规则/
  市场给定档，``PART_SYSTEM`` 的损耗可由调节点配额减少。无执行行时不下发该块，六档净额全零
  时仍下发（份额均为 0，表示“测到但相抵”而非“无行”）。
- 与【排序稳定性】的口径不同：排序按部件净额（``Σ|行|``，排除节点/未归因/账户费用行），三档表
  按桶净额（``Σ|桶|``，含正负抵减），两处分母不同源，不可相加或相互校验。六桶净额全零时报表
  打印「各档净额相抵为 0（已测量，非无执行行）」，仅块缺失（无执行行）时不渲染本段。

排序稳定性（换序重算）
^^^^^^^^^^^^^^^^^^^^^^^^^^^^^

``summary.json`` 的 ``part_stability`` 块回答「谁亏得最多」这一排序在裁剪链换序后是否仍成立：

- ``rows`` 按执行损耗绝对值降序；``gap`` 为最大与次大部件之差（比率单位，``0.005`` 即 0.5pp）；
  ``sortable=false`` 表示差距落在误差内，不得声称排序。
- 换序校验按日取损耗绝对值最大的前 20 日，将每条的「请求链」（同 ``intent`` 的裁剪记录与成交）
  按部件全排列重放（部件不超过 4 个时全排列，超过时把数量约束类合并为一簇）；每个部件的
  ``shapley_share`` 是逐排列平均后的损耗占比，未被链覆盖的部件为 ``null``（未度量，不是零）。
- 重放依赖运行目录中的 ``trade_context.w<n>.bin``：内置 FixedA 费用模型按落盘参数精确复现
  ``MoneyManager`` 的现金判定与整手；无法复现的链（如 ``MAX_POSITION``、非恒等汇率、
  ``FixedAPre2015`` 与自定义费用模型）整条排除并计入 ``excluded_chains``；损耗日落在分析窗口
  之外、无对应损耗度量的链同样计入 ``excluded_chains``；旧 run 没有该文件时
  ``shapley_available=false``、未尝试请求计入 ``untried_chains``。损耗为零的日子不携带排序
  信息，既不计数入 ``shapley_days`` 也不把部件置为已度量。
- ``leader_covered=false`` 表示顺序首位没有参与任何被度量的日：此时 ``flipped`` 不作判定
  （报表写「首位未被换序覆盖」），不得读成「未翻转」。
- ``flipped=true`` 表示换序平均后的首位与顺序首位不同。

对象图 diff（改了参数哪些 trade 变了）
^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^

``params.json`` 除 ``hash`` 与 ``params`` 文本外还落一份结构化 ``graph``：节点列表（``node_id`` /
``parent`` / ``sys_sn`` / ``label`` / ``kind`` / ``mode`` / ``init_cash``）与每个节点的 ``sys``
及 ``parts``（``tm``（含 ``margin``）/ ``mm`` / ``sg`` / ``st`` / ``tp`` / ``pg`` / ``cn`` / ``ev`` /
``sp`` 的类名与参数；``sys`` 部件不含 ``decision_ledger_*`` 记录参数，与 hash 口径一致）。
``hash`` 只能判等，``graph`` 才能判差；``hash`` 口径不变，旧 run 的
``params.json`` 与 header 自校验不受影响。

``diff_runs(run_a, run_b)`` 读两边的 ``params.json`` 与 ``trade_list.csv``，返回 ``RunDiff``：

- ``param_changes``：按 ``node_id`` / 部件 / 参数名定位，带新旧值；单侧缺失的项记为
  ``<absent>``（部件被移除时其 ``name`` 与参数一起列出）。旧 run 无 ``graph`` 时退回按快照
  文本逐项比对，以 ``graph_available=false`` 标明，此时没有节点身份。
- ``trade_changes``：按 ``(date, sys_sn, market_code, side)`` 键控，多笔同键按文件顺序配对，
  分类为 ``added`` / ``removed`` / ``changed``；股票以市场代码标识（由 header 股票表解析，
  无 header 时显示 ``#<id>``）。畸形行按行跳过并计入 ``trade_list_skipped``（``a`` / ``b``），
  不静默少报。
- ``pointer_available``：所有参数差异落在同一节点同一部件时才为真，``pointer_trades`` 给出该
  ``sys_sn`` 的成交差异；涉及多个节点/部件时为 ``pointer_ambiguous=true`` 且不给指向——差异
  不能归到某一套参数上，也不构成因果结论。仅运行级字段（``nest_mode``）变化时同样不给指向，
  报表明确写为运行级差异。缺 ``trade_list.csv`` 时 ``pointer.trades_available=false`` 且
  ``trades`` 为 ``null``，不写成空数组冒充“无成交变化”。

``params_hash_equal`` 需结合 ``params_available`` 读：任一侧缺 ``params.json``（或字段类型
不可读）时 ``params_available=false``、``params_hash_equal=false``，含义是“没得比”而非
“不一致”；``trade_list_available=false`` 时 ``trade_changes`` 也不代表“无差异”。
``node_id`` / ``sys_sn`` 是按树的遍历顺序分配的位置身份：两 run 之间增删子系统会让后续节点
整体重编号，其成交会被报成 ``removed`` + ``added``，需先确认节点结构未变再当作策略差异读。

``diff_runs(run_a, run_b, out_dir=None)`` 返回 ``RunDiff``：给出 ``out_dir`` 时同时写 ``run_diff.json``
（``schema`` 为 ``attribution.run_diff/v1``），``diff.text`` 是人读文本。不可指向时 ``pointer``
块只带 ``available=false`` 与 ``ambiguous``。

个人版一页纸
^^^^^^^^^^^^

``render_personal_report(source)`` / ``write_personal_report(source, path)`` 用同一份 canonical
``summary.json``（路径、输出目录或映射，同 ``render_report``）出个人版。个人版只换版式：压掉
节点树、风险段与逐行 ``q`` 展开，不重算任何数字；闸门失败时与完整版一样只输出失败项、不给损益。

八块内容：

- **一句话**：q 取 ``actual_excess``；超额与因子 / 选股 / 执行的一句话结论；只有 ``q=M/A`` 的
  分量才写进句子，``E/S`` 改写成「拆分含估算」，避免把估算当事实；残差超出误差带时附注。
- **钱从哪来**：因子按名称汇总（最多 6 项，其余指向完整版），负项标「拖后腿」，末尾给「合计
  （不含交易）」。
- **交易吃掉多少**：``loss_tiers`` 六档按「能不能调」换成个人措辞（钱不够 / 整手 / 部件裁剪 /
  闸门拒单 / 未归因 / 账户费用），合计等于 ``execution_loss``。
- **再平衡值不值**：触发次数按 trigger 拆分、未交易天数、消耗 = 缺口 + 滑点费用（与完整版同口径，
  只累加有择时期的批次）；①全部批次都有 ``l5_effect`` 且消耗舍入非 0.00pp → 给净效果；②全部
  批次都有 ``l5_effect`` 且消耗舍入为 0.00pp → 「期间没有可比较的消耗」；③任一批次缺
  ``l5_effect`` → 写「不声称」并给出未计入的批次数。固定注明它与执行段是同一笔损耗的两种切法，
  两栏不能相加。
- **一个具体例子**：取 ``exec_rows`` 中 ``|loss|`` 最大的一行，点名标的、持仓方向（多头侧 / 空头侧）、
  部件、事件与原因。
- **最该先看的一件事**：按 ``loss_tiers`` 绝对值最大的档给下一步建议——市场约束不可调、节点层
  查资金 / 配额、部件层查参数、门控查闸门、未归因先补数据、账户费用与策略无关。
- **三件必须知道的事**：选股不属执行归因、因子贡献是共同特征收益、报告只覆盖「目标 → 成交」。
- **想自己复核**：打开本次 run 的 ``params.json`` 核对 ``params_hash`` / hikyuu 版本，
  同一组参数重跑 ``trade_list`` 应逐笔一致；想看某笔用 drill 按日期与标的下钻；带 ``E/S`` 的数字
  是估算或假设，本页默认不写进一句话。

任一块数据缺失时保留块标题并写「未采集」、不填 0；``caveats`` 以「提示」保留。个人版不替代
完整版：跨策略比较、拆子策略 / 因子差异、查看逐行 ``q`` 需回到完整版。
