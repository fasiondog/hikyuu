# release.md

# 版本发布说明

## 3.0.5 - 2026年12月28日

**🚀 新增特性**

* feat(report): 新增因子分析报告包 `hikyuu.draw.report`（`FactorICReport` / `LayerReturnReport` / `AttributionReport`）与一键式 `FactorAnalysisReport`：自动完成 IC/ICIR 诊断、因子分层组合回测与四档结论评分（`strong` / `effective` / `weak` / `neutral`）；重叠前瞻收益窗口的 IC t 统计量按 `sqrt(ic_n)` 收缩，支持真实空头账本分层与多空价差、按 `query.ktype` 推导年化周期数、`mf_recover_type` 分离评分与交易复权口径，并附中英文 Notebook 与文档
* feat(attribution): 新增事件驱动的归因体系与决策流水（decision ledger），记录侧与离线引擎由捐赠用户插件提供，需有效插件许可，通过 `decision_ledger_dir` 开启；核心库仅保留最小事件钩子，Python 入口 `hikyuu.analysis.attribution` 转发至插件绑定；归因报告新增部件视图（part view）
* feat(analysis): `analysisSystemList` 新增系统原型重载，Python 侧无需预克隆逐证券系统实例
* feat(pywrap): 新增 `parallel_run_sys_np` / `parallel_run_sys_df`，并行运行多个系统并以单个结构化 numpy 数组 / DataFrame 返回每日总资产曲线（长表与宽表可选），避免逐条构造 Python 对象
* feat(trade_sys): 新增 `SG_CycleShort` 调仓周期卖出信号，在 `MultiSystem` 注入的调仓日开立真实空头（需开启 `support_borrow_stock`），离开组合的成员由零配额清算自动回补，用于构建真实空头组合
* feat(indicator): 适配 TA-Lib 0.8.4，新增 26 个 TA 指标（`TA_AC` / `TA_ALLIGATOR` / `TA_ALMA` / `TA_AO` / `TA_BBW` / `TA_CE` / `TA_CKSP` / `TA_DOSC` / `TA_EMV` / `TA_GATOR` / `TA_ICHIMOKU` / `TA_KC` / `TA_KDJ` / `TA_KVO` / `TA_MACDV` / `TA_MAENV` / `TA_PERCENTB` / `TA_PERCENTILE` / `TA_PVO` / `TA_SMI` / `TA_STC` / `TA_SUPERTREND` / `TA_SWAK_BP` / `TA_TSI` / `TA_VIDYA` / `TA_WAVETREND`）
* feat(multifactor): 新增 `NORM_Mad` / `NORM_Quantile_Clip` / `NORM_RobustZscore` 三种稳健去极值与标准化算法
* feat(utilities): `initLogger` 新增 `multi_process` 选项与跨进程安全的轮转文件日志（通过 `<filename>.lock` 协调），多进程可共用同一日志文件

**⚡️ 优化改进**

* perf(trade_manage): 优化资金列表回放并共享持仓快照
* perf(factor): 优化因子管理，存储因子值（含特殊值存储）读取性能提升，MF使用已存值Factor时性能翻倍
* feat(HikyuuTdx): 优化HikyuuTdx数据下载，防止错误数据，下载更稳定

**🐞 缺陷修复**

* fix(sys): `System::run(KQuery)` 改为虚函数，`parallel_run_sys` 支持 `MultiSystem` 组合并行运行
* fix(indicator): `SPEARMAN` 零方差截面返回 Null 并刷新 discard
* fix(factor): `FactorSet` 绑定 `get_all_values` 的 `tovalue` 默认值改为 `False`
* fix(thread): fork 子进程丢弃继承的线程局部状态并按需重建全局线程池，同时防止非工作线程的嵌套并行无限递归
* fix(trade_sys): `MultiSystem` 父级订单按原始数据源计价并复用成员 K 线数据
* fix(agent): 行情连接失败按 5 秒间隔重试并每 5 秒打印一次告警


## 3.0.3 - 2026年12月8日

**🚀 新增特性**

* feat(multimarket): 新增多市场数据支持——沪深北以外市场接入，品种级证券参数表、按市场节假日日历（交易日检查）、市场信息时区字段与 `add_market` 时区参数、统一日内时钟（含夏令时/模糊小时窗口处理）；按市场与证券类型限定全量数据加载范围；SH/SZ/BJ 交易日历合并，多市场时间轴按成分股自身日历对齐；`MultiSystem` 成员可见性按市场数据延迟偏移
* feat(margin): 新增融资融券保证金体系——`MarginBase` 组件及三种内置模型，`TradeManager` 与各交易系统接入真实保证金记账；融资利息按日计费、质押率记账；保证金账簿每日结算，追保于次日开盘强平；`SYS_WalkForward` 候选系统的融资开关延续至真实账簿；期货合约乘数纳入绝对数量测试
* feat(trade_manage): 新增按市场路由的交易成本组件与港股交易成本模型 `TC_HK`；margin / trade cost 组件拆分为独立子目录
* feat(trade_manage): 外币市场记账支持 `currency_rates`，影子账户继承汇率口径
* feat(moneymanager): 新增 `t_plus_n` 参数，分钟级等子日线 K 线支持 T+1 当日买入锁定
* feat(allocatefunds): 支持市场环境 EV 与动态总仓位缩放（受 `max_total_position` 约束），系统 EV/CN 向下传递给 MM / AF；新增 `max_signal_ratio` 校验与文档
* feat(data): ClickHouse / HDF5 存储引擎支持非 A 股 f64 K 线表；新增美股/港股指数的 yfinance 数据导入器；pytdx 日线导入服务端请求失败时自动选择并动态适配 SetupCmd3 初始化包
* feat(plugin): 导入插件接口新增 `addStockWeight` / `addStockParam` 并经 pywrap 暴露
* feat(gui): HikyuuTDX 从 PySide6 迁移至 tkinter；预加载设置页可滚动且保存按钮固定，默认窗口尺寸加大
* feat(HikyuuTdx): 优化 pytdx 协议变更导致的部分服务器失效

**⚡️ 优化改进**

* perf(log): 日志器热路径改为无锁、无引用计数
* refactor: ktype 周期查找改用秒数；`Stock` 市场信息改为引用返回并新增 `isValid`；`TradeManagerBase` 内联实现移至 cpp；`add_trade_record` 不再触发结算/计息重建；清理 trade_manage、Stock、StockManager 冗余注释与文档

**🐞 缺陷修复**

* fix(trade): `TC_FixedA` 默认佣金调整为现行万 3 费率（行为变更：直接使用 `TC_FixedA` 默认值的回测交易成本随之变化）
* fix(data): 市场时区配置校验；ClickHouse 数据导入去除机器时区依赖；ClickHouse K 线导入日期类型与价/量/额缩放；akshare 指数/债券接口改名适配；基金列表来源修正并补全 ETF 前缀
* fix(market): `EU` 市场夏令时模糊小时窗口与实时调度时钟转换
* fix(multimarket): 期货 Session 时间与港股费用修正；`Stock` 未设置交易时段统一处理，`isTransactionTime` 锚定输入日期；`setKRecordList` 不再混入注册有效期范围
* fix(factor): 缺少交易日历的市场回退使用标的自身 K 线日期
* fix(part): 部件参数键与 `setParam` / Python 关键字对齐
* fix(indicator): FINANCE 请求字段缺失时跳过该条记录而非整体失败；ISLIMITUP / ISLIMITDOWN 改按除权参考价判涨跌停
* fix(system): `MomentResult` 上报全部延迟成交；`MultiSystem` 现金记账与分支保证金账簿对齐并增加 AF 渠道上限
* fix(pywrap): 恢复 `TradeManager` 属性绑定

## 3.0.2 - 2026年11月6日

**🐞 缺陷修复**

