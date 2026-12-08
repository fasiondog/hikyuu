.. py:currentmodule:: hikyuu
.. highlight:: python

证券管理
========

构建K线查询条件
-----------------
    
.. py:class:: Query

    K线数据查询条件，一般在Python中使用 Query 即可，不用指明 Query。

    .. py:method:: __init__(start, end=None, ktype=Query.DAY, recover_type=Query.NO_RECOVER)

        构造K线查询条件，支持按索引与按日期两种方式：

        - 按索引：``start`` / ``end`` 为整数索引，区间为 ``[start, end)``
        - 按日期：``start`` / ``end`` 为 :py:class:`Datetime`，区间为 ``[start, end)``

        ``end`` 省略表示右开区间；``ktype`` 默认为 ``Query.DAY``，
        ``recover_type`` 默认为 ``Query.NO_RECOVER``。

    简化 :py:data:`Query.KType` 枚举值
    
    - Query.DAY - 日线类型
    - Query.WEEK - 周线类型
    - Query.MONTH - 月线类型
    - Query.QUARTER - 季线类型
    - Query.HALFYEAR - 半年线类型
    - Query.YEAR - 年线类型
    - Query.MIN - 1分钟线类型
    - Query.MIN5 - 5分钟线类型
    - Query.MIN15 - 15分钟线类型
    - Query.MIN30 - 30分钟线类型
    - Query.MIN60 - 60分钟线类型
    - Query.HOUR2 - 2小时线类型
    - Query.DAY3 - 3日线类型
    - Query.DAY5 - 5日线类型
    - Query.DAY7 - 7日线类型
    - Query.MIN3 - 3分钟线类型
    - Query.HOUR4 - 4小时线类型
    - Query.HOUR6 - 6小时线类型
    - Query.HOUR12 - 12小时线类型
    - Query.TIMELINE - 分时线类型
    - Query.TRANS - 分笔线类型

    简化 :py:data:`Query.RecoverType` 枚举值
    
    - Query.NO_RECOVER      - 不复权
    - Query.FORWARD         - 前向复权
    - Query.BACKWARD        - 后向复权
    - Query.EQUAL_FORWARD   - 等比前向复权
    - Query.EQUAL_BACKWARD  - 等比后向复权

    .. py:attribute:: start 
    
        起始索引，当按日期查询方式创建时无效，为 constant.null_int64
        
    .. py:attribute:: end

        结束索引，当按日期查询方式创建时无效，为 constant.null_int64
        
    .. py:attribute:: start_datetime
    
        起始日期，当按索引查询方式创建时无效，为 constant.null_datetime
        
    .. py:attribute:: end_datetime
    
        结束日期，当按索引查询方式创建时无效，为 constant.null_datetime
        
    .. py:attribute:: query_type
    
        查询方式
        
    .. py:attribute:: ktype
    
        查询的K线类型
        
    .. py:attribute:: recover_type
    
        查询的复权类型
        
    .. py:attribute:: ktype_in_sec
    
        获取ktype对应的秒数，返回 TimeDelta 对象
        
        :rtype: TimeDelta
    
    .. py:data:: QueryType
    
        查询方式定义
        
        - DATE  - 按日期方式查询
        - INDEX - 按索引方式查询
    
    .. py:data:: KType
    
        K线类型枚举定义
        
        - DAY      - 日线类型
        - WEEK     - 周线类型
        - MONTH    - 月线类型
        - QUARTER  - 季线类型 
        - HALFYEAR - 半年线类型 
        - YEAR     - 年线类型 
        - MIN      - 1分钟线类型
        - MIN5     - 5分钟线类型
        - MIN15    - 15分钟线类型
        - MIN30    - 30分钟线类型
        - MIN60    - 60分钟线类型
        - HOUR2    - 2小时线类型
        - DAY3     - 3日线类型
        - DAY5     - 5日线类型
        - DAY7     - 7日线类型
        - MIN3     - 3分钟线类型
        - HOUR4    - 4小时线类型
        - HOUR6    - 6小时线类型
        - HOUR12   - 12小时线类型
        - TIMELINE - 分时线类型
        - TRANS    - 分笔线类型

    .. py:data:: RecoverType
    
       K线复权类别枚举定义
    
       - NO_RECOVER      - 不复权
       - FORWARD         - 前向复权
       - BACKWARD        - 后向复权
       - EQUAL_FORWARD   - 等比前向复权
       - EQUAL_BACKWARD  - 等比后向复权

    .. note::
    
       **复权口径说明**（与主流数据源对齐，便于跨平台比对）
    
       - 非等比复权（FORWARD / BACKWARD）为除权公式法，与通达信一致：
    
         - 前复权：复权价 = [(原价 － 现金红利) + 配股价 × 股份变动比例] ÷ (1 + 股份变动比例)
         - 后复权：复权价 = 原价 × (1 + 股份变动比例) － 配股价 × 股份变动比例 + 现金红利
    
       - 等比复权（EQUAL_FORWARD / EQUAL_BACKWARD）为复权因子法，与 Wind / tushare / 聚宽一致：
         复权因子 = 除权前收盘价 ÷ 除权（息）参考价；后复权价 = 原价 × 累计因子，前复权价 = 原价 × 累计因子 ÷ 最新累计因子
       - **基准固定**：前复权以数据最后一日为基准，后复权以数据起点（上市）为基准，且与查询区间无关；
         同一日期在不同区间查询结果一致（定点复权直接取切片即可）
       - **只对价格复权**：成交量与成交额保持原始值（与 Wind / 聚宽等一致），因此以原始股本计算换手率、
         成交额类分析在复权数据上依然正确；如需与复权价配套的成交量，使用 :py:func:`ADJ_VOL`
         （= VOL / ADJ_FACTOR，量与价格使用同一因子，保持成交额不变）
       - **周线及以上周期**：先按日线复权再聚合（对含除权日的周期更精确；部分数据源直接用周期价乘因子）

    .. py:method:: is_right_opening(self)

        判断是否为右开区间，即未指定结束时间

    .. py:staticmethod:: is_valid_ktype(ktype)

        判断指定的K线类型是否有效

        :param KType ktype: K线类型
        :return: 是否有效
        :rtype: bool

    .. py:staticmethod:: is_base_ktype(ktype)

        判断指定的K线类型是否为基础K线类型

        :param KType ktype: K线类型
        :return: 是否为基础K线类型
        :rtype: bool

    .. py:staticmethod:: is_extra_ktype(ktype)

        判断指定的K线类型是否为扩展K线类型

        :param KType ktype: K线类型
        :return: 是否为扩展K线类型
        :rtype: bool

    .. py:staticmethod:: get_base_ktype_list()

        获取所有基础K线类型

        :return: 基础K线类型列表
        :rtype: list[Query.KType]

    .. py:staticmethod:: get_extra_ktype_list()

        获取所有扩展K线类型

        :return: 扩展K线类型列表
        :rtype: list[Query.KType]

    .. py:staticmethod:: get_ktype_in_min(ktype)

        获取指定K线类型对应的分钟数。建议优先使用 ``get_ktype_in_seconds``，
        后者同时覆盖 TRANS 等按秒计的周期。

        :rtype: int

    .. py:staticmethod:: get_ktype_in_seconds(ktype)

        获取指定K线类型对应的秒数，覆盖 TRANS 等按秒计的周期。

        :rtype: int


