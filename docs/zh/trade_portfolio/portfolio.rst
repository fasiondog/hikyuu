.. py:currentmodule:: hikyuu.trade_sys
.. highlight:: python

.. _portfolio:

投资组合|PF
=============

在 Hikyuu 中，投资组合以系统交易策略为单位，可以使用不同目标、同一交易策略的组合。

.. note::

   ``SimplePortfolio`` / ``WithoutAFPortfolio`` 对应 :class:`MultiSystem`：**PF 本质就是 MultiSystem
   的一个预置配置**。
   本页描述的 ``PF_Simple`` / ``PF_WithoutAF`` / ``PF_SignalAggregate`` 是**预置工厂**，其**返回值为**
   :class:`MultiSystem`。也可直接使用 :class:`MultiSystem`（见 :doc:`../trade_sys/system`）。

   组合的执行范式由 :class:`MultiSystem` 自身持有的**运行模式**决定（经 ``set_mode`` 设定），三个工厂对应三种模式：

   PF 工厂只设定**顶层**模式；子系统可再嵌套任意模式的 :class:`MultiSystem`。嵌套时的账户拓扑、清仓语义与调仓节拍见 :doc:`../trade_sys/system` 的「模式嵌套与混搭」。

   .. list-table::
      :header-rows: 1

      * - 工厂
        - 模式
        - 定位
      * - ``PF_Simple``
        - B 资金配置
        - 配额划拨、子自主交易、父透传（FOF/MOM）
      * - ``PF_SignalAggregate``
        - A 信号汇总
        - 子系统为纯信号源，父按 L2 目标换算统一下单
      * - ``PF_WithoutAF``
        - C 共享账户兼容
        - 子系统直接在父真实账户上按自身 MM 交易（旧 Portfolio 行为）

   每个工厂另提供按模式字母命名的薄别名 ``PF_ModeA`` / ``PF_ModeB`` / ``PF_ModeC``（同一实现、
   参数一致、无行为差异），便于按模式检索对照。三个别名同时导出为内置部件
   （``core.pf.modea`` / ``core.pf.modeb`` / ``core.pf.modec``）：各自沿用对应语义部件的
   meta，参数与默认值不会漂移，可直接从注册表创建，如 ``part("core.pf.modea", ...)``。

   三个工厂返回对象的 ``name`` 固定为工厂名（``PF_ModeA()`` 得到的对象名也是
   ``PF_SignalAggregate``）：判断组合的模式请用 ``get_mode()``，同进程多组合需要可读名称时，
   可在返回对象上重新设置名称。

   .. list-table:: 三模式默认值对照
      :header-rows: 1

      * - 工厂（模式）
        - ``trade_on_close``
        - ``sell_at_not_selected``
      * - ``PF_SignalAggregate``（A 信号汇总）
        - 可配，默认 ``True``
        - 可配，默认 ``False``
      * - ``PF_Simple``（B 资金配置）
        - 可配，默认 ``True``
        - 可配，默认 ``True``（对齐旧 ``SimplePortfolio``）
      * - ``PF_WithoutAF``（C 共享账户兼容）
        - 可配，默认 ``True``
        - 可配，默认 ``False``（对齐旧引擎）

   注意 ``sell_at_not_selected`` 的默认值在三个模式间**不同**（只有模式 B 默认为 ``True``），
   换模式即换清仓行为，迁移时须显式确认。

   三个工厂对 **未设置 ``se``**（传入 ``None``）的约定一致：**视同全部子系统被选中**——模式 A 全部
   参与采样、模式 B 照常分配额度、模式 C 全部驱动。``se`` 存在但调仓日选中为空则是「全不选」：
   模式 A 中未选中子系统贡献零信号、其标的从目标中消失而被平仓，模式 B/C 由 ``sell_at_not_selected``
   决定是否清仓。详见 :doc:`../trade_sys/system` 的模式说明。

   另有执行端开关 ``auto_checkin``（默认 ``False``）：父账户现金不足以成交本批建议时，按“名义额 + 手续费”
   计算缺口并追加本金补足（只保证计划数量可成交，回测资金曲线会失真，目标逐日变化时可能逐日补资）。
   对本批建议的执行仅在模式 A/B 的父账户执行端生效：模式 C 由子系统直接在共享账户交易，设置后无效果；
   模式 B 的配额注入在本步之前已受父账户现金限制，该开关无法补救被截断的配额。父账户的平空指令（配额校准、
   零配额清算、退市回补）现金不足时同样按该开关补足；子账户（模式 B/C 下的子系统账户）的平空则由子系统
   资金管理策略自身的 ``auto_checkin`` 决定。融资/融券开关 ``support_borrow_cash`` /
   ``support_borrow_stock`` 可设在 ``MultiSystem`` 上，由 ``readyForRun`` 下发给父 TM，且只做放宽合并：
   直接设在父 TM 上的开关不会因 ``MultiSystem`` 同名参数为 ``False`` 而被关闭（模式 A 的负净目标据此按
   账户的融券能力开出空头，否则被钳制为 0）。多头买入的现金需求由账户记账决定、与融资开关无关：执行端
   **逐笔**按 ``isMarginAccounted`` 判断——保证金账本（父 TM 的 ``margin_accounting`` 开启）只计保证金与
   手续费，其余按全额名义额与手续费；同一批多笔按顺序分配，保证金账本靠后的指令可能被缩减。开关需在
   ``readyForRun`` 前设置，run 期间修改在下次准备运行时生效。

   父账户平空指令的现金处理：非保证金账本的回补按整笔全额现金支付，**不按可用现金做比例缩减**——现金不足
   时该笔由账户拒绝（缺口会告警一次），剩余空头留到下一个调仓收盘日重试；保证金账本的回补释放保证金并
   结算盈亏、允许透支，不受现金约束。同一批建议内先执行卖出指令（卖多、开空）再执行回补，回补之后才用剩余
   现金给多头买入按比例缩减。

   .. warning::

      ``PF_WithoutAF`` 的名字本义即"不经 AF 做整体资金分配"，对应**模式 C**（重构前 ``Portfolio``
      的行为）。重构初期曾短暂把它映射到模式 A，现已改回模式 C：存量策略**无需任何改动**即可复现
      重构前的回测结果。若在重构窗口内按"模式 A"语义使用过 ``PF_WithoutAF``，请改用
      ``PF_SignalAggregate``。