* fix(data): 增强历史财务数据导入时非法日期过滤
* fix(indicator): INSUM 空输入守卫限制为仅排名模式触发，修复非排名模式下空输入被误拦截
* fix(indicator): 修复带值保存因子层次过多时导致溢出（反序列化过程中节点提前释放）
* fix(ipc): 共享内存模式下导致的K线增强缓存失效

## 3.0.1 - 2026年11月4日

**🚀 新增特性**

* feat(part): 新增统一部件注册表体系，由 C++ 导出全部内置部件并支持 Python 端自定义部件：`PartRegistry` 集中注册全部内置工厂（204 个：138 指标 + 66 组件）并携带 `PartMeta` 元信息自省；配套的内置只读 `"core"` hub 从该注册表提供内置部件，`get_part("core.ind.ma", ...)` 直接从内存创建、不再访问数据库；可经 `register_python_part` 注册 Python 自定义部件；`PF_ModeA` / `PF_ModeB` / `PF_ModeC` 亦作为内置部件导出（`core.pf.modea` / `core.pf.modeb` / `core.pf.modec`）
* feat(indicator): 新增 `TS_IC` 时序信息系数指标，在时间维度上于长度为 n 的滚动窗口内将因子序列与该标的自身的 ic_n 日收益序列做相关（默认 RankIC，收益由 K 线内部按 `ROCP(CLOSE, ic_n)` 计算，只需喂入因子）
* feat(indicator): 新增 `np_apply` / `Indicator.apply`，将 numpy / pandas / ctypes 自定义函数包装为整段运行一次的指标节点，可像普通节点一样参与指标运算、信号生成与批量计算（支持 raw numba 模式，输入为单个或最多 6 个指标）

**⚡️ 优化改进**

* perf(data): 整段批量财报加载覆盖全表后跳过逐标的的历史财报加载循环（批量结果为空即表示无任何财报数据）

**🐞 缺陷修复**

* fix(i18n): 修正 zh_CN draw 翻译中占位符格式不匹配，导致 matplot 绘制系统绩效失败

## 3.0.0 - 2026年10月28日

**🚀 新增特性**

* feat(portfolio): 新增 `MultiSystem` 组合引擎（模式 A 信号聚合 / B 资金配置 / C 共享账户）、`PF_SignalAggregate` 工厂与 `PF_ModeA` / `PF_ModeB` / `PF_ModeC` 别名
* feat(allocatefunds): `AllocateFundsBase` 扩展为 L1/L2/L3 三层可替换算法，新增 `AF_FixedAmount` / `AF_MultiFactor` 工厂
* feat(allocatefunds): AF 风控参数 `max_single_position` / `max_total_position`（默认 1.0，`<=0` 取消；超出时权重按比例缩减、固定额度按整数个额度截断）、`fixed_amount`（绝对金额，优先于权重定价）与 `adjust_running_sys`；执行端另有 `auto_checkin`（缺口注资）与融资购买力 `support_borrow_cash`
* feat(MultiSystem): 新增 `axis_mode` / `adjust_cycle` / `adjust_mode` / `delay_to_trading_day` / `trade_on_close` / `sell_at_not_selected` 参数（`readyForRun` 时快照生效），支持任意层级嵌套聚合（父子模式矩阵见 `trade_sys/system`）；运行期状态可序列化、聚合对象支持 pickle，新增 `run(query)` 重载与 `MomentResult.pendingOnNextOpen`
* feat(MultiSystem): 模式 C 出池持仓盯盘开关 `keep_watch_force_sell`（默认 `False`）：开启后出池仍持仓的子系统继续被驱动（仅盯盘、不强平，由其自身止损/止盈/卖出信号平仓，归零后自动出池）；强制清仓仍只由 `sell_at_not_selected` 控制。`PF_WithoutAF` / `PF_ModeC` 末尾追加该形参，默认值不变
* feat(strategy): 新增 `crt_multi_sys_strategy`，可将 `MultiSystem` 直接挂到策略运行时；`Strategy` 支持空头：`support_short` 开启后 `order` 卖出超出多头持仓的部分自动“先平后开”融券开空，另提供 `buy_short` / `sell_short` 直接下单
* feat(trade_manage): 融资融券记账完善：保证金不足时拒绝下单并只借入缺口（不再静默注资污染收益基数），新增借券/归还成本钩子 `get_borrow_cash_cost` / `get_return_cash_cost` / `get_borrow_stock_cost` / `get_return_stock_cost`，空头与借券持仓随送股/缩股调整并补偿出借人现金红利（新增 `BORROW_ADJUST` / `SHORT_ADJUST` / `DIVIDEND_COMPENSATION` 记录类型）
* feat(trade_manage): `Performance` 支持 pickle
* feat(slippage): 四个随机移滑价差（`SP_Uniform` / `SP_Normal` / `SP_LogNormal` / `SP_TruncNormal`）新增 `adverse_only` 参数（默认 `true` 保持单向不利成本；`false` 直接使用带符号采样值，实现零均值执行噪声）
* feat(slippage): 支持多空不对称滑点：`SlippageBase` 新增平空/开空侧钩子（默认委托多头侧，旧实现行为不变），`SP_FixedPercent` / `SP_FixedValue` 新增 `short_p` / `short_value`，四个随机模型新增 `short_mean` / `short_stddev` / `short_min_value` / `short_max_value`（`None` 时取多头侧值）；`crtSP` 同步新增可选参数（旧档案不含 `short_*` 键，需显式补设）
* feat(moneymanager): `MM_Nothing` 支持开空，开空数量按账户净权益计算（净权益 / (价格 × 单位)），与 `MM_FixedCapital` / `MM_FixedCapitalFunds` / `MM_FixedPercent` 等以净权益为空头基数的策略一致，借券货款不再膨胀开空额度；新增 `if_have_short_will_not_sell_short` 参数（默认 `False`）控制已有空头时是否禁止再次开空（此前基类默认禁止开空，行为变更为静默允许）
* feat(signal): 新增 `SG_Manual` 手工信号；`SG_Cycle` 与自定义周期信号可经 `set_cycle_dates` / `get_cycle_dates` 读取注入的调仓日（模式 A/B 运行前注入整段调仓日，模式 C 在入选日声明）；新增 `get_value` / `get_buy_value` / `get_sell_value` 读取信号数值
* feat(environment): 新增 `EV_Manual` 市场环境并绑定 `get_value` / `get_values`，`_add_valid` 支持累加值，`ConditionBase` 同步
* feat(multifactor): 新增 `get_scores_np` / `iter_scores` 大截面 numpy 接口（整个截面只构建一个结构化数组，避免每条记录一个 Python 对象），`get_scores` 可直接接受 `ScoresFilterBase`，`MultiFactorBase` 绑定 `reset` / `_reset` 钩子
* feat(indicator): `VAR` / `VARP` / `COV` / `CORR` / `BETA` / `SKEW` / `KURT` / `SPEARMAN` 等窗口统计支持 `n=0` 扩展窗口；`ROUND` / `ROUNDUP` / `ROUNDDOWN` 支持负 `ndigits`；`DATE` / `TIME` / `YEAR` / `MONTH` / `WEEK` / `DAY` / `HOUR` / `MINUTE` 支持作为非叶子使用输入指标的日期轴；`WEAVE` 结果集超上限时告警
* feat(KData): `operator==` / Python `==` 在 stock、query、size 相同的前提下追加比较末根记录，右开区间查询下实时尾部修订或新增可触发下游缓存重算（仍非全量逐元素比较）
* feat(utilities): `initLogger` 暴露至 Python，日志器状态改为线程安全

**⚡️ 优化改进**

