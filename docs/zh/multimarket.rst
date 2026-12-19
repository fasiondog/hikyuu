.. highlight:: python

多市场数据
==========

hikyuu 最初面向 A 股单市场，当前版本已支持在同一 ``StockManager`` 内登记多个市场
（期货 / 美股 / 港股 / 外汇 / 数字货币等），并保证跨市场回测的记账与核算正确。

登记与市场信息
--------------

- ``Market`` 表登记市场基本信息，并增加三个时区字段：``tz_offset_min`` （相对 UTC 的
  分钟偏移，可负）、``dst_rule`` （0=无 / 1=美式 / 2=欧式，按日历规则计算夏令时，
  不依赖 tzdata）、``data_lag`` （相对基准市场的信息可见延迟天数）。
- 参数取值：``tz_offset_min`` 取 -720 ~ 840，``dst_rule`` 取 0 / 1 / 2，``data_lag`` 非负；
  24 小时连续交易的市场（两对时段均相同）不能配置 ``dst_rule``——夏令时回拨的重复小时无法唯一
  反解。``add_market`` 在写库前按同一规则校验，非法配置返回 False；库中若已写入非法行，加载时
  该市场被忽略并记录错误日志。
- 证券类型（``StockTypeInfo``）按市场习惯登记，``unit`` 为每手乘数（如期货合约乘数）。
- 每个市场须有代表指数（``market`` + 市场默认指数代码）的日 K 线，
  ``get_trading_calendar`` 基于它生成该市场交易日历；节假日按市场维度独立登记。
- 兼容性：``BaseInfoDriver::getAllHolidays()`` 由返回全部日期的列表改为按市场分组的映射，
  自定义驱动子类（含 Python 子类）须同步改写签名。
- Python 侧 ``MarketInfo`` 支持 pickle 往返，时区字段随对象保留。

统一时间表达
------------

- **存储**：各市场按其交易所本地墙钟落盘（naive ``YYYYMMDDHHMM``），A 股存量数据零迁移；
  日线及以上保持"交易日标签"语义，不参与时刻换算。
- **读取**：分钟及以下周期在 ``Stock`` 层双向归一——入口把统一表达的查询日期反归一到
  市场本地，出口把 bar 时间归一到统一表达；``MarketInfo.isUnifiedClock()``
  （时区 +480 且无夏令时）为恒等快速路径；``KQuery.isIntradayKType()``
  按周期秒数严格小于日线判定哪些周期参与换算（TRANS 按秒计入）。
- 日频跨市场按交易日标签对齐：``data_lag``（美股 / 外汇 = 1，A 股 / 期货 / 港股 = 0）在组合层由库
  处理——``MultiSystem`` 在日线及以上轴把成员可见 K 线截断到“≤ 轴日回退 ``data_lag`` 交易日”的
  最后一根，美股 / 外汇的 T 日收盘最早于基准轴 T+1 日可见并执行；成员市场休市的轴日组合照常
  推进，该成员冻结于最后可见收盘（模式 C 共享账户除外，其成员仍按轴日原样驱动）。运行起始
  ``data_lag`` 个轴日内轴历史不足，lag 成员不驱动（其影子账户记账改记到首根可见 K 线，不会晚于首次
  驱动的成交时刻）。单证券
  ``System`` 直用时 ``data_lag`` 仍为声明性字段，策略层须自行回看，否则美股 / 外汇的 T 日收盘在
  基准轴 T 日可见，形成单向前视；分钟级不套 ``data_lag``（由时区归一承担）。
- **实盘调度**：``Strategy.run_daily`` / ``run_daily_at`` / ``StockManager.is_trading_hours``
  假定部署机时钟即统一口径（北京时间）——时段窗口自动按目标市场本地钟面换算后比较，
  假日判定按目标市场本地日期；``run_daily_at`` 的时刻钟点本身按统一口径解释。部署机时区
  不是北京时，上述判定将整体错位。
- **例外**：``dataserver -save`` 写入的 ``hku_data.ticks`` 实时快照表不服从上述统一口径，
  其时间列按写入机本地时区换算（UTC+8 机器上与 K 线口径相同，其他时区整体偏移），仅同机写读
  自洽；当前无读取方，暂不统一，详见 :doc:`vip/dataserver`。

量纲口径
--------