StockManager/Block/Stock
-----------------------------

.. py:class:: StockManager

    证券信息管理类
    
    .. py:attribute:: data_ready
    
        是否所有数据已准备就绪（加载完毕）
        
    .. py:attribute:: load_failed
    
        最近一次数据加载是否失败（预加载仅为缓存预热，加载失败后查询仍由数据驱动实时取数，只是预加载部分可能不完整）
        
    .. py:staticmethod:: instance()
    
        获取StockManager单例实例
        
    .. py:method:: init(self, base_info_param, block_param, kdata_param, preload_param, hikyuu_param[, context])
    
        初始化函数，必须在程序入口调用
        
        :param Parameter base_info_param: 基础信息数据驱动参数
        :param Parameter block_param: 板块信息数据驱动参数
        :param Parameter kdata_param: K线数据驱动参数
        :param Parameter preload_param: 预加载参数
        :param Parameter hikyuu_param: 其他hikyuu参数
        :param StrategyContext context: 策略上下文, 默认加载全部证券
        
    .. py:method:: wait_data_ready(self)
    
        简单阻塞，等待所有数据准备就绪（加载完毕）；加载失败时提前返回
        
    .. py:method:: cancel_load(self)
    
        取消所有数据加载
       
    .. py:method:: get_base_info_parameter(self)
    
        :return: 基础信息数据驱动参数
        :rtype: Parameter
        
    .. py:method:: get_block_parameter(self)

        :return: 板块信息数据驱动参数
        :rtype: Parameter
        
    .. py:method:: get_kdata_parameter(self)
    
        :return: K线数据驱动参数
        :rtype: Parameter
        
    .. py:method:: get_preload_parameter(self)
    
        :return: 预加载参数
        :rtype: Parameter
        
    .. py:method:: get_hikyuu_parameter(self)
    
        :return: 其他hikyuu参数
        :rtype: Parameter

    .. py:method:: get_context(self)

        :return: 获取当前上下文
        :rtype: StrategyContext

    .. py:method:: set_plugin_path(self, path)
    
        设置插件路径，仅在初始化之前设置有效
        
    .. py:method:: get_plugin_path(self)
    
        :return: 获取插件路径
        :rtype: str
        
    .. py:method:: set_language_path(self, path)
    
        设置多语言支持的翻译文件所在路径，仅在初始化之前设置有效
    
    .. py:method:: reload(self)
    
        重新加载所有证券数据
        
    .. py:method:: reload_with(self, context)
    
        带策略上下文参数的重新加载，如果 context 中证券列表为空，将沿用原有 context
        
        :param StrategyContext context: 策略上下文
    
    .. py:method:: tmpdir(self)
    
        获取用于保存零时变量等的临时目录，如未配置则为当前目录 由 m_config 中的"tmpdir"指定

    .. py:method:: datadir(self)

        获取财务数据目录
    
    .. py:method:: get_market_list(self)
    
        获取市场简称列表
        
        :rtype: StringList
    
    .. py:method:: get_market_info(self, market)
    
        获取相应的市场信息
        
        :param string market: 指定的市场标识（市场简称）
        :return: 相应的市场信息，如果相应的市场信息不存在，则返回Null<MarketInfo>()
        :rtype: MarketInfo
    
    .. py:method:: get_market_stock(self, market)
    
        获取指定市场的代表指数（可能为空）
        
        :param string market: 指定的市场标识（市场简称）
        :return: 相应的市场代表指数，如果相应的市场信息不存在，则返回Null<Stock>()
        :rtype: Stock
    
    .. py:method:: get_stock_type_info(self, stk_type)
    
        获取相应的证券类型详细信息
        
        :param int stk_type: 证券类型，参见： :py:data:`constant`
        :return: 对应的证券类型信息，如果不存在，则返回Null<StockTypeInfo>()
        :rtype: StockTypeInfo

    .. py:method:: get_stock_type_list(self)

        获取所有证券类型详细信息

        :return: 所有证券类型详细信息
        :rtype: DataFrame
        
    .. py:method:: get_stock(self, querystr)
    
        根据"市场简称证券代码"、"市场简称.证券代码"或"证券代码.市场简称"获取对应的证券实例

        :param str querystr: 支持以下格式（不区分大小写）："市场简称证券代码"、"市场简称.证券代码"、"证券代码.市场简称"，如"sh000001"、"sh.000001"、"000001.sh"；证券代码本身不含 '/'
        :return: 对应的证券实例，如果实例不存在，则Null<Stock>()，不抛出异常
        :rtype: Stock
    
    .. py:method:: get_stock_list(self[, filter=None])
    
        获取证券列表
        
        :param func filter: 输入参数为 stock, 返回 True | False 的过滤函数

        filter 在列表快照上执行，允许在 filter 内增删证券
        
    .. py:method:: __getitem__

        同 get_stock
        
    .. py:method:: __len__
    
        返回证券数量
        
    .. py:method:: __iter__
    
        遍历所有证券
        
    .. py:method:: get_category_list(self)
    
        获取所有板块分类（含内部板块分类 A/G/START/ETF）
        
        :return: 所有板块分类
        :rtype: StringList
    
    .. py:method:: get_block(self, category, name)
    
        获取预定义的板块
        
        :param str category: 板块分类
        :param str name: 板块名称
        :return: 板块，如找不到返回空Block
        :rtype: Block

    .. py:method:: add_block(self, block)

        将独立的板块加入到数据库中，板块通过 category+name 区分，数据库中相同板块将被覆盖。注意，如果板块发生变化，需要调用 save_block 重新保存。

        :param Block block: 新增的板块
        
    .. py:method:: save_block(self, block)
    
        保存发生变化后的板块至数据库
        
        :param Block block: 板块实例

    .. py:method:: remove_block(self, block)

        从数据库系统中删除板块

        :param Block block: 要删除的板块
        
    .. py:method:: get_block_list(self[, category])
    
        获取指定分类的板块列表（含该分类下的内部板块）
        
        :param str category: 板块分类
        :return: 板块列表
        :rtype: BlockList

    .. py:method:: get_block_list_by_index_stock(self, index_stk)

        获取指定指数的板块列表

        :param Stock index_stk: 指数
        :return: 板块列表
        :rtype: BlockList        
    
    .. py:method:: get_trading_calendar(self, query[, market='SH'])
                  get_trading_calendar(self, stk_list, query)
    
        获取交易日历
        
        **方式一：** 获取指定市场的交易日历
        
        :param Query query: Query查询条件
        :param str market: 市场简称，默认为'SH'
        :return: 日期列表
        :rtype: DatetimeList
        
        **方式二：** 根据指定的证券列表获取叠加后的交易日历（主要用于包含不同市场证券时）

        - A 股市场（SH/SZ/BJ）共用 SH 的交易日历；
        - 没有交易日历的市场（如数字货币）使用其证券自身的 K 线日期；此时若按索引方式查询且涉及
          多只证券，索引区间会分别在各自的 K 线空间内解释，日志中给出警告

        :param StockList stk_list: 股票列表
        :param Query query: Query查询条件
        :return: 日期列表
        :rtype: DatetimeList
        
    .. py:method:: is_holiday(self, d, market="SH")

        判断时间对应日期是否为指定市场的节假日

        :param Datetime d: 指定的时间
        :param str market: 市场简称，使用该市场的节假日日历，默认为 "SH"
        :return: 是否为节假日
        :rtype: bool

        .. note:: 周末按市场区分：加密货币（24x7）周末不休市，其余市场周末休市；无自有节假日行的市场，工作日不算假日（照常交易）

    .. py:method:: market_local_to_unified(self, d, market)

        将以市场本地墙钟书写的时间转为统一表达（北京时间 naive）

        K 线读出的 datetime 本身已是统一表达，用同一口径书写查询无需转换；仅当时刻来自该市场本地
        钟面时才用本函数。日线及以上为纯交易日标签，禁止转换。

        :param Datetime d: 该市场本地墙钟下的时间
        :param str market: 市场简称
        :return: 统一表达下的时间
        :rtype: Datetime

    .. py:method:: unified_to_market_local(self, d, market)

        将统一表达（北京时间 naive）的时间转为该市场本地墙钟

        :param Datetime d: 统一表达下的时间
        :param str market: 市场简称
        :return: 该市场本地墙钟下的时间
        :rtype: Datetime

    .. py:method:: is_trading_hours(self, d: Datetime, market: str)

        判断指定时间对应的日期是否为交易时间

        节假日闸门按指定市场自身的日历与周末规则判断（如 BINANCE 周末不休市）

        :param Datetime d: 待判断的时间
        :param str market: 市场简称
        :return: 是否为交易时间
        :rtype: bool
    

    .. py:method:: add_stock(self, stock)

        谨慎调用！！！仅供增加某些临时的外部 Stock, 通常配合 Stock.set_krecord_list 方法直接使用外部来源的数据

        :param Stock stock: sm 外部自行创建的 Stock

    .. py:method:: remove_stock(self, market_code)

        从 sm 中移除 market_code 代表的证券，谨慎使用！！！通常用于移除临时增加的外部 Stock

        :param str market_code: 同 :py:meth:`get_stock` 支持的格式

    .. py:method:: get_history_finance_all_fields(self)

        获取所有历史财务信息字段及其索引

    .. py:method:: get_history_finance_field_index(self, name)

        根据字段名称，获取历史财务信息相应字段索引

    .. py:method:: get_history_finance_field_name(self, index)

        根据字段索引，获取历史财务信息相应字段名