* perf(pywrap): 大面积释放 GIL —— K 线/日历整段磁盘加载、多因子纯 C++ 计算、指标批量计算、账户查询、因子读写、分析与批量辅助接口；指标 numpy 转换改连续缓冲批量拷贝，Python 序列转 vector 增加 numpy 快速路径
* perf(indicator): `EXIST` / `EVERY` / `BARSLASTS` 的重复重扫改递推，`IC` 截面与 `SPEARMAN` 复用临时缓冲，`SAFTYLOSS` 全量并行，滚动幂和改环形缓冲，`SMA` 增量从框架起点开始，`TIME` 去掉重复日期列表拷贝，`BLOCKSETNUM` 二分定位
* perf(trade_manage): `updateWithWeight` 按标的检查前沿短路
* perf(selector): `SE_Signal` 索引去掉逐信号权重，运算符选择器单趟交集并复用克隆原型，`clone` 不再克隆运行时系统列表，多因子截面先过滤后拷贝
* perf(signal): 值运算合并遍历、逻辑运算归并连接，`SG_Bool` 仅在长度不一致时对齐，周期日注入跳过未变化
* perf(factor): `FactorSet` 慢路径改为按标的单层并行
* perf(global): spot 记录跨处理任务共享、`getSpotMarketCode` 改字符串拼接
* refactor(utilities): 引入异步 DB 连接基类与更丰富的条件构造器
* refactor(trade_sys): `MultiSystem.adjust_cycle` 非法值设置时抛异常或告警，模式 B 无 SE 时与 A/C 一致（全部子系统视同选中）；`AF_FixedWeightList` 空/全零/非有限权重改为抛异常；`SE_Signal` / 乘法 / 运算选择器的默认名称拼写修正（仅影响 `name()` / `str()` 显示，归档不受影响）
* refactor(trade_sys): PG / 滑点 / 止损止盈的子类钩子统一为 `_xxx` 风格（`_getGoal` / `_getRealBuyPrice` / `_getPrice`，Python 对应 `_get_goal` / `_get_real_buy_price` / `_get_price`），内置组件行为不变，自定义子类需同步改名；滑点改为子类只算原始价，由 System 统一校验、取整并钳制到当日区间；`is_valid` 统一为可重载钩子 `_is_valid`（EV / CN 同步，默认“有限且 > 0”）
* refactor(trade_sys): 参数键统一为小写下划线（`auto_checkin` / `max_stock` / `out_extreme`），旧连字符键在 `set_param` 时抛异常；旧归档中的旧键不会迁移，反序列化后取默认值，需显式 `set_param` 补齐

**🐞 缺陷修复**

* fix(KData): 复权修复为固定基准口径：前复权锚定数据最后一日、后复权锚定数据起点，复权结果与查询区间无关，`Stock::getKData` 与 `kdata.getKData` 结果一致；修复后复权 KData 子查询二次复权、扩区拼接尾部偏移、周线及以上聚合首日量额双计、相位同日创新高时最高价漏更新、日线缺口越界读、扩展周期误用日线复权公式、分钟线窗口首根漏调整等问题；复权调整为只对价格复权，成交量与成交额保持原始值（对齐 Wind / 聚宽等主流数据源口径，详见 Query 复权口径说明）
* fix(indicator): ADJ_FACTOR 系列复权因子指标改为固定基准计算，与 RECOVER_EQUAL_BACKWARD 同区间逐值一致；ADJ_VOL 口径调整为 VOL / ADJ_FACTOR（配合复权只调价，保持成交额不变）
* fix(stock/kdata): 小写 K 线类型经预载缓冲取 K 线崩溃、`getMarketValue` 对早于首根 K 线的查询回退最新价（未来数据泄漏，改为返回 0）、K 线缓冲释放与查询并发竞态（改以 shared_ptr 持有保持视图有效）、私有缓冲的证券位置只计算一次、`blockDriver` 未判空、reload 并发竞争、空或越界访问返回 Null 记录、`KRecord` 对大成交额/数量使用缩放容差、共享内存视图移除可写 `data()`、`StockManager` 预加载异常捕获与加载事件回调按锁内快照派发
* fix(block): 修复 Null Block 调 getStockList 空指针解引用崩溃；add 改为幂等语义（重复添加已存在的证券返回 true，仅 Null Stock 或无效代码返回 false），列表版 add 返回值改为 all-of（任一失败即为 false 且不短路）
* fix(strategy): 修复 StrategyContext 股票代码与 K 线类型去重逻辑写反导致去重完全失效的问题；股票代码归一化为大写后去重并存储，stock_list 读回值为大写归一化值（混合大小写重复也能去除，并与默认必载代码正确合流）
* fix(trade_manage): 账户重建改为回放全部交易记录类型（含出入券、借入/归还、缩股与除权调整）；交易入口拒绝非正/非有限的数量与非法价格；`get_profit_cum_change_curve` 本金基准为 0 时返回 Null，未平仓 `total_profit` 返回 NaN
* fix(trade_manage): `BrokerTradeManager` 市价单按最新收盘计价、checkin/checkout 校验现金、资产读取失败时保留上次状态，快照持仓按查询日重估
* fix(trade_sys): PG_FixedPercent 止盈目标价改用 buyMoney / totalNumber 计算平均成本（修复部分减仓后目标价被按比例抬高、止盈永不触发），按标的价格精度取整并补充空头目标；PG_FixedHoldDays 持有天数改按交易对象自身交易日统计、`setTO` 预建日期表（整轮 O(n²)、带锁与 IO 的查询降为两次二分）；ProfitGoalBase::clone 不再传播交易对象，克隆体经 `setTO` 重算
* fix(trade_sys): 止损/止盈：`ST_Indicator` 克隆只复制配置、结果由 `setTO` 重建，空或长度不符的指标给出守卫；`ST_Saftyloss` 拒绝非正/非有限 `p`
* fix(trade_sys): System 各交易路径的委托数量改按实际成交价（滑点后）计算，卖单先按 `maxTradeNumber` 截断、买单再按可用现金钳制，非有限的 `maxTradeNumber` 直接拒绝
* fix(trade_sys): 信号：`SG_Single` 卖出侧噪声阈值与买入对称（修复下跌 bar 每日触发卖出）、`Cross` / `CrossGold` / `Band` / `SG_Single` 在长度不符时按日期对齐 K 线、组合信号在 `setTO` 时重算子信号以清理陈旧信号、值运算克隆保留操作数方向
* fix(trade_sys): 选择器：运算符选择器序列化可往返且重建原型不再翻倍权重、`SE_Signal` 原型绑定与 clone 映射、多因子查找与零除权重、多因子选择器校验复权类型范围
* fix(trade_sys): 环境/条件组合运算：`|`（Or）结果归一化为 0/1、两侧均无效时乘除保持无效、非有限值按无效处理、`EV_TwoLine` 先在 K 线上对齐再判断长度
* fix(trade_sys): 资金管理：MM 的 `auto_checkin` 改为实际成交时一次性注资（数量查询不再改变账户）、数量查询改用查询时刻的现金而非回放权重副作用，并补齐参数与非有限值守卫
* fix(indicator): 非有限值统一视为缺失：`BARSLASTCOUNT`、条件族有效性、滚动和与统计量、`IIR` 滤波、零方差族、`INSUM` 跨股聚合不再被 NaN/Inf 永久污染；零除与零方差返回 Null，`ZSCORE` 常数序列返回 NaN，`WINNER` / `TS_RANK` / `MRR` / `ROC` 族无效输入返回 Null
* fix(indicator): 增量计算在上下文变化时拒绝续算并重算，补齐 `HHV` / `LLV` / `STDP` / `SLOPE` / `CVAL` / `ISLASTBAR` / `SUMBARS` 等 discard 声明与空、越界守卫；`HHVBARS` / `LLVBARS` 并列取最近一根、`INTPART` 向零截断、`ATR` 首有效索引对齐 `MA(TR)`、`SLOPE` 改相对坐标、`AMA` 修正预热 `ER` 下界与滚动窗口、`DEVSQ` 窗口含缺失值时传播
* fix(indicator): 结果缓冲区改按位模式序列化（旧文本档案仍可读），删除指标实现的拷贝构造避免缓冲重复释放、无实现时访问器返回 Null、克隆子树父指针留在克隆内、结果集序号越界守卫；`HSL` / `COST` 按周期归一股数单位、`ZONGGUBEN` 首部空值对齐、`ISLIMITUP` / `ISLIMITDOWN` 改用后复权收盘跨除权日判定、周期参数上限防 int 溢出、`FINANCE` 字段名错误给出上下文
* fix(multifactor): IC/ICIR 权重和为 0 时输出 NaN、退化截面与归一化配置的传播、`GroupSCFilter` 改用分位边界、`getICIR` 的 `ic_n` 解析与 `ir_n` 校验、`save_all_factors` 关闭时 `get_all_factors` 与 `get_factor` 行为一致
* fix(strategy): 订单数量超出 int64 手数转换范围时拒绝、无当日 bar 时 `order_value` 告警；卖出非最小交易单位整数倍的委托仅在持仓本身含零股且委托覆盖全部持仓时升级为清仓，否则按整数倍截断、截断为 0 时忽略并告警；事件循环 `stop()` 可停止且重启不重复注册定时器与心跳、支持单时段市场、`KeyboardInterrupt` 优雅退出
* fix(analysis): 组合名称去重、`sort_key` 校验避免静默空结果、越界记录跳过、每个组合使用独立账户、`analysis.py` 的参数校验与 `Performance.exist` 用法
* fix(utilities): 修复线程池任务等待自身嵌套任务导致栈溢出、`ResourcePool` 定时器超时与协程恢复竞态、`PluginLoader` `dlclose` 后句柄未置空、HTTP 连接复用/IPv6 主机/响应上限、MySQL 数据截断与列长校验、`Datetime` 与 SQL 整数处理、`roundEx` 大数与负位数
* fix(global): spot agent 启停串行化与初始化标志原子化、逐处理器异常隔离、JSON 与 FlatBuffers 缺字段防御、`readUUID` 未初始化内存、nng socket 选项失败关闭、版本反馈解析加固
* fix(factor): `Factor` 结构字段改为不可变、`FactorSet` 支持负索引并校验越界、删除因子保持插入顺序、因子名在保存/查询/删除入口校验
* fix(pywrap): 回调与转换安全：Python 部分判定、`boost::any` 转换不再使用 `py::eval`、`python_list_to_vector` / 数据驱动持有者 / numpy 转换的异常与生命周期、pickle 拒绝 str state、inspect 缓存与回调参数个数按位置校验
* fix(pywrap): `get_position_ext_info` 恢复按单一标的返回 `PositionExtInfo`，原返回整个持仓字典的重载更名为 `get_position_ext_info_dict`
* fix(draw): 现金流按日期归一、未定义指标显示 `N/A`、先计算绩效再渲染报告文本、夏普比率与收益曲线对齐绩效口径
* fix(i18n): CSV 表头键可翻译且核心目录优先，刷新 gettext 目录并修正文案
* fix(gui): 保存配置时保留手工调整的 `hikyuu.ini` 项