一切以 hikyuu API 口径为准，导入或替换数据源后用三项比值自检：

- ``KRecord.amount``：**万元**
- ``KRecord.volume``：手（日线）/ 股（分钟及以下）
- ``unit``：每手乘数（期货=合约乘数、外汇=合约规模、股票 / 币=1），
  记账 = ``price × number × unit``

.. code-block:: python

    day = stk.get_kdata(Query(Datetime(202610270000), Datetime(202610300000)))
    m1 = stk.get_kdata(Query(Datetime(202610300930), Datetime(202610301500), Query.MIN))
    print('amount ratio', day[-1].amount / sum(r.amount for r in m1))   # ≈ 1
    print('count ratio', sum(r.volume for r in m1) / day[-1].volume)    # ≈ 100

比值不达标的数据不得导入：分钟成交量必须按股存（日线按手），分钟成交额必须与日线同单位。
仓库内 ``test_data`` 的 SH600004 / SH000001 / SZ000001 分钟 fixture 属历史遗留（金额约为应有值的
100 倍、成交量按手存），只用于驱动读取与聚合测试，勿据此做金额或量级断言；SZ399001 是按口径
重建的样本。

外汇与数字货币的记账口径：数量按基础货币量 / 币量理解，盈亏 = 价差 × 数量 × ``unit``
（默认 1，恰好给出报价货币金额）；标准手（10 万基础货币）、点值、最小名义额等交易约束
无内置建模，须通过运行期覆盖（如 ``min_trade_number``）或策略层自行落实。

品种参数与运行期覆盖
--------------------

类型级 ``StockTypeInfo`` 给出 tick / tickValue / precision / 手数的默认值；品种级差异
（期货合约乘数、港股每手、最小变动价位）存于 ``stockparam`` 表（SQLite / MySQL 用
``(marketid, code)`` 定位，ClickHouse 用 ``(market, code)``，由导入侧按交易所合约参数写入，
未升级的旧库自动回退类型默认），加载时品种级优先于类型级；
运行期覆盖优先级最高：

- ``tick`` / ``tick_value``：``unit = tick_value / tick`` 随覆盖即时生效；在 tick 保持 1 时
  把 ``tick_value`` 设为 10，即得螺纹钢的合约乘数 10 吨/手。
- ``min_trade_number`` / ``max_trade_number``：``TradeManager.buy/sell`` 的手数校验直接读取。
- ``precision``：交易成本与价格的舍入位数。
- ``last_datetime``：到期日，此后 ``buy`` / ``sell_short`` 一律拒开新仓（平仓不受限）。

.. code-block:: python

    rb = sm["SHFRB0000"]
    rb.tick_value = 10.0                         # unit = tick_value / tick = 10
    rb.min_trade_number = 1
    rb.last_datetime = Datetime(202612310000)    # 到期后不再开新仓

覆盖只作用于当前进程、不落库：换进程或在 ``load_hikyuu`` 之后需重新设置（也可把类型级默认值
写进 ``StockTypeInfo``，覆盖同市场同类型的全部品种）。

kdata 配置
----------

``[kdata]`` 段以 ``{market}_{ktype}`` 为键配置各市场的数据文件：键按第一个 ``_`` 切分
（市场代码不得含下划线，大小写不敏感），``time`` 键映射分时 TIMELINE。未配置的市场
或周期返回空数据（静默零输出）。HDF5 的 K 线价格按市场选用存储格式：A 股市场（SH/SZ/BJ）
沿用定点 ×1000（3 位小数上限），其余市场用 Float64 原样保存 API 价格（无小数位限制）。
读侧按数据集实际字段类型自适应，因此旧的定点格式文件仍可正常读取；导入端新建数据集时
按市场决定格式，已存在的数据集保持其原有格式。分时 / 逐笔仍为定点 ×1000。

SQLite 后端的 K 线表名只取 code（忽略 market），因此 ``type = sqlite3`` 时必须为每个市场各配
一个库文件（``sh_day`` / ``sz_day`` 分别指向各自的 ``.db``），同码品种（如 SH000001 与
SZ000001）才不会互读对方的数据；库内表名按 code 小写建。

加载范围
--------

- ``load_hikyuu(stock_list=[...])`` 或环境变量 ``HKU_STOCK_LIST``（``;`` 分隔）显式限定
  加载范围：未列出的证券不登记，随之不加载 K 线、不参与预加载；识别不了的代码告警后跳过。