PF 部件说明:

.. raw:: html

    <table border="1">
        <thead>
            <tr>
                <th>部件命名规范</th>
                <th>部件说明</th>
                <th>部件用途</th>
            </tr>
        </thead>
        <tbody>
            <tr>
                <td>MF_Xxx</td>
                <td>多因子合成（时间截面评分板）</td>
                <td>多因子本质是在时间截面上对候选标的进行评分，所以实际需要配合 Selector (策略选择算法) 使用。</td>
            </tr>
            <tr>
                <td>SE_Xxx</td>
                <td>系统选择算法</td>
                <td>实现标的、系统策略的评估和选取算法。<br>注意：walk-forward 优化系统中的优化选择器也以 SE 前缀命名，但它属于另一类部件，不在此列。</td>
            </tr>
            <tr>
                <td>AF_Xxx</td>
                <td>资产分配算法</td>
                <td>用于对时间截面上选中的系统进行资产分配。<br>AF 为独立基类 :class:`AllocateFundsBase`，承载组合级 L1/L2/L3，见 :doc:`allocate_funds`。</td>
            </tr>
        </tbody>
    </table>
    <p></p>


内建投资组合
------------------

.. py:function:: PF_Simple([tm, se, af, adjust_cycle=1, adjust_mode="query", delay_to_trading_day=True, trade_on_close=True, sell_at_not_selected=True])

    创建一个多标的、单系统策略的投资组合（**返回 MultiSystem，运行于模式 B「资金配置」（Fund Allocation）**）。

    模式 B 语义（配额划拨，FOF/MOM 风格）：每个调仓日由 AF 先为选中的子系统分配 额度（L1）；
    选中的子系统在驱动**之前**被校准到其额度（零配额清算 → 未选中清算/配额现金回收 → 减持超配 → 注资低配），
    并以精确额度自主交易；父透传其真实指令（L2 透传），L3 组合风控跳过（尊重子管理人自主性）。
    ``PF_Simple`` 默认与旧 ``SimplePortfolio`` 对齐：``trade_on_close=True``、``sell_at_not_selected=True``，
    调仓日未选中者连同父账户持仓一并清仓；如需“未选中保持运行”，将其设为 ``False``
    （未选中者不再被校准额度，但仍持续运行）。子系统影子账户从 0 起步并跟随父账户成本函数。

    配额账户的现金是**虚拟预算**：``checkin/checkout`` 只记子账户账本，不会从父账户扣减或划回；父账户的真实现金只在镜像成交时变化。
    同一调仓日内的注资按“父剩余现金”累计封顶，因此镜像买入始终有资金支撑、两本账（持仓/成交）保持匹配；
    超额配置（如 ``fixed_amount`` 超过父可用现金）会在注资时截断并一次性告警，不会形成隐性杠杆。
    两本账的现金**不做守恒约束**（配额现金不与父现金对账）；若需要“每子硬预算 / 可审计承诺”，属于独立的“资金承诺台账”方案。

    执行与镜像口径：父层 ``sp`` 仅作用于父层强制指令（配额校准/减持/未选中清算等），**不叠加到镜像指令**，计算不依赖 ``setTO``，实盘策略入口默认清空。``trade_on_close=False`` 时成员开盘成交在同一开盘立即镜像、收盘成交排队至次开盘执行；``trade_on_close=True`` 时在收盘镜像。价格基准、正滑点欠配与两本账边界详见 :doc:`../trade_sys/system`。

    调仓模式 adjust_mode 说明：
    - "query" 模式，跟随输入参数 query 中的 ktype，此时 adjust_cycle 为以 query 中的 ktype 决定周期间隔；
    - "day" 模式，adjust_cycle 为调仓间隔天数；
    - "week" | "month" | "quarter" | "year" 模式时，adjust_cycle 为对应的每周第N日、每月第n日、每季度第n日、每年第n日，在 delay_to_trading_day 为 false 时如果当日不是交易日将会被跳过调仓；当 delay_to_trading_day 为 true 时，如果当日不是交易日将会顺延至当前周期内的第一个交易日，如指定每月第1日调仓，但当月1日不是交易日，则将顺延至当月的第一个交易日。

    adjust_cycle 校验：负值在设置阶段即抛异常；``0`` 在 ``readyForRun`` 时告警并按 ``1`` 处理（周期模式下即
    “周期内第 1 个日历日”）；周期模式下永远无法落在被驱动日的值（周 > 5 / 月 > 31 / 季 > 92 / 年 > 366）
    只告警、**不做钳制**，此时该模式不会触发调仓。

    :param TradeManager tm: 交易管理
    :param SelectorBase se: 交易对象选择算法
    :param AllocateFundsBase af: 资金分配算法（AF，承载 L1/L2/L3，见 :doc:`allocate_funds`）
    :param int adjust_cycle: 调仓周期（周期模式为周期内第 n 个日历日）；负值抛异常，``0`` 告警并按 1 处理，超出周期长度仅告警、不钳制
    :param str adjust_mode: 调仓模式 "query" | "day" | "week" | "month" | "quarter" | "year"
    :param bool delay_to_trading_day: 如果当日不是交易日将会被顺延至当前周期内的第一个交易日
    :param bool trade_on_close: 父层调仓是否在收盘阶段执行（模式 B 下同时决定镜像时序，见上）
    :param bool sell_at_not_selected: 调仓日未选中的标的是否强制卖出，默认 ``True`` 对齐旧 ``SimplePortfolio``
    :rtype: MultiSystem