**⚠️ 破坏性变更**

**MM / AF 体系重构（`Portfolio` → `MultiSystem`）**

原组合引擎 `Portfolio`（`SimplePortfolio` / `WithoutAFPortfolio`）由 `MultiSystem` 承接。`PF_Simple` /
`PF_WithoutAF` 工厂保留（函数名、形参顺序与默认值不变），但**返回 `MultiSystemPtr`**：

* `Portfolio` 类及其方法不再提供（Python 仅保留导入兼容别名 `Portfolio = MultiSystem`）：驱动时间轴改用
  `set_axis_mode("calendar")` + `set_date_axis(...)`，`lastSuggestion()` → `last_suggestion`，
  `getAdjustDates` / `getCycleEndDates` / `getRunningDates` / `getRealSystemList` 等查询接口不再提供；
* `AllocateFundsBase` 子类钩子由 `_allocateWeight(date, se_list)` 改为 `_allocate(date, tm, contexts, query, mode)`
  （L1），可选实现 L2 `_to_targets` / L3 `_check_risk`；Python `crtAF` 的首个回调相应变为
  `allocate_func(self, date, tm, contexts, query, mode)`，并新增可选的 `to_targets_func` / `check_risk_func`；
* 分配模式（A/B/C）由 `MultiSystem` 持有（`set_mode` / 只读 `mode`），作为末尾 `mode` 形参传入 AF 各钩子；
  `sys_use_self_tm` 等在新体系无对应语义的参数被忽略并告警。

详见文档：`trade_portfolio/portfolio`、`trade_portfolio/allocate_funds`。

**信号同日合并与单方向语义**

`SignalBase` 同一日期的多次写入按数值合并为净额：净额为正只保留买入、为负只保留卖出，约为 0 则不保留；
`alternate=true` 下同日同向写入只刷新数值；加减乘除保留数值、与/或只保留方向。`cycle` 参数改为标记
“依赖 MultiSystem 注入的调仓日”，不再改变计算范围，且与 `alternate=true` 互斥（强制 `alternate=false` 并告警）。
归档新增周期起止与周期日字段，旧 `SG_*`（含内嵌 `m_sg` 的系统）归档需重新保存。

**行为变更：`TC_FixedA` 重定义为滚动默认成本模型**

`TC_FixedA` 现始终对应当前 A 股费率：过户费按成交金额万 0.1 全市场双向收取、卖出印花税万 5。原先按成交数量收取过户费的模型更名为 `TC_FixedAPre2015`，`TC_FixedA2015` / `TC_FixedA2017` 冻结为历史口径（其中 2017 模型补收深市卖出过户费，与买入侧一致）。直接使用 `TC_FixedA` 的回测交易成本会随之变化，历史回测请显式选用对应年份的模型；旧归档中的 `TC_FixedA` 会把按股数的过户费参数解释为费率，需改用 `TC_FixedAPre2015` 并重新保存。详见 `trade_manage/trade_cost`。

**行为变更：绩效统计口径统一**

`Performance` 的收益项改为以净资产（现金 + 多头市值 − 空头市值 − 借入现金）为分子、累计净投入（入金 − 出金 + 入券 − 出券）为分母；时间相关统计统一采用自然日、年化因子 365；统计区间不足 2 天、无投入本金或净资产非正时，年化项按定义返回空值（`Account Avg Annual Return` 记 0）；未定义项统一为 NaN（`report()` 显示 `N/A`），`reset()` 清空全部统计槽位。详见 `trade_manage/performance_indicator`。

**WalkForward 窗口驱动重构**

`SYS_WalkForward` 改为按时间定位覆盖窗口的单一驱动入口：窗口数据按需构建，仅在切换窗口时重锚候选系统，首个窗口不再被跳过（既有回测结果会变化），未经计算直接按 moment 驱动将显式报错；新增盘中 `runMomentOnOpen` / `runMomentOnClose` 驱动，窗口切换遵循 `clean_hold_when_select_changed`。`WalkForwardTradeManager` 改为纯运行期视图、不再序列化，**旧版 `SYS_WalkForward` 归档无法加载，需重新生成**。详见 `trade_sys/walkforward`。

## 2.8.3 - 2026年10月1日

**🚀 新增特性**

* feat(shm): 新增插件化共享内存数据服务，新增客户端/单机共享内存零拷贝K线视图、K线共享内存缓存、IPC客户端模式实时更新转发与基础信息共享内存快照；客户端模式权息与历史财务改为懒加载并本地缓存，主进程可直接从行情缓存服务拉取K线
* feat(gui): 新增界面语言选择与动态切换，完成英文翻译
* feat(i18n): 核心C++/Python注释、docstrings及文档英文化，新增英文README、快速开始指南、AI开发指南(AGENTS.md)与中英量化学术语表
* feat(slippage): 新增seed参数支持可复现回测，截断正态拒绝采样边界化，NormalSlippage均值做nan校验
* feat(plugin): ClickHouse/MySQL/HDF5导入器支持市场与证券类型注册，移除市场注册起始日期参数
* feat(data): 新增单机自动协商KData数据服务；db_connect新增sqlStringLiteral安全SQL转义；hkuextra客户端模式新增clearKDataCache接口
* feat(hub): 非中文环境默认从GitHub克隆默认hub
* refactor: boost依赖要求提升至1.92.0