- 证券代码在 BaseInfo 与 K 线存储中统一大写（由导入端保证）；内部匹配与查询同样按大写归一，
  因此清单里的代码大小写不影响匹配，币对可带 ``/``；SQLite / MySQL 的 K 线表名由驱动内部转小写。
- ``SH000001`` / ``SH000300`` 属默认必加载项，无论清单如何都会被登记。
- ``load_hikyuu(market_list=[...])`` 在 ``stock_list=["all"]`` 时按市场限定加载范围，
  ``stock_type_list=[...]`` 同理按证券类型限定，两者同时给出时取交集；列表为空表示不过滤，
  市场清单中含 ``ALL`` 也视为不过滤。范围外的证券不登记、不参与预加载，列式批量 K 线加载
  自动退化为逐只预加载。范围内各市场的代表指数（``MarketInfo`` 记录的指数）总是保留，因此
  ``stock_type_list`` 不含指数类型时交易日历仍可用；其余板块指数仍按类型过滤。
- ``HKU_STOCK_LIST`` 仅被 Python 层 ``load_hikyuu`` 消费（C++ ``hikyuu_init``
  绑定层固定为全量加载，C++ 侧可用 hikyuu 参数 ``load_market_list`` /
  ``load_stock_type_list`` 收窄）。
- 使用 ``stock_list`` 限定时，须把所用市场的代表指数列入清单，否则其交易日历为空。
- 预加载（preload）仍按周期全局生效（无按市场粒度的预加载开关），但只有已登记的证券参与。

组合日历
--------

``MultiSystem.run(query)`` 的驱动日历默认为**子系统标的所在市场的合并日历**（聚合自身的标的也
计入；没有交易日历的市场回退到其自身 K 线日期）：跨市场组合既不跳过某一市场独有的交易日，也
不会在另一市场独有的交易日上空跑。当时间轴需要与标的口径无关时（例如按 NYSE 日历驱动美股组
合），显式注入：

.. code-block:: python

    q = Query(Datetime(20050104), Datetime(20111206), Query.DAY)
    ms.set_axis_mode("calendar")
    ms.set_date_axis(sm.get_trading_calendar(q, "NYSE"))  # get_trading_calendar 的市场默认为 "SH"
    ms.run(q)

能力边界
--------

- **MySQL 升级脚本含 DDL，中断后不可直接重跑**：DDL 隐式提交，``0032`` / ``0033`` 中断后重跑
  会在 ADD COLUMN 处报 Duplicate column，须按脚本头注释手动恢复（或开发库直接删库重建）；
  SQLite / ClickHouse 的升级脚本幂等可重跑。
- **SQLite 后端仅支持 K 线**：无分时 / 逐笔（需 HDF5 / MySQL / ClickHouse）；表名只取
  code（忽略 market），同一库文件内跨市场同码会串号，**必须每市场每周期独立库文件**；
  ``convert`` 聚合的分钟桶边界为硬编码 A 股时段，仅适用于 A 股。
- **夜盘 / 多时段**：``isTransactionTime`` 仅支持两时段且跨午夜判 false，只影响实时
  行情过滤，回测不受影响。
- **期货回测的盯市与强平为可选能力**：``margin_accounting=false``（默认）时无逐日盯市、
  无强平流程，保证金仅在开仓时记录；设为 ``true`` 后启用结算价盯市、追保强平、融资利息
  与折算率。期货空头无借券记录（``borrow_asset == 0``）。资金口径统一用
  ``net_assets() / profit()``，股票做空场景下 ``total_assets()`` 会因 ``borrow_asset``
  虚增。
- **多币种记账**：通过 ``TradeManager`` 的 ``currency_rates`` 参数按市场键（如 ``HK:0.92``）
  或类型键（如 ``12:0.05``）把外币金额静态折算到账户货币（按当前汇率一次性折算，不是
  逐日历史汇率）；未配置的市场按 1.0 记账并告警一次。当前无混币种守卫，跨币种组合务必
  为每个市场配置汇率。汇率键为市场 / 类型粒度，同一市场内不同报价币种（如 ``EURUSD``
  与 ``USDJPY``）无法区分，此类场景仍需在数据侧折算后导入。