.. py:function:: PF_WithoutAF([tm, se, adjust_cycle=1, adjust_mode="query", delay_to_trading_day=True, trade_on_close=True, sys_use_self_tm=False, sell_at_not_selected=False, keep_watch_force_sell=False])

    创建无资金分配算法的投资组合（**返回 MultiSystem，运行于模式 C「共享账户兼容」（Shared Account
    Compatibility）**），即重构前 ``WithoutAFPortfolio`` 的行为，用于复现重构**前**的回测结果。

    模式 C 语义（共享账户）：不建影子账户，子系统**直接在父真实账户上**交易（``shared_tm``），
    数量由其自身 MM 决定，因此多个子系统会挤占同一份现金（按入池次序竞争）；父只做 SE 准入与
    持续驱动，**不做 L2 换算、不重复下单**；模式由聚合系统自身持有，AF 在此仅提供 L1/L2/L3 空操作
    （L1 不分配额度、L2 无需换算、L3 默认关闭）。

    驱动集由 SE 语义决定（SE 可自由替换）：调仓日被选中者进入运行池；**未被选中即出池**（与是否
    持仓无关）。出池仍持仓者：``sell_at_not_selected=True`` 时出池日立即强平（当日未能成交者转入
    ``force_sell`` 池，此后每日开盘持续强扫直至清空）；为 ``False``（默认，对齐旧引擎）时只在出池日
    补驱动一次，其后转入 ``force_sell`` 池。

    .. warning::

       默认配置（``sell_at_not_selected=False`` 且 ``keep_watch_force_sell=False``）下，
       ``force_sell`` 池中的残余持仓**不再被盯盘**：止损、止盈与卖出信号全部失效，永不平仓（旧引擎
       既定行为）。需要继续管理该持仓时：设 ``keep_watch_force_sell=True``，恢复对池的每日驱动（仅
       盯盘、不强平，由持仓自身的卖出信号/止损/止盈平仓，归零后自动出池）；或设
       ``sell_at_not_selected=True`` 立即强平。

    调仓模式 adjust_mode 说明同上。

    :param TradeManager tm: 交易管理
    :param SelectorBase se: 交易对象选择算法
    :param int adjust_cycle: 调仓周期（周期模式为周期内第 n 个日历日）；负值抛异常，``0`` 告警并按 1 处理，超出周期长度仅告警、不钳制
    :param str adjust_mode: 调仓模式 "query" | "day" | "week" | "month" | "quarter" | "year"
    :param bool delay_to_trading_day: 如果当日不是交易日将会被顺延至当前周期内的第一个交易日
    :param bool trade_on_close: 交易是否在收盘时进行（同时下发为子系统的 buy_delay/sell_delay 映射）
    :param bool sys_use_self_tm: 仅为签名兼容保留（模式 C 一律共享父真实账户，**忽略并告警**）
    :param bool sell_at_not_selected: 调仓日未选中的标的是否强制卖出，默认 ``False`` 对齐旧引擎
    :param bool keep_watch_force_sell: 强制清仓关闭时是否继续驱动出池仍持仓者（仅盯盘、不强平，由其自身的卖出信号/止损/止盈平仓，归零后自动出池），默认 ``False``
    :rtype: MultiSystem