**⚡️ 优化改进**

* perf(trade_manage): getFundsList改为一次性回放交易列表，新增getRefTradeList避免只读访问时拷贝整表；修正保证金/借入/资产口径与分红重复计入(#511)
* perf(trade_sys): 可买数量改用二分查找替代逐手递减
* fix(trade_sys): 修正止盈价格映射至不复权坐标、空头止损方向与退出检查、止损/止盈缓存重置
* perf(indicator): 动态参数路径用标量递归替代SLICE+rebuild
* fix(indicator): 统一修复增量计算边界与越界读取(ADJ_FACTOR/BACKSET/BARSSINCEN/ALIGN/SAFTYLOSS/ISLIMIT/QUANTILE_TRUNC/ATR/DIFF/REF/WMA/MACD/DMA/EXIST等)
* fix(strategy): 修正订单参考价理、totalRisk符号与单位、连续交易计数仅多头、can_allocate_cash统一扣减预留资金、WalkForward各训练区间隔离EV等
* fix(utilities): GlobalStealThreadPool改线程局部存储，修正MQStealQueue/ResourcePool/DllLoader/PluginLoader移动语义与加载守卫

**🐞 缺陷修复**

* fix(data_driver): 修复SQL后端派生周期K线跨界聚合、Python自定义KDataDriver的getIndexRangeByDate返回end被错误替换为start、HDF5日期索引回退逻辑；移除冗余TMPCSV临时机制
* fix(stock): 修复实时更新拒绝无效K线记录、客户端模式缓冲门控；shm客户端每日自动重载延迟5分钟执行
* fix(global): 修复FlatBuffers校验范围、parseFlatSpot/StockManager初始化异常安全
* fix(analysis): 修复组合分析入口对null tm/sys的空指针解引用、日期范围与结束于查询最后交易日；修正Portfolio延迟卖单移除条件、self-tm系统保留在WithoutAF选择器池
* refactor(clone): 简化clone实现并增强子类异常处理，System/Portfolio/WalkForward改为异常安全
* fix(trade): 空头Broker订单使用实际执行数量同步
* fix(draw): payoff面板Avg Win/Avg Loss key
* fix(stock): 增强参数验证日志可读性

## 2.8.2 - 2026年8月20日

**🚀 新增特性**

* 新增指标：RSRS_BETA、RSRS_BULL、ADX、ADX2
* feat(indicator): 添加origin-id用于缓存身份标识，提升指标计算缓存准确性
* feat(draw): 更新热力图和柱状图标题以包含交易对象名称

**⚡️ 优化改进**

* perf(factor): MF因子复用以进一步提升多因子系统计算性能

**🐞 缺陷修复**

* fix(signal): 修复SignalBase::clone错误复制m_cycle_end导致周期边界损坏
* fix(allocatefunds): 修复adjust_running_sys=false时running占用权重误用总账户资产
* fix(indicator): 修复SPEARMAN(n=0)默认参数不产出有效结果
* fix(multifactor): 使分数排序确定性，避免结果不一致
* fix(multifactor): 导出calculate_style_residuals符号，修复链接问题
* fix(multifactor): 使延迟计算线程安全，支持并发场景
* fix(indicator): 在FACTOR身份标识中包含ktype，确保缓存准确性

## 2.8.1 - 2026年7月10日

**🚀 新增特性**

* feat(strategy): 添加获取当日指定时间点价格的功能及其Python绑定
* feat(extind): 添加时间采样聚合指标 AGG_SAMPLE、AGG_SAMPLE_MAX、AGG_SAMPLE_MIN、AGG_SAMPLE_MEAN 及其文档和测试
* feat(tm_performance): 添加当前距历史最高点回撤百分比计算
* feat(indicator): 添加 MDD_CURRENT 指标及其文档和测试
* feat(indicator): 更新SLOPE指标以计算斜率、拟合优度R²和相对最大残差
* feat(indicator): 添加FITR2指标以计算线性回归拟合优度R²
* feat(matplotlib_draw): 添加对数坐标选项到系统绩效绘图函数, 年度收益率柱状图绘制功能及年月收益热力图添加年收益显示,增加热力图函数参数以显示月度最高和最低收益
* feat(FACTOR): 添加因子名称参数支持，提供便捷版本的因子指标转换
* feat(FactorSet): 更新构造函数以支持更多参数，添加使用因子列表创建因子集合的构造函数
* feat(Factor): 添加has_factor函数和is_null方法以检查因子是否存在或为空
* feat(WildcardMatch): 重构通配符匹配函数，支持UTF-8编码并优化匹配逻辑
* feat(ITsRank): 添加增量计算支持及相关测试用例
* feat(gui): 根据平台调整默认字体大小以改善用户体验
* feat(ETF交易成本): 添加ETF交易成本算法及相关接口
* feat(BaseInfoDriver): 补充Python绑定缺失的 `DataDriverFactory.regKDataDriver` 方法

**⚡️ 优化改进**

* refactor(IMdd/IMrr): 将方案4(O(N*n)暴力)替换为SWAG(O(N)双栈摊还)算法
* refactor(ALIGN): 修正函数声明格式，移除多余括号
* refactor(TS_RANK): 简化函数声明，移除不必要的增量计算支持测试
* refactor: 移除FIXED_START_INDEX和FIXED_START_DATE函数中的factor_name参数以简化接口
* Factor内部存储管理与计算优化

**🐞 缺陷修复**

* fix(trade): 导出TradeManager中 getParam 方法改名为 get_param，和文档保持一致
* fix(parameter): 添加int64_t类型的get方法以支持64位整数的获取（之前会导致dataserver异常）
* fix(draw): 修复 tm_heatmap 和 tm_year_profit 函数的结束日期逻辑
* fix(strategy): 修复获取指定时间点价格时的时间限制逻辑
* fix(extind): 调整 AGG_SAMPLE 系列函数参数顺序以保持一致性
* fix(ISumBars): 修复 _dyn_calculate 返回值符号与静态版相反
* fix(Indicator): 修复 operator() alike 短路返回未计算空壳导致 size=0
* fix(IMa): n<=0 分支分母用 valid_count 而非物理跨度
* fix(IStdev): _dyn 加窗口未满 guard，消除与静态 discard 不一致
* fix(indicator): MA/STDEV NaN 语义统一为 Welford valid mean/std
* fix(indicator): 在 clone 方法中添加 m_old_context 成员的复制
* fix(indicator): ISpearman tie-handling 用 Pearson-on-ranks 替换简化公式
* fix(multifactor): 行业中性化用组内去均值替代整数编码单变量回归，修复 ALIGN 改名导致路由静默失效
* fix(multifactor): 修复风格因子中性化的数据竞争与数学错误
* fix(multifactor): 恢复 Eigen 线程数以优化性能
* fix(IMdd/IMrr): 修复增量计算 look-ahead bias (未来数据污染)
* fix(ADVANCE/DECLINE): 修复 NaN truthy + 增量脏读双累加
* fix(IDecline): 修复增量计算运算符反向，对齐 ADVANCE 防护
* fix(Block): 优化相等比较逻辑，通过排序比较股票市场代码
* fix(StockManager): 更新数据加载提示信息，明确为预加载数据
* fix(Strategy): 添加对特殊卖出条件的处理，确保在num为-MAX_DOUBLE时执行卖出操作
* fix(backtest): 优化回测模式 0 下的结束日期处理, mode 0 时最后一天的买入卖出处理优化
* 修正 getBlockListByIndexStock 函数中的条件判断逻辑
* 修正 get_belong_to_block_list 得不到板块的问题

## 2.8.0 - 2026年6月10日

**🚀 新增特性**

* feat(HikyuuTdx): 补充 689 科创板号段
* feat(indicator): 新增指标 BETA、KURT(超额峰度)、SKEW(总体偏度)、COV(样本协方差)
* feat(indicator): 新增指标 TS_RANK(计算时间序列排名比例)、SIGNED_POWER(带符号乘幂运算)
* feat(indicator): 更新 DIFF 函数以支持自定义差分周期n
* feat(indicator): 新增固定起始日期指标 FIXED_START_DATE、固定起始索引指标 FIXED_START_INDEX
* feat(regression): 添加多元线性回归及其完整版本的实现
* feat(Factor): 添加保存因子时的更新选项，允许在保存前检查并更新已有因子
* feat(Block): 添加从证券列表和证券代码列表创建临时板块的构造函数
* feat(block): 增加内置 ETF 板块 blocketf Block("ETF", "ALL")
* feat(stock_manager): 添加wait_data_ready方法，等待预加载数据完成

**⚡️ 优化改进**

* performance: windows 下切换至 clang-cl 编译，windows下综合性能提升10%~20%
* feat(Indicator): RANK增加模式4,5(直接返回0~1表示百分位比)
* feat(parameter): Parameter添加对 Datetime 类型的支持，int内部使用int64_t统一保存
* feat(stock): python中预定义的内部板块移至C++内部，以便C++中亦可直接获取
* feat(factor)优化: 因子值加载和保存时，自动尝试绑定的板块信息
* feat(factor): 增强因子名称验证，确保因子名称符合规范并支持 UTF-8 处理
* feat(multifactor): 改进 MF 获取因子 IC 警告信息提示
* feat(build): 添加编译选项本地最大向量化支持

**🐞 缺陷修复**

* fix(IBarsLasts): 优化参数验证逻辑，确保 n <= 0 时返回全 NaN 序列
* fix(Indicator): INDEXC 等公式在 kdata 有停牌缺少日期的时候出错的问题
* fix(HikyuuTdx): 修复 TDX 本地日线导入 ETF/B股/LOF/REIT 等品种价格精度10倍偏差
* fix(factor): python接口添加恢复类型参数到因子构造函数
* fix(data import): 调整导入策略，移除非日线时对成交量和成交额为0的过滤
* fix(indicator): 修复双输入指标计算 prepare 方法中的上下文获取逻辑
* fix(multifactor): 修正获取 IC 时对 "save_all_factors" 参数的检查逻辑
* fix(build): 修正查找系统 python 如果没有 python 只有 python3 的问题
* fix(build): 修复 openssl3 依赖配置，避免在 macosx 平台上使用共享库

## 2.7.9 - 2026年5月23日

**🚀 新增特性**

* feat(indicator): 新增 FACTOR 指标，支持将 Factor 对象转换为 Indicator，使其可以在指标系统中使用
* feat(indicator): 新增 ADJ_FACTOR 复权因子指标，基于股票权息数据计算后复权因子序列
* feat(indicator): 新增 ADJ_OPEN/ADJ_HIGH/ADJ_LOW/ADJ_CLOSE/ADJ_VOL 复权价格和成交量指标
* feat(KQuery): 添加ktype到秒数转换功能

**⚡️ 优化改进**

* feat(factor): 改善因子值存储，直接使用 Float64。注意：无法自动升级。

**🐞 缺陷修复**

* fix(indicator): 修复 FINANCE 指标中季报和年报在同一天发布可能冲突的问题
* fix(KData): 复权移除不必要的四舍五入，分钟级别除权日前一日最后一分钟后向复权计算错误
* fix(trade_sys): 修复MultiFactorBase中变量名拼写错误
* fix(trade_sys): 修复多因子系统中特殊标准化功能的因子名称匹配问题
* fix(factor): update_all_factors_values 增加数据一致性检查

## 2.7.8 - 2026年4月18日

**🚀 新增特性**

* feat(indicator): 新增STKTYPE股票类型指标，支持获取股票类型信息
* feat(indicator): 新增CODELIKE和NAMELIKE通配符匹配函数，支持股票代码和名称的模式匹配
* feat(indicator): 添加BARSLASTS指标, 支持动态参数
* feat(indicator): 添加指标的一元正负运算符支持（如 -MA(CLOSE(), 20)）
* feat(factor): 添加基于指标映射表的FactorSet构造函数，支持更灵活的因子创建方式
* feat(factor): 添加因子重名处理逻辑，避免因子命名冲突
* feat(trade_manage): 新增getPositionExtInfoDict方法，获取扩展持仓详情字典
* feat(trade_manage): 添加持仓记录的买卖次数统计功能
* feat(trade_manage): 增加买卖次数统计到CSV导出功能
* feat(trade_manager): 添加按股票获取扩展持仓详情功能
* feat(strategy): 为Strategy类添加动态属性支持，允许在Python中动态添加属性到Strategy实例
* feat(strategy): 调整订单数量处理逻辑以符合最小交易单位要求
* feat(strategy): 完善策略类文档并添加获取当前价格功能
* feat(StockManager): 异步加载插件以提升初始化性能
* feat(StockManager): 添加带策略上下文参数的重新加载功能
* feat(data): 强化数据去重功能并优化代码格式
* feat(data): 过滤无实际交易数据提升数据质量
* feat(data): 优化pytdx数据导入时的成交额和成交量验证逻辑
* feat(Log): 添加C++20标准支持优化断言宏性能

**⚡️ 优化改进**

* refactor(thread): 修改并行算法模板函数参数为右值引用，提升性能
* refactor(thread): 调整全局任务组实现细节
* refactor(thread): 优化线程池submit函数参数传递

**🐞 缺陷修复**

* fix(trade_sys): 修复多因子系统中参考股票为空时的异常处理
* fix(indicator): 修复涨跌停判断中的精度问题
* fix(indicator): 解决IIsLimitDown和IIsLimitUp指标中缺少StockTypeInfo头文件的问题
* fix(strategy): 修正Strategy.order_value方法的参数名，将"price"更正为"value"
* fix(sysinfo): 修复许可证过期提醒逻辑
* fixed: macOS Xcode升级后编译错误及告警处理

## 2.7.7 - 2026年3月5日

**🚀 新增特性**

* feat(factor): 新增完整的因子管理系统，支持因子的创建、存储、查询和批量计算
  - 添加 Factor 类支持因子值存储、复权类型配置和序列化
  - 添加 FactorSet 类支持批量管理多个因子，支持索引操作符和迭代器
  - 支持获取单个证券或批量证券的因子计算结果
  - 支持删除因子值数据功能
  - 支持因子公式检查和 align_dates 日期对齐参数
  - 支持特殊因子值保存
  - 支持 Block 属性进行因子匹配验证
  - 支持 FactorSet 作为多因子合成函数的输入参数
* feat(indicator): 新增涨跌停判断指标ISLIMITUP/ISLIMITDOWN支持
* feat(indicator): 重构 MDD/MRR指标实现，添加时间窗口参数支持和增量计算测试
* feat(trade_manage): 新增 getPositionDict 方法用于获取当前全部持仓记录字典
* feat(core): 添加许可证过期提醒功能
* feat(plugin): 添加 AGG_VWAP 指标的 KData 重载版本
* feat(hikyuu): 添加基于策略上下文的初始化函数
* 发布版本支持 python 3.14

**⚡️ 优化改进**

* refactor(hikyuu/utilities/thread): 优化并行计算
* feat(misc): 添加批量获取账户资金和性能数据的功能
* feat(stock): StockManager 添加互斥锁防止初始化冲突，支持加载扩展指标插件
* feat(agent): 添加多线程控制的互斥锁防止代理启停冲突

**🐞 缺陷修复**

* fix(trade_sys): crtST和现有接口不符无法使用
* fix(factor): 修复 MultiFactorBase 克隆和序列化中缺失 m_norm 的问题
* feat(HikyuuTdx): 优化板块信息下载，添加超时处理，防止卡死

## 2.7.6 - 2026年2月3日

紧急修复 2.7.5 版本CPU空转占用率过高

## 2.7.5 - 2026年2月2日

**🚀 新增特性**

* feat(indicator): 支持增量计算。如新增 extend 方法，在当前已计算基础上，自动扩展只最新数据并只计算最新数据。主要用于实盘、监控等场景加速。
* 复权增加成交量、成交金额复权
* macosx 下序列化支持
* feat(trade_sys): SE_MFxx 添加多因子选择器的复权方式配置参数(mf_recover_type), 指定MF使用特定的复权方式进行计算
* feat(KData): KData增加 getKData 方法，部分情况下可加速获取

**⚡️ 优化改进**

* 优化 MF 内存占用过多的问题
* 优化 windows 下数据量超过一定范围后并行计算性能可能出现的剧烈下降
* 优化matplotlib交互模式参数设置问题, 当不在交互式会话中时，显式设置interactive参数为False，防止绘图过慢
* 优化IC实现，使其可以作为普通指标公式使用
* 优化全局并行计算任务

**🐞 缺陷修复**

* fixed 使用更安全的方式处理python临时对象类型降级问题，防止某些情况崩溃
* fix(hikyuutdx): 初次使用下载时，板块信息下载报错
* fixed(data): 调整科创板/北交所最小交易量配置为 100
* fix(trade_sys): 卖出时通过MM判断卖出数量, 以便分钟级别回测时可以通过MM进行T+1控制
* fix(allocatefunds): 修正资金分配权重计算逻辑, 确保实际分配的权重不超过可分配权重上限，避免超出预设的资金分配限制，提高资金分配的准确性和安全性
* fixed MF_ICWeight, MF_ICIRWeight 使用标准化后的原始因子进行IC/ICIR权重计算
* fix(trade_sys): 修复MultiFactorSelector指标设置后未重置计算状态的问题
* fixed(importdata): 更新后出现KeyError: 'lazy_preload' error
* fix(gui): start_qmt 用Query.get_base_ktype_list()替换Query.get_all_ktype()
* fix(KQuery): 修正TRANS类型的时间转换参数,将g_ktype2sec映射中TRANS类型的值从60*24*3(表示3天)改为3，以确保时间转换逻辑的正确性。
* fix(draw): 优化matplotlib中指标绘制，以便不同周期范围指标能够正确绘制

## 2.7.3 - 2026年1月6日

**🚀 新增特性**

* feat(config): 添加 timeline 和 trans 预加载支持
* feat(StockManager): 添加根据指数获取板块列表功能
* feat(plugin_extind): 添加AGG_VWAP指标支持

**🐞 缺陷修复**

* fixed(datetime): 优化UTC偏移量计算性能，该问题导致 linux 平台下 clickhouse 数据加载比其他平台慢了10倍
* fixed(python): Python实现的SG等子类在赋值给C++类时可能存在临时变量类型降级的问题，导致 sys.sg = B() 缺失python _clone 实现
* fix(data): 修复本地数据导入时的可能存在结构体解包格式错误
* fix(trade_sys): 修复安全止损指标ST_Saftyloss在调用SAFTYLOSS函数时缺少CLOSE()参数
* feat(_Stock): 为set_kdata_from_df方法添加默认列参数（原和文档说明不符），设置默认的列名参数为["datetime", "open", "high", "low", "close", "amount", "volume"]

## 2.7.2 - 2025年12月24日

**🚀 新增特性**

* 新增 AF_FixedAmount 等金额资产分配，对选中的资产进行等金额分配
* 添加 lazy_preload 配置选项，预加载日线以下数据时，支持懒加载模式
* 支持无限制预加载K线数据, 当 preload_max_num 设置为小于等于 0 时，表示不对预加载的 K 线数量做限制。

**⚡️ 优化改进**

* 调整ETF最小交易量默认配置为100
* feat(trade): 支持缩扩股业务处理
* feat(HikyuuTdx): 导入股票交易和时间数据时过滤价格为零的记录
* feat(HikyuuTdx): 改进股票数据导入逻辑并增强错误处理
* feat(hikyuu_cpp): 调整对 reload_time 配置的解析和验证，只有当配置正确时才启用自动重载功能
* 优化预加载加载取消逻辑，避免无效操作
* 优化调整全局变量初始化与清理顺序
* 线程池及 PluginManager 优化

**🐞 缺陷修复**

* fix(indicator): 优化指标克隆与序列化缓冲区处理, 防止内存泄漏
* fix(trade_sys):  crtSG 函数中遗漏将创建的信号指示器对象引入全局的功能
* fix(data): 修复导入股票数据时交易量比较的错误日志输出，py311不支持f-str双引号嵌套
* fix(trade_manage): 增加对缩股的处理逻辑
* fix(mysql): 调整K线数据金额字段精度, KRecord 中的amount保持为万元(原为千元， 和其他存储引擎不一致)
* fix(hikyuu_cpp): 调整ETF、基金和B股的分时数据价格精度
* fix(draw): 解决matplotlib绘制指标时内部缺值或异常时无法绘图的问题
* fix(StrategyContext): 修复 K 线类型去重逻辑中的大小写问题，以便不区分大小写

## 2.7.1 - 2025年12月1日

**🚀 新增特性**

* 增加数据重载时间配置项, 新增 `reload_time` 配置项，用于指定每日数据重新加载的时间（格式为 HH:MM），默认值为 "00:00。需手工更改或 hikyuu.ini 或在 load 参数中指定
* 添加crtSCFilter函数用于快速创建评分过滤器实例
* 新增 crtNorm 函数用于快速创建标准化/归一化等算法函数
* 取消行业板块数据下载

**🐞 缺陷修复**

* fixed: 修正 clickhouse 存储 K 线数据中 amount 字段的单位转换问题
* fixed: 限制日期范围以适配 ClickHouse DateTime 类型
* fixed: 修改Stock_Number结构体中的number类型为double，windows下容易出现精度错误
* fixed: 更新盈利目标策略接口参数说明与实现逻辑，移除了部分子类中冗余的 `_calculate` 空实现
* fixed: HikyuuTdx 在导入股票数据时，增加对低价股低点差异的绝对值判断，避免因价格过低导致的相对误差误判。

## 2.7.0 - 2025年11月1日

**🚀 新增特性**

* 新增 SP系列滑点算法：截断正态分布滑点算法(ST_TruncNormal)、对数分布随机价格滑点算法(ST_LogNormal)、正态分布随机价格滑点算法(ST_Normal)、均匀分布随机价格算法(ST_Uniform)

**⚡️ 优化改进**

* 主包 hikyuu 去除 arrow 依赖，需要 arrow 相关功能需独立安装 pip install hikyuu-plugin，并手工引入 from hikyuu_plugin.extra import *。使用该方式，也便于自行编译的朋友，使用插件。
* clickhouse 预加载过程中直接读取数据时，保证其读取数据和预加载完成后一致
* 优化KData构造函数中的数据加载逻辑，避免在重加载或设置K线数据列表时出现数据无效的风险。
* 优化板块数据下载

**🐞 缺陷修复**

* fixed：HikyuuTDX 首次运行时因 use_download 未初始化导致闪退
* fixed：释放预加载K线数据时同时释放已加载的历史财务数据，保证重加载时读取最新的历史财务数据

## 2.6.9 - 2025年10月19日

**🚀 新增特性**

* MF多因子评分板支持指定全局因子标准化、对特定因子指定特有标准化和中性化（含行业中性化与风格因子中性化)算法

  ```python
  # 创建两个因子 ma20, ma60
  ma20 = MA(CLOSE(), 20)
  ma20.name = 'MA20'

  ma60 = MA(CLOSE(), 60)
  ma60.name = 'MA60'

  # 指定证券列表
  stks = [s for s in blocka]

  # 指定查询范围，并创建一个等权组合的 MF
  query = Query(Datetime(20150101), Datetime(20251017))
  mf = MF_EqualWeight([ma20, ma60], stks, query, ref_stk=sm["sh000001"])

  # 添加全局标准化
  mf.set_normalize(NORM_Zscore())

  # 为 ma20 添加行业中性化以及市场中性化(即按市值风格因子中性化)
  mf.add_special_normalize("MA20", NORM_Zscore(), category="行业板块", style_inds=[LOG(CLOSE()*LIUTONGPAN())])
  ```