.. py:class:: Stock

    证券对象

    .. py:attribute:: id : 内部id，一般用于作为map的键值使用
    .. py:attribute:: market : 获取所属市场简称，市场简称是市场的唯一标识
    .. py:attribute:: code : 获取证券代码
    .. py:attribute:: market_code : 市场简称+证券代码，如: sh000001
    .. py:attribute:: name : 获取证券名称
    .. py:attribute:: type 
    
        获取证券类型，参见：:py:data:`constant`
        
    .. py:attribute:: valid : 该证券当前是否有效
    .. py:attribute:: start_datetime : 证券起始日期
    .. py:attribute:: last_datetime : 证券最后日期
    .. py:attribute:: tick : 最小跳动量
    .. py:attribute:: tick_value : 最小跳动量价值
    .. py:attribute:: unit : 每单位价值 = tickValue / tick（tick 为 0 时默认 1.0）
    .. py:attribute:: precision : 价格精度
    .. py:attribute:: atom : 最小交易数量，同minTradeNumber
    .. py:attribute:: min_trade_number : 最小交易数量
    .. py:attribute:: max_trade_number : 最大交易数量

    .. py:method:: is_null(self)
    
        是否为Null
    
        :rtype: bool
    
    .. py:method:: get_kdata(self, query)
    
        获取K线数据
        
        :param Query query: 查询条件
        :return: 满足查询条件的K线数据
        :rtype: KData
    
    .. py:method:: get_count(self[, ktype=Query.DAY])
    
        获取不同类型K线数据量
        
        :param Query.KType ktype: K线数据类别
        :return: K线记录数
        :rtype: int
    
    .. py:method:: get_market_value(self, date, ktype)
    
        获取指定时刻的市值，即小于等于指定时刻的最后一条记录的收盘价
        
        :param Datetime date: 指定时刻
        :param Query.KType ktype: K线数据类别
        :return: 指定时刻的市值
        :rtype: float
    
    .. py:method:: get_krecord(self, pos[, ktype=Query.DAY])
    
        获取指定索引的K线数据记录，未作越界检查
        
        :param int pos | Datetime datetime: 指定的索引位置，或日期
        :param Query.KType ktype: K线数据类别
        :return: K线记录
        :rtype: KRecord
    
    
    .. py:method:: get_krecord_list(self, query)
    
        获取查询条件指定的K线记录，一般不直接使用，用getKData替代
        
        :param Query query: 查询条件
        :return: K线记录列表
        :rtype: KRecordList
    
    .. py:method:: get_datetime_list(self, query)
    
        获取日期列表
        
        :param Query query: 查询条件
        :rtype: DatetimeList

    .. py:method:: get_timeline_list(self, query)
    
        获取分时线数据
        
        :param Query query: 查询条件（查询条件中的K线类型、复权类型参数此时无用）
        :rtype: TimeLineList
    
    .. py:method:: get_trans_list(self, query)
    
        获取历史分笔数据
        
        :param Query query: 查询条件（查询条件中的K线类型、复权类型参数此时无用）
        :rtype: TransList

    .. py:method:: get_weight(self[, start, end])
    
        获取指定时间段[start,end)内的权息信息。未指定起始、结束时刻时，获取全部权息记录。
        
        :param Datetime start: 起始时刻
        :param Datetime end: 结束时刻
        :rtype: StockWeightList
        
    .. py:method:: get_finance_info(self)
    
        获取当前财务信息
        
        :rtype: Parameter
        
    .. py:method:: get_history_finance(self)
    
        获取所有历史财务信息列表，字段信息可参考 StockManager 中的相关方法: get_history_finance_all_fields/get_history_finance_field_index/get_history_finance_field_name 方法
        
        日常建议直接使用指标 FINANCE 获取财务数据
        
        :param Datetime date: 指定日期必须是0331、0630、0930、1231，如 Datetime(201109300000)
        :rtype: list
    
    .. py:method:: set_krecord_list(self, krecord_list[, ktype=Query.DAY])

        谨慎调用！！！直接设置当前内存 KRecordList, 仅供需临时增加的外部 Stock 设置 K 线数据
        如果数据格式为 pandas.DataFrame, 可以使用 set_kdata_from_df 方法。
        本方法不改变证券的 ``start_datetime`` / ``last_datetime``（注册有效期），临时证券如需
        到期控制（如到期后拒绝开新仓、保证金到期强平），请显式设置 ``last_datetime``。

        :param sequence krecord_list: 一个可迭代变量获取 KRecord 实例的对象，如: list (仅包含 KRecord 实例)
        :param Query.KType ktype: K线类别

    .. py:method:: set_kdata_from_df(self, df, cols, [ktype=Query.DAY])

        谨慎调用！！！直接设置当前内存数据，意味着 Stock 的基础数据变更。
        从 DataFrame 中获取 KRecordList, 并设置给当前Stock。df, 必须按顺序指定列名，默认为: ("datetime", "open", "high", "low", "close", "amount", "volume"))")

        .. code-block:: python

            import baostock as bs
            import pandas as pd
            lg = bs.login()

            rs = bs.query_history_k_data_plus("sh.600246",
                                            "date,code,open,high,low,close,volume,amount,adjustflag",
                                            start_date='2020-01-01', end_date='2025-12-31')
            print('query_history_k_data_plus respond error_code:'+rs.error_code)
            print('query_history_k_data_plus respond  error_msg:'+rs.error_msg)

            #### 打印结果集 ####
            data_list = []
            while (rs.error_code == '0') & rs.next():
                # 获取一条记录，将记录合并在一起
                data_list.append(rs.get_row_data())
            result = pd.DataFrame(data_list, columns=rs.fields)
            print(result)
            result['datetime'] = pd.to_datetime(result['date'])
            print(result)

            stock = Stock('TMP', '600246', 'test')
            stock.set_kdata_from_df(result)
            print(stock)        

        :param DataFrame df: 输入数据
        :param list cols: 列名
        :param Query.KType ktype: K线类别


    .. py:method:: realtime_update(self, krecord)
    
        （临时函数）只用于更新内存缓存中的日线数据

        单机数据服务客户端模式下：普通证券（本地无缓冲）的更新经 IPC 转发至主进程应用并
        镜像至共享内存（全体客户端可读）；临时证券（经 set_krecord_list 建有本地缓冲）则
        就地更新本地缓存、不外发。
        
        :param KRecord krecord: 新增的实时K线记录
        
    .. py:method:: get_last_update_time(self[, ktype=Query.DAY])

        获取指定类型 K 线数据的最后更新时刻。单机数据服务客户端模式下，普通证券转发至
        主进程取其缓冲刷新时刻，临时证券（经 set_krecord_list 指定外部数据）则返回本地写入时刻。

        :param Query.KType ktype: K线类型
        :rtype: Datetime

    .. py:method:: load_kdata_to_buffer(self, ktype)
    
        将指定类别的K线数据加载至内存缓存
        
        :param Query.KType ktype: K线类型

    .. py:method:: release_kdata_buffer(self, ktype)
    
        释放指定类别的内存K线数据
        
        :param Query.KType ktype: K线类型

    .. py:method:: get_belong_to_block_list(self[, category=None])
    
        获取所属板块列表

        :param str category: 指定的板块分类，为 None 时，返回所有板块分类下的所属板块
        :rtype: list    
    
    