.. py:function:: PF_SignalAggregate([tm, se, af, adjust_cycle=1, adjust_mode="query", delay_to_trading_day=True, trade_on_close=True, sell_at_not_selected=False, sub_init_cash=100000.0])

    创建运行于**模式 A「信号汇总」（Signal Aggregation）**的投资组合（返回 MultiSystem）。

    模式 A 语义（信号汇总）：子系统在信号「影子账户」上作为纯信号源（信号资金**恒运行、不重置**）；
    父通过 AF L2 把建议换算为父账户目标持仓（目标市值 = 权重 × 净敞口比重 × 父净值，按标的聚合后
    对当前持仓取差额再平衡），并应用 L3 组合风控（如 ``max_single_position``）。
    采样端上报的是子账户**原始**净敞口比重（子账户融资/融券时该比重可超过 1），单通道上限由 AF 的
    ``max_signal_ratio`` 承担（默认 ``1.0``，``≤0`` 关闭；仅模式 A 的权重定价生效，见
    :doc:`allocate_funds`）：它属于「通道归一化」，与 ``max_total_position``/``max_single_position``
    的「组合风控」分工不同。
    未选中的子系统**不参与父目标采样，其标的从父目标中消失而被平仓**；``sell_at_not_selected`` 在模式 A 不参与该行为（父账户平的是自身持仓，不触碰影子账户）。

    父层目标指令执行口径：按执行时刻行情（``trade_on_close=False`` 为次一开盘，True 为调仓收盘）经父层 ``sp`` 定价，差额按标的 ``minTradeNumber`` 整数倍向下对齐（目标归零清仓按持仓全平，见 :doc:`allocate_funds`）；滑点成本上浮由执行端在可用现金内缩量吸收，欠配缺口不自动补单，等下一调仓日重采样。子系统影子账本成交仍用各自 ``sp``。

    这是重构初期由 ``PF_WithoutAF`` 承担的预置；``PF_WithoutAF`` 已改回模式 C，模式 A 预置另立此名。

    调仓模式 adjust_mode 说明同上。

    :param TradeManager tm: 交易管理
    :param SelectorBase se: 交易对象选择算法
    :param AllocateFundsBase af: 资金分配算法（AF，承载 L1/L2/L3，默认等权，见 :doc:`allocate_funds`）
    :param int adjust_cycle: 调仓周期（周期模式为周期内第 n 个日历日）；负值抛异常，``0`` 告警并按 1 处理，超出周期长度仅告警、不钳制
    :param str adjust_mode: 调仓模式 "query" | "day" | "week" | "month" | "quarter" | "year"
    :param bool delay_to_trading_day: 如果当日不是交易日将会被顺延至当前周期内的第一个交易日
    :param bool trade_on_close: 父层调仓是否在收盘执行（False 延后至次一开盘）
    :param bool sell_at_not_selected: 调仓日未选中的标的是否强制卖出（模式 A 中忽略该参数，见上）
    :param float sub_init_cash: 子系统影子账户的信号资金（恒运行、不重置）
    :rtype: MultiSystem