* 增加内置因子标准化算法(NORM_Zscore/NORM_MinMax/NORM_Quantile/NORM_Quantile_Uniform)
* 新增 SE_MultiFactor2 自行指定配置时间截面评分过滤器，内置评分过滤器(SCFilter_TopN/SCFilter_Price/SCFilter_AmountLimit/SCFilter_Group等)

  ```python
  # 如为 SE_MultiFactor2 实例，设置过滤：分值不为Nan|分成10组取第0组|价格大于等于10元|成交金额不在当日排名末尾20%之内|取前10
  se.set_scores_filter(SCFilter_IgnoreNan()|SCFilter_Group(10, 0)SCFilter_Price(
              10.) | SCFilter_AmountLimit(0.2) | SCFilter_TopN(10))
  ```

  如通过 SCFilter_Group 创建过滤器进行因子分组测试：
  ![示例图片](_static/release_269.png)
* [vip]新增 GROUP 系列指标(GROUP_MAX/GROUP_MIN/GROUP_SUM/GROUP_FUNC等)，和 AGG 系列指标对应
* [vip]dateserver 增加 --parquet_path 方式保存 tick data，仅在 --save 同时为 yes 时生效
* feat(KData): 添加索引方式获取子集功能

**⚡️ 优化改进**

* HikyuuTDX 优化板块信息下载，防止下载失败情况下板块信息丢失
* [vip]优化 clickhouse 存储引擎，日线整体预加载优化至8秒，目前存储引擎日线整体加载速度: HDF5 6秒 -> clickhouse 8秒 -> mysql 22秒
* HikyuuTDX 从 PyQt5 迁移至 PySide6
* feat(hikyuu_cpp): 在 Performance 类中新增"未平仓帐户收益率%"统计项
* feat(draw): 为 tm_performance 和 sys_performance 函数添加返回主图 axis 的功能，便于用户在绘图后对图表进行进一步的自定义操作和调整。
* 编译工程优化，基于xmake合并编译功能，整体编译实际缩短三分之二