.. py:class:: Block

    板块类，可视为证券的容器
    
    .. py:attribute:: category : 板块分类
    .. py:attribute:: name : 板块名称
    .. py:attribute:: index_stock: 对应指数（可能为空 Stock）
    
    .. py:method:: __init__(self, category, name):
    
        构建一个新的板块实例，并指定其板块分类及板块名称
    
        :param str category: 板块分类
        :param str name: 板块名称

    .. py:method:: __init__(self, block):
    
        通过其他板块实例构建新的板块实例
    
        :param Block block: 板块实例
    
    .. py:method:: size(self)
    
        包含的证券数量
        
    .. py:method:: empty(self)
    
        是否为空
        
    .. py:method:: get(self, market_code)

        根据"市场简称证券代码"、"市场简称.证券代码"或"证券代码.市场简称"获取对应的证券实例

        :param str market_code: 同 :py:meth:`get_stock` 支持的格式
        :return: 对应的证券实例，如果实例不存在，则Null<Stock>()，不抛出异常
        :rtype: Stock

    .. py:method:: add(self, stock)
    
        加入指定的证券
        
        :param Stock stock: 待加入的证券
        :return: 是否成功加入
        :rtype: bool
        
        add(self, market_code)
    
        根据"市场简称证券代码"加入指定的证券
        
        :param str market_code: 市场简称证券代码
        :return: 是否成功加入
        :rtype: bool

    .. py:method:: remove(self, stock)
    
        移除指定证券
        
        :param Stock stock: 指定的证券
        :return: 是否成功
        :rtype: bool
        
        remove(self, market_code)
    
        移除指定证券
        
        :param str market_code: 市场简称证券代码
        :return: 是否成功
        :rtype: bool
        
    .. py:method:: clear(self)

        移除包含的所有证券
        
    .. py:method:: __len__(self)  

        包含的证券数量
        
    .. py:method:: __getitem__(self, market_code)

        根据"市场简称证券代码"、"市场简称.证券代码"或"证券代码.市场简称"获取对应的证券实例

        :param str market_code: 同 :py:meth:`get_stock` 支持的格式
        :return: 对应的证券实例，如果实例不存在，则Null<Stock>()，不抛出异常
        :rtype: Stock        

     