**🐞 缺陷修复**

* fix(hikyuu): 默认情况下不启动行情接收，防止在开盘后因自身合成缺失导致从 dataserver 获取行情也缺失的问题。
* fix(datetime): 修复 UTC 偏移量计算在非 Windows 平台下的问题可能不准确。
* fix(hikyuu): realtime_update 优化实时更新功能中的股票列表获取逻辑
* fix(data): 修复10年债券收益率数据导入时的日期判断逻辑

## 2.6.8 - 2025年9月5日

**🚀 新增特性**

- 新增 get_inds_view 方法，用于指定日期或范围内的系列指标结果并返回 pandas.DataFrame 结果。该方法主要用于获取系列指标结果后，使用其他 python 库，进行进一步数据处理，或日常监控打印。

  ```python
  In [3]: df = get_inds_view(blocka, [CLOSE(), OPEN(), MA(CLOSE()), AMA(CLOSE()), MA(CLOSE(),n=30)], Datetime(20250822))

  In [4]: df
  Out[4]:
        证券代码  证券名称   交易时间  CLOSE   OPEN         MA        AMA         MA
  0     SH600229  城市传媒 2025-08-22   5.89   7.23   7.087273   7.060143   7.034000
  1     SH601121  宝地矿业 2025-08-22   7.21   6.01   2.482273   2.486140   6.544000
  2     SH600227    赤天化 2025-08-22   7.97   6.41   6.292273   6.406271   2.462333
  3     SH600390  五矿资本 2025-08-22   6.62   2.59   6.585455   6.015825   6.208000
  4     SZ000612  焦作万方 2025-08-22   2.56   6.69   6.260000   6.334334   8.710933
  ...        ...       ...        ...    ...    ...        ...        ...        ...
  3467  SH603255    鼎际得 2025-08-22  32.36  32.39  31.984409  32.237558  31.445567
  3468  SH600621  华鑫股份 2025-08-22  17.91  16.80  16.134909  16.596052  15.940933
  3469  SH600999  招商证券 2025-08-22  19.32  18.68  18.342727  18.646812  18.188667
  3470  SZ002301  齐心集团 2025-08-22   7.32   7.36   7.130000   7.192394   7.109333
  3471  SH603369    今世缘 2025-08-22  42.49  42.21  40.229545  41.319146  40.089333

  [3472 rows x 8 columns]
  ```
- 新增 AGG 系列聚合指标（捐赠用户），如日线使用分钟线聚合结果

  ```python
  #如计算：每日成交金额 / 日内分钟线最大成交金额
  ind = AGG_MAX(AMO(), ktype=Query.MIN)/AMO()
  s = sm['sz000001']
  k = s.get_kdata(Query(-100, ktype=Query.DAY))
  result = ind(k)
  print(result.to_df()))
  ```
- IC 指标增加 strict 参数，strict 模式下为当前时刻的 N 日后收益，非 strict 模式下为当前时刻之前的 N 天收益
- 新增 REFX 指标，增强 REF 指标，可进行左移（未来函数， 勿在回测中使用，通常用于其他数据处理）
- K线添加分时和分笔数据支持, 在 KQuery 中添加 TIMELINE 和 TRANS 两种新 K 线类型，可直接使用指标计算分时和分笔数据

  ```python
  In [28]: s = sm['sz000001']

  In [29]: k = s.get_kdata(Query(-100, ktype=Query.TRANS))

  In [30]: MA(CLOSE())(k).to_df()
  Out[30]:
                datetime     value0
  0  2025-09-04 14:52:08  11.750000
  1  2025-09-04 14:52:11  11.750000
  2  2025-09-04 14:52:14  11.750000
  3  2025-09-04 14:52:17  11.750000
  4  2025-09-04 14:52:20  11.750000
  ..                 ...        ...
  95 2025-09-04 14:56:53  11.730455
  96 2025-09-04 14:56:56  11.730909
  97 2025-09-04 14:56:59  11.731364
  98 2025-09-04 14:57:02  11.732273
  99 2025-09-04 15:00:00  11.732727

  [100 rows x 2 columns]
  ```
- KData新增 get_kdata 方法获取对应时间范围内其他不同 K 线周期数据
- 添加 Indicator 结果集转换为 numpy.array 的新方法 to_array
- StockManager 添加 is_trading_hours 方法判断是否为交易时间段

**⚡️ 优化改进**

- 改进 python 中 std::share_ptr 引出对象的 clone 操作，提升 windows 下相关并行处理速度
- Indicaotr 优化双指标等特殊指标的表达式去重，提升公式计算性能
- 预加载模式 KData 与 Stock 共享数据、非预加载模式下捐赠用户 KData 使用LRUCache
- CVAL、SLICE、ALIGN 支持处理多结果集指标
- KRecord/KDataImp 使用全局 Null对象

**🐞 缺陷修复**

- 修复 MySQL/ClickHouse 无法按索引方式获取非预加载数据的错误
- 修复 Indicator 类中 to_numpy 函数的内存泄漏问题
- 修复 ALIGN 当日期超过给定范围时的对齐问题，优化了对齐算法
- 修复非中文环境 Windows 设置终端为中文编码导致的终端崩溃