其它证券信息定义
------------------

.. py:class:: StockTypeInfo

    股票类型详情记录
    
    .. py:attribute:: type : 证券类型
    .. py:attribute:: description : 描述信息
    .. py:attribute:: tick : 最小跳动量
    .. py:attribute:: tick_value : 每一个tick价格
    .. py:attribute:: unit : 每最小变动量价格，即单位价格 = tickValue / tick（tick 为 0 时默认 1.0）
    .. py:attribute:: precision : 价格精度
    .. py:attribute:: min_trade_num : 每笔最小交易量
    .. py:attribute:: max_trade_num : 每笔最大交易量


.. py:class:: StockWeight

    权息记录
    
    .. py:attribute:: datetime : 权息日期
    .. py:attribute:: count_as_gift : 每10股送X股
    .. py:attribute:: count_for_sell : 每10股配X股
    .. py:attribute:: price_for_sell : 配股价
    .. py:attribute:: bonus : 每10股红利
    .. py:attribute:: increasement : 每10股转增X股
    .. py:attribute:: total_count : 总股本（万股）
    .. py:attribute:: free_count : 流通股（万股）
    

.. py:class:: StockWeightList

    std::vector<StockWeight> 包装，见 :py:class:`StockWeight`

    .. py:method:: to_numpy(self)

        转为 numpy 数组

    .. py:method:: to_pandas(self)

        转为 pandas DataFrame

    .. py:method:: to_pyarrow(self)

        转为 pyarrow Table


.. py:class:: MarketInfo

    市场信息记录
    
    .. py:attribute:: market : 市场简称（如：沪市“SH”, 深市“SZ”）
    .. py:attribute:: name : 市场全称
    .. py:attribute:: description : 描述说明
    .. py:attribute:: code : 该市场对应的主要指数，用于获取交易日历
    .. py:attribute:: last_datetime : 该市场K线数据最后交易日期
    .. py:attribute:: open_time1 : 交易时段1开始时间
    .. py:attribute:: close_time1 : 交易时段1结束时间
    .. py:attribute:: open_time2 : 交易时段2开始时间
    .. py:attribute:: close_time2 : 交易时段2结束时间
    .. py:attribute:: tz_offset_min : 标准 UTC 偏移（分钟），如 UTC+8 为 480
    .. py:attribute:: dst_rule : 夏令时规则：0=无，1=美国，2=欧盟
    .. py:attribute:: data_lag : 相对基准市场的可见性延迟（交易日）

    .. py:method:: is_valid(self)

        记录是否有效，market 为空表示无效（null）记录