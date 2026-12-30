.. py:currentmodule:: hikyuu.indicator
.. highlight:: python

内建技术指标
============

缺失值（NaN / ±Inf）处理口径
----------------------------

* **窗口公式**（MA、WMA、STDEV、VAR、CORR、COV、HHV、LLV 等）：非有限值被剔除、不参与聚合，带分母的公式分母只计有效数；窗口满足最小有效数（均值/极值类为 1，方差/相关类为 2）即正常输出，全缺失窗口输出 null。
* **递归公式**（EMA、SMA、DMA、MACD、AMA、KALMAN 等）：非有限值所在 bar 保持上一根输出（内部状态冻结，不会永久污染）；前导非有限值使状态保持未播种，直到首个有限观测。
* **逐 bar 变换与累加器**（ABS、LOG、SQRT、REF、SUM、ROC 族等）：非有限值按契约向下游传播（结果为 null）。
* **K 线上下文指标**（ATR、AD、ADX 等）：输入为 K 线数据本身，无缺失概念。

除零、零方差等未定义金融状态一律输出 null，不会用 0.0 或 inf 顶替：0.0 与真实零值不可区分，inf 会污染后续窗口聚合。

参数定义域（n 与窗口）
----------------------

* **n = 0 表示扩展窗口**（从进入有效区的第一根开始累计），是 MA、SMA、STDEV、STDP、VAR、VARP、CORR、COV、BETA、ROC 族、MDD/MRR 等约 25 个指标的有意语义，不是非法参数。**该语义只适用于静态参数**：逐 bar 的动态参数给出的是窗口长度，0（以及小于最小窗口的值）表示没有有效窗口，对应 bar 结果为 null。
* **最小窗口由数学决定**：均值类（MA/EMA/WMA/SMA）为 1；样本方差/标准差、相关系数、协方差与 Beta 为 2（样本口径分母为 n-1）；偏度为 3；峰度为 4。
* **n 小于最小窗口时**：传入静态参数（如 `STDEV(x, 1)`）直接报错；传入逐 bar 的动态参数（如 `STDEV(x, CVAL(x, 1))`）不做参数校验，该 bar 没有有效值（结果为 null）。
* **例外**：少数指标的 `n` 不是窗口长度（如 `FILTER` 的 `n` 为屏蔽根数），其静态 `n = 0` 语义见各自函数文档；动态参数下 0 同样不视为有效窗口。


.. py:function:: ABS([data])

    求绝对值

    :param Indicator data: 输入数据
    :rtype: Indicator


.. py:function:: ACOS([data])

    反余弦值

    输入绝对值大于 1 时返回 null

    :param Indicator data: 输入数据
    :rtype: Indicator


.. py:function:: AD(kdata)

   累积/派发线，由成交金额（单位：万元）累加，结果同为万元。

   High-Low 非有限（NaN 或 ±Inf）的K线跳过，累加器不会因单根坏K线被永久污染。

   :param KData kdata: k线数据
   :rtype: Indicator


.. py:function:: ADJ_FACTOR([kdata])

    计算复权因子指标

    基于股票的权息数据（送股、配股、转增、现金分红等）计算后复权因子序列。
    复权因子表示如果上市时持有1股，经过所有送股、配股、转增后，现在持有多少股。
    采用累乘方式计算，确保价格、成交量和成交金额的复权处理一致性。

    该指标需要设置 KData 上下文才能正常工作，通过 setContext() 方法设置。

    :param KData kdata: 可选，直接传入K线数据作为上下文
    :rtype: Indicator

    .. warning::
       **重要限制**：

       - **周期限制**：仅适用于日线周期。周线、月线等非日线周期存在对齐问题，结果可能不准确
       - **依赖因子管理**：需要配合因子管理系统的因子值存储使用，每日调用 update_all_factors_values() 更新保存因子值以保证准确性
       - **与 RECOVER_EQUAL_BACKWARD 的关系**：因子锚定于固定基准（股票除权除息数据起点），同一日期恒得同一因子值，复权结果与 RECOVER_EQUAL_BACKWARD 一致
       - **计算起点**：因子自固定基准（股票除权除息数据起点）开始累计，而非从当前查询的K线数据起始点开始计算

    **使用示例**::

        # 获取某只股票的复权因子
        stock = sm.getStock("sh000001")
        kdata = stock.getKData(Query(-100))
        adj_factor = ADJ_FACTOR()
        adj_factor.setContext(kdata)

        # 或者直接传入K线数据
        adj_factor = ADJ_FACTOR(kdata)

    **相关指标**：

    * :py:func:`ADJ_OPEN` - 复权开盘价
    * :py:func:`ADJ_HIGH` - 复权最高价
    * :py:func:`ADJ_LOW` - 复权最低价
    * :py:func:`ADJ_CLOSE` - 复权收盘价
    * :py:func:`ADJ_VOL` - 复权成交量
    * :py:func:`RECOVER_EQUAL_BACKWARD` - 等比后复权


.. py:function:: ADJ_OPEN()

    计算复权开盘价指标

    将开盘价按复权因子进行后复权处理，得到复权后的开盘价序列。
    计算公式：ADJ_OPEN = ADJ_FACTOR * OPEN

    :rtype: Indicator

    .. warning::
       **重要限制**：

       - **周期限制**：仅适用于日线周期。周线、月线等非日线周期存在对齐问题，结果可能不准确
       - **依赖因子管理**：需要配合因子管理系统的因子值存储使用，每日调用 update_all_factors_values() 更新保存因子值以保证准确性
       - **与 RECOVER_EQUAL_BACKWARD 的关系**：因子锚定于固定基准（股票除权除息数据起点），同一日期恒得同一因子值，复权结果与 RECOVER_EQUAL_BACKWARD 一致
       - **计算起点**：因子自固定基准（股票除权除息数据起点）开始累计，而非从当前查询的K线数据起始点开始计算

    **相关指标**：

    * :py:func:`ADJ_FACTOR` - 复权因子
    * :py:func:`RECOVER_EQUAL_BACKWARD` - 等比后复权


.. py:function:: ADJ_HIGH()

    计算复权最高价指标

    将最高价按复权因子进行后复权处理，得到复权后的最高价序列。
    计算公式：ADJ_HIGH = ADJ_FACTOR * HIGH

    :rtype: Indicator

    .. warning::
       **重要限制**：

       - **周期限制**：仅适用于日线周期。周线、月线等非日线周期存在对齐问题，结果可能不准确
       - **依赖因子管理**：需要配合因子管理系统的因子值存储使用，每日调用 update_all_factors_values() 更新保存因子值以保证准确性
       - **与 RECOVER_EQUAL_BACKWARD 的关系**：因子锚定于固定基准（股票除权除息数据起点），同一日期恒得同一因子值，复权结果与 RECOVER_EQUAL_BACKWARD 一致
       - **计算起点**：因子自固定基准（股票除权除息数据起点）开始累计，而非从当前查询的K线数据起始点开始计算

    **相关指标**：

    * :py:func:`ADJ_FACTOR` - 复权因子
    * :py:func:`RECOVER_EQUAL_BACKWARD` - 等比后复权


.. py:function:: ADJ_LOW()

    计算复权最低价指标

    将最低价按复权因子进行后复权处理，得到复权后的最低价序列。
    计算公式：ADJ_LOW = ADJ_FACTOR * LOW

    :rtype: Indicator

    .. warning::
       **重要限制**：

       - **周期限制**：仅适用于日线周期。周线、月线等非日线周期存在对齐问题，结果可能不准确
       - **依赖因子管理**：需要配合因子管理系统的因子值存储使用，每日调用 update_all_factors_values() 更新保存因子值以保证准确性
       - **与 RECOVER_EQUAL_BACKWARD 的关系**：因子锚定于固定基准（股票除权除息数据起点），同一日期恒得同一因子值，复权结果与 RECOVER_EQUAL_BACKWARD 一致
       - **计算起点**：因子自固定基准（股票除权除息数据起点）开始累计，而非从当前查询的K线数据起始点开始计算

    **相关指标**：

    * :py:func:`ADJ_FACTOR` - 复权因子
    * :py:func:`RECOVER_EQUAL_BACKWARD` - 等比后复权


.. py:function:: ADJ_CLOSE()

    计算复权收盘价指标

    将收盘价按复权因子进行后复权处理，得到复权后的收盘价序列。
    计算公式：ADJ_CLOSE = ADJ_FACTOR * CLOSE

    :rtype: Indicator

    .. warning::
       **重要限制**：

       - **周期限制**：仅适用于日线周期。周线、月线等非日线周期存在对齐问题，结果可能不准确
       - **依赖因子管理**：需要配合因子管理系统的因子值存储使用，每日调用 update_all_factors_values() 更新保存因子值以保证准确性
       - **与 RECOVER_EQUAL_BACKWARD 的关系**：因子锚定于固定基准（股票除权除息数据起点），同一日期恒得同一因子值，复权结果与 RECOVER_EQUAL_BACKWARD 一致
       - **计算起点**：因子自固定基准（股票除权除息数据起点）开始累计，而非从当前查询的K线数据起始点开始计算

    **相关指标**：

    * :py:func:`ADJ_FACTOR` - 复权因子
    * :py:func:`RECOVER_EQUAL_BACKWARD` - 等比后复权


.. py:function:: ADJ_VOL()

    计算复权成交量指标

    将成交量除以与复权价格相同的因子，得到复权后的成交量序列。
    计算公式：ADJ_VOL = VOL / ADJ_FACTOR

    注意：量的方向与价格相反（因子取倒数），因此复权价 × 复权量保持原始成交额不变。
    这是因子管理体系下的量口径，与“仅按股本比例（送转配）调整量”的口径不同（现金分红改变价格但不改变股数）。
    K 线复权（Query 的复权类型）只调整价格、量与额保持原始值（与 Wind / 聚宽等主流数据源一致），需要与复权价配套的成交量时使用本指标。

    :rtype: Indicator

    .. warning::
       **重要限制**：

       - **周期限制**：仅适用于日线周期。周线、月线等非日线周期存在对齐问题，结果可能不准确
       - **依赖因子管理**：需要配合因子管理系统的因子值存储使用，每日调用 update_all_factors_values() 更新保存因子值以保证准确性
       - **与 RECOVER_EQUAL_BACKWARD 的关系**：因子锚定于固定基准（股票除权除息数据起点），同一日期恒得同一因子值；复权价与 RECOVER_EQUAL_BACKWARD 的价格一致，而复权 K 线数据的量保持原始值（复权只作用于价格）
       - **计算起点**：因子自固定基准（股票除权除息数据起点）开始累计，而非从当前查询的K线数据起始点开始计算

       **相关指标**：

       * :py:func:`ADJ_FACTOR` - 复权因子
       * :py:func:`RECOVER_EQUAL_BACKWARD` - 等比后复权


       .. py:function:: ADVANCE([query=Query(-100), market='SH', stk_type='constant.STOCKTYPE_A'])

    上涨家数。当存在指定上下文且 ignore_context 为 false 时，将忽略 query, market, stk_type 参数。

    :param Query query: 查询条件
    :param str market: 所属市场，等于 "" 时，获取所有市场
    :param int stk_type: 证券类型, 大于 constant.STOCKTYPE_TMP 时，获取所有类型证券
    :param bool ignore_context: 是否忽略上下文。忽略时，强制使用 query, market, stk_type 参数。
    :rtype: Indicator

.. py:function:: AGG_COUNT

    聚合函数: 非空值计数, 可参考 :func:`AGG_STD`

.. py:function:: AGG_MAD

    聚合函数: 平均绝对偏差, 可参考 :func:`AGG_STD`

.. py:function:: AGG_MAX

    聚合函数: 最大值, 可参考 :func:`AGG_STD`

.. py:function:: AGG_MEAN

    聚合函数: 平均值, 可参考 :func:`AGG_STD`

.. py:function:: AGG_MEDIAN

    聚合函数: 中位数, 可参考 :func:`AGG_STD`

.. py:function:: AGG_MIN

    聚合函数: 最小值, 可参考 :func:`AGG_STD`

.. py:function:: AGG_PROD

    聚合函数: 乘积, 可参考 :func:`AGG_STD`

.. py:function:: AGG_SAMPLE(ind[, time="9:35", ktype=Query.MIN, fill_null=False, unit=1])

    时间采样聚合指标，在指定时间点对指标数据进行采样。

    如果找不到精确匹配的时间，会选择最接近目标时间之前的有效数据。

    :param Indicator ind: 输入指标
    :param str time: 指定采样时间，格式为 HH:MM，默认为 "9:35"
    :param KQuery.KType ktype: 聚合的K线周期
    :param bool fill_null: 是否填充缺失值
    :param int unit: 聚合周期单位
    :return: 指标数据
    :rtype: Indicator

.. py:function:: AGG_SAMPLE_MAX(ind[, start_time="9:30", last_time="10:00", ktype=Query.MIN, fill_null=False, unit=1])

    时间段最大值聚合指标，在指定时间段 [start_time, last_time] 内统计指标数据的最大值。

    包含 start_time 和 last_time 本身。

    :param Indicator ind: 输入指标
    :param str start_time: 时间段开始时间，格式为 HH:MM，默认为 "9:30"
    :param str last_time: 时间段结束时间，格式为 HH:MM，默认为 "10:00"
    :param KQuery.KType ktype: 聚合的K线周期
    :param bool fill_null: 是否填充缺失值
    :param int unit: 聚合周期单位
    :return: 指标数据
    :rtype: Indicator

.. py:function:: AGG_SAMPLE_MIN(ind[, start_time="9:30", last_time="10:00", ktype=Query.MIN, fill_null=False, unit=1])

    时间段最小值聚合指标，在指定时间段 [start_time, last_time] 内统计指标数据的最小值。

    包含 start_time 和 last_time 本身。

    :param Indicator ind: 输入指标
    :param str start_time: 时间段开始时间，格式为 HH:MM，默认为 "9:30"
    :param str last_time: 时间段结束时间，格式为 HH:MM，默认为 "10:00"
    :param KQuery.KType ktype: 聚合的K线周期
    :param bool fill_null: 是否填充缺失值
    :param int unit: 聚合周期单位
    :return: 指标数据
    :rtype: Indicator

.. py:function:: AGG_SAMPLE_MEAN(ind[, start_time="9:30", last_time="10:00", ktype=Query.MIN, fill_null=False, unit=1])

    时间段平均值聚合指标，在指定时间段 [start_time, last_time] 内统计指标数据的平均值。

    包含 start_time 和 last_time 本身。

    :param Indicator ind: 输入指标
    :param str start_time: 时间段开始时间，格式为 HH:MM，默认为 "9:30"
    :param str last_time: 时间段结束时间，格式为 HH:MM，默认为 "10:00"
    :param KQuery.KType ktype: 聚合的K线周期
    :param bool fill_null: 是否填充缺失值
    :param int unit: 聚合周期单位
    :return: 指标数据
    :rtype: Indicator

.. py:function:: AGG_QUANTILE(ind[, ktype=Query.MIN, fill_null=False, unit=1, quantile=0.75])

    聚合其他K线周期分位数, 可参考 AGG_STD 帮助

    :param Indicator ind: 指标数据
    :param KQuery.KType ktype: 聚合的K线周期
    :param bool fill_null: 是否填充缺失值
    :param int unit: 聚合周期单位 (上下文K线分组单位, 使用日线计算分钟线聚合时, unit=2代表聚合2天的分钟线)
    :param float quantile: 分位数 (0, 1) 之间
    :return: 指标数据
    :rtype: Indicator

.. py:function:: AGG_STD(ind[, ktype=Query.MIN, fill_null=False, unit=1, ddof=1])

    聚合其他K线周期的标准差, 如计算日线时聚合分钟线收盘价的标准差
    无效值（NaN 与 ±Inf）一律视为缺失：聚合/累积计算会跳过这些点；当无有效数据可计算时结果为 Null（而非 0.0 或 Inf）。

        >>> kdata = get_kdata('sh600000', Query(Datetime(20250101), ktype=Query.DAY))
        >>> ind = AGG_STD(CLOSE(), ktype=Query.MIN, fill_null=False, unit=1, ddof=1)
        >>> ind(k)

    :param Indicator ind: 指标数据
    :param KQuery.KType ktype: 聚合的K线周期
    :param bool fill_null: 是否填充缺失值
    :param int unit: 聚合周期单位 (滚动聚合单位, 使用日线计算分钟线聚合时, unit=2代表聚合2天的分钟线)
    :param int ddof: 自由度(1: 样本标准差, 0: 总体标准差)
    :return: 指标数据
    :rtype: Indicator

.. py:function:: AGG_VAR

    聚合函数: 方差, 可参考 :func:`AGG_STD`


.. py:function:: AGG_VWAP([ktype=Query.MIN, fill_null=False, unit=1])

    聚合其他K线成交量加权平均价格(Volume Weighted Average Price)
    VWAP 是成交量加权的平均价格，计算方式是将每一分钟（或单位时间）的成交量乘以该分钟的成交价格，然后对所有乘积求和，最后除以总成交量。

    :param KQuery.KType ktype: 聚合的K线周期
    :param bool fill_null: 是否填充缺失值
    :param int unit: 聚合周期单位 (上下文K线分组单位, 使用日线计算分钟线聚合时, unit=2代表聚合2天的分钟线)
    :return: 指标数据
    :rtype: Indicator


.. py:function:: AGG_FUNC(ind, agg_func[, ktype=Query.MIN, fill_null=False, unit=1]

    使用自定函数聚合其他K线周期的指标。

    示例, 计算日线时聚合分钟线收盘价的和:

      >>> kdata = get_kdata('sh600000', Query(Datetime(20250101), ktype=Query.DAY))
      >>> ind = AGG_FUNC(CLOSE(), lambda ds, x: np.sum(x))
      >>> ind(k)

    :param Indicator ind: 待计算指标
    :param callable agg_func: 自定义聚合函数，输入参数为 arg1: datetime list, arg2: numpy array, 返回针对list的聚合结果, 注意是单个值
    :param KQuery.KType ktype: 聚合的K线周期
    :param bool fill_null: 是否填充缺失值
    :param int unit: 聚合周期单位 (上下文K线分组单位, 使用日线计算分钟线聚合时, unit=2代表聚合2天的分钟线)
    :return: 聚合结果
    :rtype: Indicator


.. py:function:: ALIGN(data, ref[, fill_null=True])

    按指定的参考日期对齐

    :param Indicator data: 输入数据
    :param DatetimeList|Indicator|KData ref: 指定做为日期参考的 DatetimeList、Indicator 或 KData
    :param bool fill_null: 缺失数据使用 nan 填充; 否则使用小于对应日期且最接近对应日期的数据
    :retype: Indicator

.. py:function:: AMA([data, n=10, fast_n=2, slow_n=30])

    佩里.J 考夫曼（Perry J.Kaufman）自适应移动平均 [BOOK1]_

    NaN 口径：若 src 为非有限值（NaN 或 ±Inf），AMA/ER 保持上一根输出；前导非有限值使 AMA 保持未播种，直到首个完全有限的窗口。滚动 vol 的累加对无效差分对称地填 0，污染不随窗口滑出而持久。

    :param Indicator data: 输入数据
    :param int n: 计算均值的周期窗口，必须为大于2的整数
    :param int fast_n: 对应快速周期N
    :param int slow_n: 对应慢速EMA线的N值
    :rtype: Indicator

    * result(0): AMA
    * result(1): ER


.. py:function:: AMO([data])

    获取成交金额，包装KData的成交金额成Indicator

    :param data: 输入数据（KData 或 Indicator）
    :rtype: Indicator


.. py:function:: ASIN([data])

    反正弦值

    输入绝对值大于 1 时返回 null

    :param Indicator data: 输入数据
    :rtype: Indicator


.. py:function:: ATAN([data])

    反正切值

    :param Indicator data: 输入数据
    :rtype: Indicator


.. py:function:: ATR([kdata, n=14])

    平均真实波幅(Average True Range), 真实波动幅度 TR 的简单移动均值

    口径说明：对 TR 取简单移动平均（通达信/同花顺口径），与 TA-Lib / Wilder 的递归平滑
    `ATR = (prev*(n-1)+TR)/n` 数值不同；需要 Wilder 口径时可用 `SMA(TR(kdata), n, 1)` 表达。

    :param KData kdata: 待计算的源数据
    :param int n: 计算均值的周期窗口（>=1）
    :rtype: Indicator


.. py:function:: ADX([kdata, n=14])

    平均趋向指数(Average Directional Index)

    ADX属于趋势强度指标，不分辨涨跌方向，只判断有没有趋势。采用威尔德（Wilder）原始公式。

    :param KData kdata: 待计算的源数据
    :param int n: 计算周期，默认14，必须为大于1的整数
    :rtype: Indicator

    * result(0): ADX本身（趋势强度，值域0~100）
    * result(1): +DI（上升动向线，多头力量）
    * result(2): -DI（下降动向线，空头力量）

    判断标准：

    - ADX >= 25：存在清晰单边趋势（上涨/下跌都行）
    - ADX < 25：无趋势，箱体震荡
    - ADX数值越大，趋势越猛

    **计算原理**：

    1. **真实波幅（TR）**：TR = max(HIGH-LOW, abs(HIGH-REF(CLOSE,1)), abs(LOW-REF(CLOSE,1)))
    2. **动向波动（+DM/-DM）**：+DM = HIGH - REF(HIGH,1)（若>0且大于-DM）；-DM = REF(LOW,1) - LOW（若>0且大于+DM）
    3. **Wilder平滑**：初始为N周期简单平均，后续使用递归公式 S_t = S_{t-1} * (N-1)/N + X_t/N
    4. **动向指数（±DI）**：+DI = 100 * (+DM平滑值) / TR平滑值；-DI = 100 * (-DM平滑值) / TR平滑值
    5. **动向指数（DX）**：DX = 100 * abs(+DI - (-DI)) / (+DI + (-DI))
    6. **平均动向指数（ADX）**：对DX进行Wilder平滑

    **使用示例**::

        # 获取K线数据
        kdata = get_kdata('sh000001', Query(-200))

        # 计算ADX指标
        adx = ADX(kdata, 14)

        # 获取ADX值（索引0）、+DI值（索引1）、-DI值（索引2）
        adx_value = adx.get(-1, 0)
        pdi_value = adx.get(-1, 1)
        mdi_value = adx.get(-1, 2)


.. py:function:: ADX2([kdata, n=14])

    平均趋向指数(ADX2) - 使用EMA平滑方式

    ADX2属于趋势强度指标，不分辨涨跌方向，只判断有没有趋势。
    与ADX的区别在于使用EMA（指数移动平均）而非Wilder平滑，对趋势变化更敏感。

    :param KData kdata: 待计算的源数据
    :param int n: 计算周期，默认14，必须为大于1的整数
    :rtype: Indicator

    * result(0): ADX2本身（趋势强度，值域0~100）
    * result(1): +DI（上升动向线，多头力量）
    * result(2): -DI（下降动向线，空头力量）

    判断标准：

    - ADX2 >= 25：存在清晰单边趋势（上涨/下跌都行）
    - ADX2 < 25：无趋势，箱体震荡
    - ADX2数值越大，趋势越猛

    **与ADX的区别**：

    - **ADX**：使用Wilder平滑（平滑系数=1/N），响应较慢但更稳定
    - **ADX2**：使用EMA平滑（平滑系数=2/(N+1)），对趋势变化更敏感

    **使用示例**::

        # 获取K线数据
        kdata = get_kdata('sh000001', Query(-200))

        # 计算ADX2指标
        adx2 = ADX2(kdata, 14)

        # 获取ADX2值（索引0）、+DI值（索引1）、-DI值（索引2）
        adx2_value = adx2.get(-1, 0)
        pdi_value = adx2.get(-1, 1)
        mdi_value = adx2.get(-1, 2)


.. py:function:: AVEDEV(data[, n=22])

    平均绝对偏差，求X的N日平均绝对偏差

    :param Indicator data: 输入数据
    :param int|Indicator n: 时间窗口
    :rtype: Indicator


.. py:function:: BACKSET([data, n=2])

    向前赋值将当前位置到若干周期前的数据设为1。

    用法：BACKSET(X,N),X非0,则将当前位置到N周期前的数值设为1。

    例如：BACKSET(CLOSE>OPEN,2)若收阳则将该周期及前一周期数值设为1,否则为0

    :param Indicator data: 输入数据
    :param int n|Indicator|IndParam: N周期
    :rtype: Indicator


.. py:function:: BARSCOUNT([data])

    有效值周期数, 求总的周期数。

    用法：BARSCOUNT(X)第一个有效数据到当前的天数。

    例如：BARSCOUNT(CLOSE)对于日线数据取得上市以来总交易日数，对于1分钟线取得当日交易分钟数。

    :param Indicator data: 输入数据
    :rtype: Indicator


.. py:function:: BARSLAST([data])

    上一次条件成立位置 上一次条件成立到当前的周期数。

    用法：BARSLAST(X): 上一次 X 不为 0 到现在的天数。

    例如：BARSLAST(CLOSE/REF(CLOSE,1)>=1.1) 表示上一个涨停板到当前的周期数

    :param Indicator data: 输入数据
    :rtype: Indicator


.. py:function:: BARSLASTS([data|val,] n)

    第N次条件成立位置到当前的周期数。

    用法：BARSLASTS(X, N): 第N次 X 不为 0 到现在的天数。

    例如：BARSLASTS(CLOSE/REF(CLOSE,1)>=1.1, 2) 表示第2个涨停板到当前的周期数。

    注意：当N=1时，BARSLASTS(X, 1) 等价于 BARSLAST(X)。

    支持动态参数，n 可以是整数、Indicator 或 IndParam。

    使用示例::

        # 静态参数
        result = BARSLASTS(cond, 2)

        # 动态参数 - 使用 CVAL
        result = BARSLASTS(cond, CVAL(cond, 2))

        # 动态参数 - 使用 IndParam
        result = BARSLASTS(cond, IndParam(n_indicator))

        # 动态参数 - 直接使用 Indicator
        result = BARSLASTS(cond, n_indicator)

    :param Indicator data: 输入数据（可选）
    :param float val: 输入值（可选，与data二选一）
    :param int|Indicator|IndParam n: 第N次条件成立，支持动态参数
    :rtype: Indicator


.. py:function:: BARSLASTCOUNT([data])

    统计连续满足条件的周期数

    用法：ARSLASTCOUNT(X)，其中X为条件表达式。

    例如：BARSLASTCOUNT(CLOSE>OPEN)表示统计连续收阳的周期数

    :param Indicator data: 输入数据
    :rtype: Indicator


.. py:function:: BARSSINCE([data])

    第一个条件成立位置到当前的周期数。

    用法：BARSSINCE(X):第一次X不为0到现在的天数。

    例如：BARSSINCE(HIGH>10)表示股价超过10元时到当前的周期数

    :param Indicator data: 输入数据
    :rtype: Indicator


.. py:function:: BETA(ind, ref_ind[, n=10, fill_null=True])

    计算 Beta 系数，如衡量资产收益与市场收益之间的敏感性。

    计算公式：Beta = Cov(stock_return, market_return) / Var(market_return)

    .. note:: BETA本身不会对输入数据进行收益率转换(pct_change)处理，
              输入的指标应为已经计算好的收益率数据。

    非有限值（NaN 或 ±Inf）导致方差/协方差非有限时，输出为 Null。

    :param Indicator ind: 输入指标，如股票收益率指标
    :param Indicator ref_ind: 对照指标，如市场收益率指标
    :param int n: 滚动窗口大小（>=2），默认10。为0时使用扩展窗口：dst[i] 取 [discard(), i] 上的 beta，discard 置为 1，首根为 nan
    :param bool fill_null: 日期对齐时，缺失日期是否填充nan值，默认true
    :rtype: Indicator

    **使用示例**::

        # 计算股票相对于市场的Beta系数
        stock_return = ROC(CLOSE(), 1)
        market_return = ROC(INDEXC(), 1)
        beta = BETA(stock_return, market_return, 60)


.. py:function:: BETWEEN(a, b, c)

    介于(介于两个数之间)

    用法：BETWEEN(A,B,C)表示A处于B和C之间时返回1，否则返回0

    例如：BETWEEN(CLOSE,MA(CLOSE,10),MA(CLOSE,5))表示收盘价介于5日均线和10日均线之间

    :param Indicator a: A
    :param Indicator b: B
    :param Indicator c: C
    :rtype: Indicator


.. py:function:: BLOCKSETNUM(block, query)

    横向统计（返回板块股个数）, 两种调用方式:

        BLOCKSET(block, query)

        BLOCKSET(stks, query)

    :param Block block | sequence stks: 待统计的板块 或 stock list
    :param Query query: 统计范围


.. py:function:: CLOSE([data])

    获取收盘价，包装KData的收盘价成Indicator

    :param data: 输入数据（KData 或 Indicator）
    :rtype: Indicator


.. py:function:: CAPITAL(kdata)

   获取流通盘（单位：万股），同 LIUTONGPAN

   :param KData kdata: k线数据
   :rtype: Indicator


.. py:function:: CEIL([data])

    同  :py:func:`CEILING`


.. py:function:: CEILING([data])

    向上舍入(向数值增大方向舍入)取整

    用法：CEILING(A)返回沿A数值增大方向最接近的整数

    例如：CEILING(12.3)求得13；CEILING(-3.5)求得-3

    :param data: 输入数据
    :rtype: Indicator


.. py:function:: CYCLE(kdata, [adjust_cycle=1], [adjust_mode='query'], [delay_to_trading_day=True])

    PF调仓周期指标，主要用于PF调仓日验证，及作为SG

    :param KData kdata: K线数据
    :param int adjust_cycle: 调整周期
    :param string adjust_mode: 调整方式
    :param bool delay_to_trading_day: 调整周期是否延至交易日
    :rtype: Indicator


.. py:function:: CONTEXT([ind, fill_null=False, use_self_ktype=False, use_self_recover_type=False])

    独立上下文。使用 ind 自带的上下文。当指定新的上下文时，不会改变已有的上下文。
    例如：ind = CLOSE(k1), 当指定新的上下文 ind = ind(k2) 时，使用的是 k2 的收盘价。如想仍使用 k1 收盘价，
    则需使用 ind = CONTEXT(CLOSE(k1)), 此时 ind(k2) 将仍旧使用 k1 的收盘价。

    :param Indicator ind: 指标对象
    :param bool fill_null: 日期对齐时，缺失日期对应填充空值，否则使用前值填充。
    :param bool use_self_ktype: 公式计算时使用自身独立上下文中的KTYPE
    :param bool use_self_recover_type: 公式计算时使用自身独立上下文中的RECOVER_TYPE
    :rtype: Indicator

.. py:function:: CONTEXT_K(ind)

    获取指标上下文。Indicator::getContext()方法获取的是当前的上下文，但对于 CONTEXT 独立上下文指标无法获取其指定的独立上下文，需用此方法获取

    :param Indicator ind: 指标对象
    :rtype: KData

.. py:function:: CORR(ind1, ind2, n)

    计算 ind1 和 ind2 的样本相关系数与协方差。返回中存在两个结果，第一个为相关系数，第二个为协方差。

    非有限值（NaN 或 ±Inf）导致方差/协方差非有限时，result(0)（相关系数）为 Null；result(1)（协方差）仍走原始算术。

    :param Indicator ind1: 指标1
    :param Indicator ind2: 指标2
    :param int n: 按指定 n 的长度计算两个 ind 直接数据相关系数。n>=2；为 0 时使用扩展窗口：dst[i] 取 [discard(), i] 上的相关系数与协方差，discard 置为 1，首根为 nan。
    :rtype: Indicator

.. py:function:: COV(ind1, ind2[, n=10, fill_null=True])

    计算 ind1 和 ind2 的样本协方差。

    :param Indicator ind1: 指标1
    :param Indicator ind2: 指标2
    :param int n: 滚动窗口大小（>=2），默认10。为0时使用扩展窗口：dst[i] 取 [discard(), i] 上的样本协方差，discard 置为 1，首根为 nan。
    :param bool fill_null: 日期对齐时，缺失日期是否填充nan值，默认true
    :rtype: Indicator


.. py:function:: COS([data])

    余弦值

    :param Indicator data: 输入数据
    :rtype: Indicator


.. py:function:: COST(k[, x=10.0])

    成本分布

    用法：COST(k, X) 表示X%获利盘的价格是多少

    例如：COST(k, 10),表示10%获利盘的价格是多少，即有10%的持仓量在该价格以下，其余90%在该价格以上，为套牢盘 该函数仅对日线分析周期有效

    transCount 单位随查询 ktype 自动归一化：日线及以上为「手」（x 100），以下为「股」；DMA 式累加衰减依赖周期，仍建议在日线上使用。

    :param KData k: 关联的K线数据
    :param float x: x%获利价格, 0~100
    :rtype: Indicator


.. py:function:: CODELIKE([data,] pattern)

    证券代码模式匹配

    返回当前上下文中的证券代码是否匹配指定的模式。支持通配符匹配：

    - ``*`` ：匹配任意长度的任意字符序列（包括空序列）
    - ``?`` ：匹配单个任意字符

    返回值：匹配成功返回 1.0，否则返回 0.0。所有周期的返回值相同。

    使用示例::

        # 匹配以"600"开头的股票代码
        kdata = get_kdata('sh600000', Query(-10))
        result = CODELIKE(kdata, "600*")

        # 匹配6位数字的股票代码
        result = CODELIKE(kdata, "??????")

        # 匹配以"000"开头且以"1"结尾的代码
        result = CODELIKE(kdata, "000*1")

        # 精确匹配特定代码
        result = CODELIKE(kdata, "600000")

    :param KData data: K线数据（可选，当存在上下文时可省略）
    :param str pattern: 匹配模式，支持通配符 * 和 ?
    :return: 匹配结果指标，所有周期值相同（1.0 或 0.0）
    :rtype: Indicator


.. py:function:: COUNT([data, n=20])

    统计满足条件的周期数。

    用法：COUNT(X,N),统计N周期中满足X条件的周期数,若N=0则从第一个有效值开始。

    例如：COUNT(CLOSE>OPEN,20)表示统计20周期内收阳的周期数

    :param Indicator data: 条件
    :param int|Indicator|IndParam n: 周期
    :rtype: Indicator


.. py:function:: CROSS(x, y)

    交叉函数

    :param x: 变量或常量，判断交叉的第一条线
    :param y: 变量或常量，判断交叉的第二条线
    :rtype: Indicator


.. py:function:: CVAL([data, value=0.0, discard=0])

    data 为 Indicator 实例，创建和 data 等长的常量指标，其值和为value，抛弃长度discard和data一样

    :param Indicator data: Indicator实例
    :param float value: 常数值
    :param int discard: 抛弃数量
    :rtype: Indicator


.. py:function:: DATE([data])

    取得该周期从1900以来的年月日。用法: DATE 例如函数返回1000101，表示2000年1月1日。

    .. note::

        作为非叶子节点使用时，日期取自输入指标；叶子用法下取自绑定的上下文 KData

    :param data: 输入数据 KData
    :rtype: Indicator


.. py:function:: DAY([data])

    取得该周期的日期。用法: DAY 函数返回有效值范围为(1-31)。

    .. note::

        作为非叶子节点使用时，日期取自输入指标；叶子用法下取自绑定的上下文 KData

    :param data: 输入数据 KData
    :rtype: Indicator


.. py:function:: DECLINE([query=Query(-100), market='SH', stk_type='constant.STOCKTYPE_A'])

    下跌家数。当存在指定上下文且 ignore_context 为 false 时，将忽略 query, market, stk_type 参数。

    :param Query query: 查询条件
    :param str market: 所属市场，等于 "" 时，获取所有市场
    :param int stk_type: 证券类型, 大于 constant.STOCKTYPE_TMP 时，获取所有类型证券
    :param bool ignore_context: 是否忽略上下文。忽略时，强制使用 query, market, stk_type 参数。
    :rtype: Indicator


.. py:function:: DEVSQ([data, n=10])

    数据偏差平方和，求X的N日数据偏差平方和

    :param Indicator data: 输入数据
    :param int|Indicator|IndParam n: 时间窗口
    :rtype: Indicator


.. py:function:: DIFF([data, n=1])

    差分指标，即data[i] - data[i-n]

    :param Indicator data: 输入数据
    :param int n: 差分周期，默认1
    :rtype: Indicator


.. py:function:: DISCARD(data, discard)

    以指标公式的方式设置指标结果的丢弃数据量。

    :param Indicator data: 指标
    :param int discard: 丢弃数据量
    :rtype: Indicator


.. py:function:: DMA(ind, a)

    动态移动平均

    用法：DMA(X,A),求X的动态移动平均。

    算法：若Y=DMA(X,A) 则 Y=A*X+(1-A)*Y',其中Y'表示上一周期Y值。

    例如：DMA(CLOSE,VOL/CAPITAL)表示求以换手率作平滑因子的平均价

    NaN 口径：若 x[i] 或 a[i] 为非有限值（NaN 或 ±Inf），y[i] 保持 y[i-1]，不污染尾部。

    :param Indicator ind: 输入数据
    :param Indicator a: 动态系数
    :rtype: Indicator


.. py:function:: DROPNA([data])

    删除 nan 值

    注意：某一结果在某行为 nan 时，整行被删除，各结果保留相同的行。

    :param Indicator data: 输入数据
    :rtype: Indicator


.. py:function:: DOWNNDAY(data[, n=3])

    连跌周期数, DOWNNDAY(CLOSE,M)表示连涨M个周期

    :param Indicator data: 输入数据
    :param int|Indicator|IndParam n: 时间窗口
    :rtype: Indicator


.. py:function:: EMA([data, n=22])

    指数移动平均线(Exponential Moving Average)

    NaN 口径：若 x[i] 为非有限值（NaN 或 ±Inf），EMA[i] 保持 EMA[i-1]，不会一 NaN/Inf 就污染尾部。

    :param data: 输入数据
    :param int|Indciator|IndParam n: 计算均值的周期窗口，必须为大于0的整数
    :rtype: Indicator


.. py:function:: EVERY([data, n=20])

    一直存在

    用法：EVERY (X,N) 表示条件X在N周期一直存在

    例如：EVERY(CLOSE>OPEN,10) 表示前10日内一直是阳线

    :param data: 输入数据
    :param int|Indicator|IndParam n: 计算均值的周期窗口，必须为大于0的整数
    :rtype: Indicator


.. py:function:: EXIST([data, n=20])

    存在, EXIST(X,N) 表示条件X在N周期有存在

    :param data: 输入数据
    :param int|Indicator|IndParam n: 计算均值的周期窗口，必须为大于0的整数
    :rtype: Indicator


.. py:function:: EXP([data])

    EXP(X)为e的X次幂

    结果溢出时返回 null

    :param Indicator data: 输入数据
    :rtype: Indicator


.. py:function:: FACTOR(factor)

    因子指标转换

    将Factor对象转换为Indicator，使其可以在指标系统中使用。
    该指标需要设置K线上下文才能进行计算。

    :param Factor factor: 因子对象（与name二选一）
    :param str name: 因子名称（便捷版本，与factor二选一）
    :rtype: Indicator


.. py:function:: FIXED_START_INDEX([ind, start_index=0])

    固定指标计算时使用的查询范围的起始索引

    对某些随时间起点变化的指标（如 AD），固定起始索引确保从股票第一条数据开始计算。

    :param Indicator ind: 输入指标
    :param int start_index: 起始索引位置，默认为 0；为负数时，表示从当前最新的往前移 index 个时间点开始计算
    :rtype: Indicator


.. py:function:: FIXED_START_DATE([ind, start_date=Datetime.min()])

    固定指标计算时使用的查询范围的起始日期

    对某些随时间起点变化的指标（如 AD），固定起始日期确保从指定日期开始计算。

    :param Indicator ind: 输入指标
    :param Datetime start_date: 起始日期，默认为 Datetime.min()
    :rtype: Indicator


.. py:function:: FILTER([data, n=5])

    信号过滤, 过滤连续出现的信号。

    用法：FILTER(X,N): X 满足条件后，删除其后 N 周期内的数据置为 0。

    例如：FILTER(CLOSE>OPEN,5) 查找阳线，5 天内再次出现的阳线不被记录在内。

    :param Indicator data: 输入数据
    :param int|Indicator|IndParam n: 过滤周期
    :rtype: Indicator


.. py:function:: FINANCE([kdata, ix, name])

    获取历史财务信息。（可通过 StockManager.get_history_finance_all_fields 查询相应的历史财务字段信息）

    ix, name 使用时，为二选一。即要不使用 ix，要不就使用 name 进行获取。

    :param KData kdata: K线数据
    :param int ix: 历史财务信息字段索引
    :param int name: 历史财务信息字段名称
    :rtype: Indicator


.. py:function:: FLOOR([data])

    向下舍入(向数值减小方向舍入)取整

    用法：FLOOR(A)返回沿A数值减小方向最接近的整数

    例如：FLOOR(12.3)求得12

    :param data: 输入数据
    :rtype: Indicator

.. py:function:: GROUP_COUNT(ind[, ktype=Query.DAY])

    自定义分组累积计数
    无效值（NaN 与 ±Inf）一律视为缺失：聚合/累积计算会跳过这些点；当无有效数据可计算时结果为 Null（而非 0.0 或 Inf）。

    :param Indicator ind: 待计算指标
    :param KQuery.KType ktype: 分组的K线周期
    :rtype: Indicator

.. py:function:: GROUP_MAX(ind[, ktype=Query.DAY])

    自定义分组累积最大值
    无效值（NaN 与 ±Inf）一律视为缺失：聚合/累积计算会跳过这些点；当无有效数据可计算时结果为 Null（而非 0.0 或 Inf）。

    :param Indicator ind: 待计算指标
    :param KQuery.KType ktype: 分组的K线周期
    :rtype: Indicator

.. py:function:: GROUP_MIN(ind[, ktype=Query.DAY])

    自定义分组累积计录最小值
    无效值（NaN 与 ±Inf）一律视为缺失：聚合/累积计算会跳过这些点；当无有效数据可计算时结果为 Null（而非 0.0 或 Inf）。

    :param Indicator ind: 待计算指标
    :param KQuery.KType ktype: 分组的K线周期
    :rtype: Indicator

.. py:function:: GROUP_PROD(ind[, ktype=Query.DAY])

    自定义分组累积乘积
    无效值（NaN 与 ±Inf）一律视为缺失：聚合/累积计算会跳过这些点；当无有效数据可计算时结果为 Null（而非 0.0 或 Inf）。

    :param Indicator ind: 待计算指标
    :param KQuery.KType ktype: 分组的K线周期
    :rtype: Indicator

.. py:function:: GROUP_SUM(ind[, ktype=Query.DAY])

    自定义分组累积和
    无效值（NaN 与 ±Inf）一律视为缺失：聚合/累积计算会跳过这些点；当无有效数据可计算时结果为 Null（而非 0.0 或 Inf）。

    :param Indicator ind: 待计算指标
    :param KQuery.KType ktype: 分组的K线周期
    :rtype: Indicator

.. py:function:: GROUP_FUNC(ind, group_func[, ktype=Query.DAY])

    自定义分组累积计算指标。

    示例, 计算日线时聚合分钟线收盘价的和:

      >>> kdata = get_kdata('sh600000', Query(Datetime(20250101), ktype=Query.DAY))
      >>> ind = GROUP_FUNC(CLOSE(), lambda dates, data: data/2.0)
      >>> ind(k)

    :param Indicator ind: 待计算指标
    :param callable group_func: 自定义分组累积函数，输入参数为 arg1: datetime list, arg2: numpy array, 返回和输入等长的累积计算结果, 类型同样须为 np.array
    :param KQuery.KType ktype: 分组的K线周期
    :rtype: Indicator


.. py:function:: HHV([data, n=20])

    N日内最高价，N=0则从第一个有效值开始。

    :param Indicator data: 输入数据
    :param int|Indicator|IndParam n: N日时间窗口
    :rtype: Indicator


.. py:function:: HHVBARS([data, n=20])

    上一高点位置 求上一高点到当前的周期数。

    用法：HHVBARS(X,N):求N周期内X最高值到当前周期数N=0表示从第一个有效值开始统计

    例如：HHVBARS(HIGH,0)求得历史新高到到当前的周期数

    注：窗口内存在并列极值时，取距今最近的一个。

    :param Indicator data: 输入数据
    :param int|Indicator|IndParam n: N日时间窗口
    :rtype: Indicator

.. py:function:: HIGH([data])

    获取最高价，包装KData的最高价成Indicator

    :param data: 输入数据（KData 或 Indicator）
    :rtype: Indicator


.. py:function:: HOUR([data])

    取得该周期的小时数。用法：HOUR 函数返回有效值范围为(0-23)，对于日线及更长的分析周期值为0。

    .. note::

        作为非叶子节点使用时，日期取自输入指标；叶子用法下取自绑定的上下文 KData

    :param data: 输入数据 KData
    :rtype: Indicator


.. py:function:: HSL(kdata[, use_amount=False])

    获取换手率(比例，x 100 为百分比)。默认等于 VOL(k) / CAPITAL(k) * 0.01；use_amount 为 True 时改用「成交额 ÷ 流通市值」，即 transAmount / (freeCount * closePrice)。

    transCount 单位随查询 ktype 自动归一化：日线及以上为「手」（x 100），以下为「股」；结果在任何周期下均为一致的换手率。成交额口径下，如上下文 KData 使用复权价，收盘价会自动改用未复权数据（成交额本身不复权）。

    :param KData kdata: k线数据
    :param bool use_amount: 是否使用成交额 ÷ 流通市值计算换手率，默认 False
    :rtype: Indicator

.. py:function:: IC(ind, stks[, n=1, spearman=True, strict=True])

    计算指定因子相对于参考证券的 IC （默认为 RankIC）

    每个交易日，将每只股票的因子值与 n 日收益率汇集为截面，计算其 Spearman（默认）或 Pearson 相关系数。

    截面对齐：每日的配对为「t-n 时刻的因子值 ↔ [t-n, t] 的实现收益」。默认将结果落在索引 t 上（观测完成日），
    因此当前值不依赖未来数据——即“当前 IC”惯例。设置 strict=True 后结果按因子观测日 t-n 重新索引，
    对齐业界标准前视 IC 定义；该模式下末尾 n 位为 NA（其前视收益尚未实现）。

    strict 选择建议：回测中若将 IC 喂给 MF_ICWeight / MF_ICIRWeight 或任何实时决策路径，应保持默认非独立——
    独立 IC[t] 用到 [t, t+n] 的未来收益，在 t 时刻直接使用会引入前视偏差。仅在离线因子研究、或需要与
    学术/业界按因子观测日索引的 IC 数值对齐时，才使用 strict=True。

    :param sequence or Block stks: 证券组合
    :param int n: 时间窗口(对应的 n 日收益率)
    :param bool spearman: 默认使用 spearman 计算相关系数，否则为 pearson
    :param bool strict: 按因子观测日重新索引（前视 IC），末尾 n 位为 NA
    :rtype: Indicator


.. py:function:: TS_IC(ind[, n=30, ic_n=1, spearman=True, strict=False])

    计算指定因子相对其自身标的的时序 IC （默认为 RankIC）

    与截面 IC（在每个交易日于股票维度上对因子与 n 日收益做相关）不同，TS_IC 在时间维度上，将因子序列与该标的自身的 ic_n 日收益序列在长度为 n 的滚动窗口内做相关。每日配对为「t-ic_n 时刻的因子值 ↔ [t-ic_n, t] 的实现收益」，与 IC 惯例一致；收益序列由当前 K 线内部计算（ROCP(CLOSE, ic_n)），因此只需喂入因子。

    spearman=True（默认）先对窗口内的配对求秩再计算相关，并剔除窗口内含非有限值的配对；Pearson 不做剔除，窗口内任一非有限值会传播使该窗口输出 Null。

    strict=True 按因子观测日重新索引结果（左移 ic_n），末尾 ic_n 位为 NA（其前视收益尚未实现）。实时/回测决策路径应保持默认非 strict，以避免前视偏差。

    :param int n: 时序相关的滚动窗口（>= 2）
    :param int ic_n: 与因子配对的收益跨度（对应的 ic_n 日收益率）
    :param bool spearman: 默认使用 spearman 计算相关系数，否则为 pearson
    :param bool strict: 按因子观测日重新索引（前视 IC），末尾 ic_n 位为 NA
    :rtype: Indicator


.. py:function:: ICIR(ind, stks[, n=1, rolling_n=120, spearman=True])

    计算 IC 因子 IR = IC的多周期均值/IC的标准方差

    :param sequence or Block stks: 证券组合
    :param int n: 时间窗口(对应的 n 日收益率)
    :param int rolling_n: 滚动周期
    :param bool spearman: 默认使用 spearman 计算相关系数，否则为 pearson
    :param bool strict: 按因子观测日重新索引 IC（参见 IC 说明）
    :rtype: Indicator


.. py:function:: IR(p, b[, n=100])

    信息比率（Information Ratio，IR）

    公式: (P-B) / TE
    P: 组合收益率
    B: 比较基准收益率
    TE: 投资周期中每天的 p 和 b 之间的标准差
    实际使用时，P 一般为 TM 的资产曲线，B 为沪深 3000 收盘价，如:
    ref_k = sm["sh000300"].get_kdata(query)
    funds = my_tm.get_funds_curve(ref_k.get_datetime.list())
    ir = IR(PRICELIST(funds), ref_k.close, 0)

    如果希望计算因子 IC 的 IR 值，请使用 ICIR 指标

    :param Indicator p:
    :param Indicator b:
    :param int n: 时间窗口（默认100），如果只想使用最后的值，可以使用 0, 或 len(p),len(b) 指定
    :rtype: Indicator


.. py:function:: IF(x, a, b)

    条件函数, 根据条件求不同的值。

    用法：IF(X,A,B)若X不为0则返回A,否则返回B

    例如：IF(CLOSE>OPEN,HIGH,LOW)表示该周期收阳则返回最高值,否则返回最低值

    注意：各操作数必须与上下文等长，否则抛出异常。

    注意：条件值为非有限值（NaN/±Inf）时视为不成立，返回 b。

    :param Indicator x: 条件指标
    :param Indicator a: 待选指标 a
    :param Indicator b: 待选指标 b
    :rtype: Indicator


.. py:function:: INBLOCK(data, category, name)

    当前上下文证券是否在指定的板块中。

    :param KData data: 指定的K线数据(上下文)
    :param string category: 板块类别
    :param string name: 板块名称
    :rtype: Indicator


.. py:function:: INDEXC([kdata])

    返回对应的大盘收盘价,分别是上证指数,深证成指,科创50,创业板指


.. py:function:: INDEXH([kdata])

    返回对应的大盘最高价,分别是上证指数,深证成指,科创50,创业板指


.. py:function:: INDEXL([kdata])

    返回对应的大盘最低价,分别是上证指数,深证成指,科创50,创业板指


.. py:function:: INDEXO([kdata])

    返回对应的大盘开盘价,分别是上证指数,深证成指,科创50,创业板指


.. py:function:: INDEXA([kdata])

    返回对应的大盘成交金额,分别是上证指数,深证成指,科创50,创业板指


.. py:function:: INDEXV([kdata])

    返回对应的大盘成交量,分别是上证指数,深证成指,科创50,创业板指


.. py:function:: INDEXADV([query])

    通达信 880005 大盘上涨家数, 可能无法盘中更新!

    注意: 通达信 880005 以上涨家数为收盘价、下跌家数为开盘价编码。构建公式时即获取 SH880005 数据，需引擎已完成初始化，否则结果为空并输出告警。


.. py:function:: INDEXDEC([query])

    通达信 880005 大盘下跌家数, 可能无法盘中更新!

    注意: 通达信 880005 以下跌家数为开盘价、上涨家数为收盘价编码。构建公式时即获取 SH880005 数据，需引擎已完成初始化，否则结果为空并输出告警。


.. py:function:: INSUM(block, query, ind, mode)

    返回板块各成分该指标相应输出按计算类型得到的计算值.

    注意: INSUM使用模式4/5时相当于RANK功能, 但不适合在MF中使用, 在 MF 中使用时计算量为 N x N 级别, 计算缓慢。如果希望在 MF 中使用，建议直接使用 RANK[捐赠用户] 指标。

    用法:

        INSUM(block, query, ind, mode)

        INSUM(stks, query, ind, mode)

    :param Block block | sequence stks: 指定板块 或 证券列表
    :param Query query: 指定范围
    :param Indicator ind: 指定指标
    :param int mode: 计算类型:0-累加,1-平均数,2-最大值,3-最小值,4-降序排名(指标值最高的排名为1), 5-升序排名(指标值越高排名值越高)
    :rtype: Indicator


.. py:function:: INTPART([data])

    取整(绝对值减小取整，即取得数据的整数部分)

    :param data: 输入数据
    :rtype: Indicator


.. py:function:: ISNA(ind[, ignore_discard=False])

    判断指标是否为 nan 值，若为 nan 值, 则返回1, 否则返回0.

    :param Indicator ind: 指定指标
    :param bool ignore_discard: 忽略指标丢弃数据


.. py:function:: ISLIMITDOWN([kdata])

    判断股票是否跌停指标

    根据不同股票类型判断当日收盘价是否达到跌停板价格：

    - A股普通股票：跌停幅度为10%
    - 北交所股票：跌停幅度为30%
    - 创业板/科创板股票：跌停幅度为20%
    - ST股票跌停幅度为5%，但由于缺乏ST标识的历史日期信息，暂未处理

    跌停判断逻辑：当日收盘价 <= 前一日收盘价 × (1 - 跌停幅度)，其中前一日收盘价取未复权收盘价。

    注意：跌停幅度按各板块现行规则取值，不按历史日期分段——2020-08-24 之前的创业板股票实际为 10%、新股上市初期没有涨跌幅限制，这两种情形仍按现行幅度判定。

    注意：判定使用未复权（NO_RECOVER）收盘价：上下文为复权数据时，指标内部按相同查询自动改取未复权数据，保持与交易所口径一致。

    注意：除权除息日交易所不以上一交易日收盘价计算跌停价，而是先按公式计算除权（息）参考价：［（登记日收盘价 − 现金红利）+ 配股价格 × 流通股份变动比例］÷（1 + 流通股份变动比例），再以该参考价作为当日“前收盘价”计算跌停价。

    :param KData kdata: K线数据
    :rtype: Indicator


.. py:function:: ISLIMITUP([kdata])

    判断股票是否涨停指标

    根据不同股票类型判断当日收盘价是否达到涨停板价格：

    - A股普通股票：涨停幅度为10%
    - 北交所股票：涨停幅度为30%
    - 创业板/科创板股票：涨停幅度为20%
    - ST股票涨停幅度为5%，但由于缺乏ST标识的历史日期信息，暂未处理

    涨停判断逻辑：当日收盘价 >= 前一日收盘价 × (1 + 涨停幅度)，其中前一日收盘价取未复权收盘价。

    注意：涨跌幅幅度按各板块现行规则取值，不按历史日期分段——2020-08-24 之前的创业板股票实际为 10%、新股上市初期没有涨跌幅限制，这两种情形仍按现行幅度判定。

    注意：判定使用未复权（NO_RECOVER）收盘价：上下文为复权数据时，指标内部按相同查询自动改取未复权数据，保持与交易所口径一致。

    注意：除权除息日交易所不以上一交易日收盘价计算涨停价，而是先按公式计算除权（息）参考价：［（登记日收盘价 − 现金红利）+ 配股价格 × 流通股份变动比例］÷（1 + 流通股份变动比例），再以该参考价作为当日“前收盘价”计算涨停价。

    :param KData kdata: K线数据
    :rtype: Indicator


.. py:function:: ISINF(ind)

    判断指标是否为正无穷大 (+inf) 值，若为 +inf 值, 则返回1, 否则返回0。如判断负无穷大, 使用 ISINFA。

    :param Indicator ind: 指定指标
    :rtype: Indicator


.. py:function:: ISINFA(ind)

    判断指标是否为负无穷大 (-inf) 值，若为 -inf 值, 则返回1, 否则返回0。如判断正无穷大, 使用 ISINF。

    :param Indicator ind: 指定指标
    :rtype: Indicator


.. py:function:: JUMPDOWN([ind])

    边缘跳变，从小于等于0.0，跳变到 > 0.0

    :param Indicator ind: 指标
    :rtype: Indicator


.. py:function:: JUMPUP([ind])

    边缘跳变，从大于0.0，跳变到 <= 0.0

    :param Indicator ind: 指标
    :rtype: Indicator


.. py:function:: KALMAN(ind, [q=0.01], [r=0.1])

    Kalman滤波器, 用于平滑指标, 可设置平滑系数q和r, 默认q=0.01, r=0.1

    NaN 口径：若 x[i] 为非有限值（NaN 或 ±Inf），滤波器仅执行预测步（状态保持，不确定性 p 递推 q），不会一 NaN/Inf 就污染尾部。前导非有限值使滤波器保持未播种，直到首个有限观测作为初始状态。

    :param Indicator ind: 指标
    :param float q: 平滑系数（必须 > 0）
    :param float r: 噪声系数（必须 > 0）
    :rtype: Indicator


.. py:function:: KDATA([data])

    包装KData成Indicator，用于其他指标计算

    :param data: KData 或 具有6个返回结果的Indicator（如KDATA生成的Indicator）
    :rtype: Indicator


.. py:function:: KDATA_PART([data, kpart])

    根据字符串选择返回指标KDATA/OPEN/HIGH/LOW/CLOSE/AMO/VOL，如:KDATA_PART("CLOSE")等同于CLOSE()

    :param data: 输入数据（KData 或 Indicator）
    :param string kpart: KDATA|OPEN|HIGH|LOW|CLOSE|AMO|VOL
    :rtype: Indicator


.. py:function:: KDJ(kdata[, n=9, m12=3, m2=3])

    经典 KDJ 随机指标

    :param KData kdata: 关联的K线数据
    :param int n:
    :param int m1:
    :param int m2:
    :return: k, d, j

.. py:function:: LIUTONGPAN(kdata)

   获取流通盘（单位：万股），同 CAPITAL

   :param KData kdata: k线数据
   :rtype: Indicator


.. py:function:: LAST([data, m=10, n=5])

    区间存在。

    用法：LAST (X,M,N) 表示条件 X 在前 M 周期到前 N 周期存在。

    例如：LAST(CLOSE>OPEN,10,5) 表示从前10日到前5日内一直阳线。

    :param data: 输入数据
    :param int m: m周期
    :param int n: n周期
    :rtype: Indicator


.. py:function:: LASTVALUE(ind, [ignore_discard=False])

    等同于通达信CONST指标。取输入指标最后值为常数, 即结果中所有值均为输入指标的最后值, 谨慎使用。含未来函数, 谨慎使用。

    :param Indicator ind: 指标
    :param bool ignore_discard: 忽略指标丢弃数据
    :rtype: Indicator


.. py:function:: LLV([data, n=20])

    N日内最低价，N=0则从第一个有效值开始。

    :param data: 输入数据
    :param int|Indicator|IndParam n: N日时间窗口
    :rtype: Indicator


.. py:function:: LLVBARS([data, n=20])

    上一低点位置 求上一低点到当前的周期数。

    用法：LLVBARS(X,N):求N周期内X最低值到当前周期数N=0表示从第一个有效值开始统计

    例如：LLVBARS(HIGH,20)求得20日最低点到当前的周期数

    注：窗口内存在并列极值时，取距今最近的一个。

    :param data: 输入数据
    :param int|Indicator|IndParam n: N日时间窗口
    :rtype: Indicator


.. py:function:: LN([data])

    求自然对数, LN(X)以e为底的对数

    X <= 0 时返回 null

    :param data: 输入数据
    :rtype: Indicator


.. py:function:: LOG([data])

    以10为底的对数

    X <= 0 时返回 null

    :param data: 输入数据
    :rtype: Indicator


.. py:function:: LONGCROSS(a, b[, n=3])

    两条线维持一定周期后交叉

    用法：LONGCROSS(A,B,N)表示A在N周期内都小于B，本周期从下方向上穿过B时返 回1，否则返回0

    例如：LONGCROSS(MA(CLOSE,5),MA(CLOSE,10),5)表示5日均线维持5周期后与10日均线交金叉

    :param Indicator a:
    :param Indicator b:
    :param int n:
    :rtype: Indicator


.. py:function:: LOW([data])

    获取最低价，包装KData的最低价成Indicator

    :param data: 输入数据（KData 或 Indicator）
    :rtype: Indicator


.. py:function:: MA([data, n=22])

    简单移动平均

    :param Indicator data: 输入数据
    :param int|Indicator|IndParam n: 时间窗口（>=1）；为0时使用扩展窗口，dst[i] 取 [discard(), i] 上的均值（从起点累计，首根即有值）
    :rtype: Indicator


.. py:function:: MACD([data, n1=12, n2=26, n3=9])

    平滑异同移动平均线

    口径说明：MACD_BAR = DIFF - DEA（TA-Lib 口径），通达信/同花顺/大智慧为 2*(DIFF-DEA)，即本库的 2 倍；两者仅纵向量级不同，符号、零轴穿越与背离形态完全一致，与这些平台对照时乘以 2 即可。

    NaN 口径：若 x[i] 为非有限值（NaN 或 ±Inf），三线输出（BAR/DIFF/DEA）保持上一根值不变，不会一 NaN/Inf 就污染尾部；前导非有限值使内部 EMA 保持未播种，直到首个有限观测。

    :param Indicator data: 输入数据
    :param int n1: 短期EMA时间窗（>=1）
    :param int n2: 长期EMA时间窗（>=1）
    :param int n3: （短期EMA-长期EMA）EMA平滑时间窗（>=1）
    :rtype: 具有三个结果集的 Indicator

    * result(0): MACD_BAR：MACD直柱，即MACD快线－MACD慢线
    * result(1): DIFF: 快线,即（短期EMA-长期EMA）
    * result(2): DEA: 慢线，即快线的n3周期EMA平滑


.. py:function:: MAX(ind1, ind2)

    求最大值, MAX(A,B)返回A和B中的较大值。

    :param Indicator ind1: A
    :param Indicator ind2: B
    :rtype: Indicator


.. py:function:: MDD([ind, n=0])

    最大回撤百分比(n=0 则无时间窗口限制), 按行业惯例为正值

    注意：输入值小于等于 0 或为 nan 时，返回 nan。


.. py:function:: MDD_CURRENT([data])

    当前点到历史最高点的回撤百分比，按行业惯例为正值

    计算公式：(历史最高点 - 当前值) / 历史最高点 * 100%

    与 MDD 的区别：MDD 计算的是到指定窗口内最高点的回撤，而 MDD_CURRENT 计算的是到从序列起始点到当前点的历史最高点的回撤，不设时间窗口限制。

    注意：输入值小于等于 0 或为 nan 时，返回 nan。

    :param Indicator data: 输入数据
    :rtype: Indicator


.. py:function:: MIN(ind1, ind2)

    求最小值, MIN(A,B)返回A和B中的较小值。

    :param Indicator ind1: A
    :param Indicator ind2: B
    :rtype: Indicator


.. py:function:: MINUTE([data])

    取得该周期的分钟数。用法：MINUTE 函数返回有效值范围为(0-59)，对于日线及更长的分析周期值为0。

    .. note::

        作为非叶子节点使用时，日期取自输入指标；叶子用法下取自绑定的上下文 KData

    :param data: 输入数据 KData
    :rtype: Indicator


.. py:function:: MOD(ind1, ind2)

    取整后求模。该函数仅为兼容通达信。实际上，指标求模可直接使用 % 操作符

    用法：MOD(A,B)返回A对B求模

    例如：MOD(26,10) 返回 6

    除数为 0，或操作数为 NaN/Inf/超出整数范围时返回 null

    :param Indicator ind1:
    :param Indicator ind2:
    :rtype: Indicator


.. py:function:: MONTH([data])

    取得该周期的月份。用法: MONTH 函数返回有效值范围为(1-12)。

    .. note::

        作为非叶子节点使用时，日期取自输入指标；叶子用法下取自绑定的上下文 KData

    :param data: 输入数据 KData
    :rtype: Indicator


.. py:function:: MRR([ind, n=0])

    最大盈利百分比(和MDD向对应的相反方向计算)


.. py:function:: NAMELIKE([data,] pattern)

    证券名称模式匹配

    返回当前上下文中的证券名称是否匹配指定的模式。支持通配符匹配：

    - ``*`` ：匹配任意长度的任意字符序列（包括空序列）
    - ``?`` ：匹配单个任意字符

    返回值：匹配成功返回 1.0，否则返回 0.0。所有周期的返回值相同。

    使用示例::

        # 匹配以"上证"开头的指数名称
        kdata = get_kdata('sh000001', Query(-10))
        result = NAMELIKE(kdata, "上证*")

        # 匹配包含"指数"的名称
        result = NAMELIKE(kdata, "*指数*")

        # 匹配4个字符的名称
        result = NAMELIKE(kdata, "????")

        # 精确匹配特定名称
        result = NAMELIKE(kdata, "上证指数")

    :param KData data: K线数据（可选，当存在上下文时可省略）
    :param str pattern: 匹配模式，支持通配符 * 和 ?
    :return: 匹配结果指标，所有周期值相同（1.0 或 0.0）
    :rtype: Indicator


.. py:function:: NDAY(x, y[, n=3])

    连大, NDAY(X,Y,N)表示条件X>Y持续存在N个周期

    :param Indicator x:
    :param Indicator y:
    :param int|Indicator|IndParam n: 时间窗口
    :rtype: Indicator


.. py:function:: NOT([data])

    求逻辑非。NOT(X)返回非X,即当X<=0时返回1，否则返回0。

    :param Indicator data: 输入数据
    :rtype: Indicator


.. py:function:: OPEN([data])

    获取开盘价，包装KData的开盘价成Indicator

    :param data: 输入数据（KData 或 Indicator）
    :rtype: Indicator


.. py:function:: POW(data, n)

    乘幂

    用法：POW(A,B)返回A的B次幂

    例如：POW(CLOSE,3)求得收盘价的3次方

    结果溢出或无定义时返回 null

    :param data: 输入数据
    :param int|Indicator|IndParam n: 幂
    :rtype: Indicator


.. py:function:: SIGNED_POWER(data, n)

    带符号乘幂

    用法：SIGNED_POWER(A,B)返回A的B次幂，但保留原始符号

    例如：SIGNED_POWER(CLOSE,3)求得收盘价的3次方，保留原始符号

    结果溢出或无定义时返回 null

    :param data: 输入数据
    :param int|Indicator|IndParam n: 幂
    :rtype: Indicator


.. py:function:: PRICELIST([data=None, discard=0, align_dates=None])

    将 list、tuple、Indicator 转化为普通的 Indicator

    :param sequence data: 输入数据
    :param int discard: 丢弃前多少个数据
    :param sequence align_dates: 对齐日期列表，如果为空则不进行对齐
    :rtype: Indicator


.. py:function:: RANK(stks, ref_ind[, mode = 0, fill_null = true, market = 'SH'])

    计算指标值在指定板块中的排名

    :param stks: 指定证券列表 或 Block
    :param ref_ind: 参考指标
    :param mode: 排序方式: 0-降序排名(指标值最高值排名为1), 1-升序排名(指标值越大排名值越大), 2-降序排名百分比, 3-升序排名百分比, 4-降序排名百分比(0~1), 5-升序排名百分比(0~1)
    :param fill_null: 是否填充缺失值
    :param market: 板块所属市场
    :return: 指标值在指定板块中的排名
    :rtype: Indicator


.. py:function:: REF([data, n])

    向前引用 （即右移），引用若干周期前的数据。

    用法：REF(X，A)　引用A周期前的X值。

    :param Indicator data: 输入数据
    :param int n: 引用n周期前的值，即右移n位
    :rtype: Indicator


.. py:function:: REFX(n: int)

    REF增强(勿用于回测), 用于获取指标中第n个周期的值, n为正数时从当前周期向前数, 为负数时从当前周期向后数。

    注意：此函数属于未来函数, 不应被用于回测, 主要用于AI等需要获取未来数据的场景。

    :param Indicator ind: 指标
    :param int n: 周期数


.. py:function:: RECOVER_BACKWARD([data])

    对输入的指标数据 (CLOSE|OPEN|HIGH|LOW) 进行后向复权

    :param Indicator|KData data: 只接受 CLOSE|OPEN|HIGH|LOW 指标，或 KData（此时默认使用 KData 的收盘价）
    :rtype: Indicator


.. py:function:: RECOVER_FORWARD([data])

    对输入的指标数据 (CLOSE|OPEN|HIGH|LOW) 进行前向复权

    :param Indicator|KData data: 只接受 CLOSE|OPEN|HIGH|LOW 指标，或 KData（此时默认使用 KData 的收盘价）
    :rtype: Indicator


.. py:function:: RECOVER_EQUAL_BACKWARD([data])

    对输入的指标数据 (CLOSE|OPEN|HIGH|LOW) 进行等比后向复权

    :param Indicator|KData data: 只接受 CLOSE|OPEN|HIGH|LOW 指标，或 KData（此时默认使用 KData 的收盘价）
    :rtype: Indicator


.. py:function:: RECOVER_EQUAL_FORWARD([data])

    对输入的指标数据 (CLOSE|OPEN|HIGH|LOW) 进行等比前向复权

    :param Indicator|KData data: 只接受 CLOSE|OPEN|HIGH|LOW 指标，或 KData（此时默认使用 KData 的收盘价）
    :rtype: Indicator


.. py:function:: REPLACE(ind, [old_value=constant.nan, new_value=0.0, ignore_discard=False])

    替换指标中指定值，默认为替换 nan 值为 0.0。

    old_value 按数个 ULP 的相对容差匹配，浮点表示误差内的同值也会被替换；nan 与 nan 匹配。

    :param Indicator ind: 指定指标
    :param double old_value: 指定值
    :param double new_value: 替换值
    :param bool ignore_discard: 忽略指标丢弃数据
    :rtype: Indicator


.. py:function:: RESULT(data, result_ix)

    以公式指标的方式返回指定指标中的指定结果集

    :param Indicator data: 指定的指标
    :param int result_ix: 指定的结果集
    :rtype: Indicator


.. py:function:: REVERSE([data])

    求相反数，REVERSE(X)返回-X

    :param Indicator data: 输入数据
    :rtype: Indicator


.. py:function:: ROC([data, n=10])

    变动率指标: ((price / prevPrice)-1)*100

    n=0 时 prevPrice 固定为首个非零值，即相对起点的累计变动率。

    prevPrice 为 0 或非有限值时结果为无效值（nan）。

    :param data: 输入数据
    :param int|Indicator|IndParam n: 时间窗口
    :rtype: Indicator


.. py:function:: ROCP([data, n=10])

    变动率指标: (price - prevPrice) / prevPrice

    n=0 时 prevPrice 固定为首个非零值，即相对起点的累计变动率。

    prevPrice 为 0 或非有限值时结果为无效值（nan）。

    :param data: 输入数据
    :param int|Indicator|IndParam n: 时间窗口
    :rtype: Indicator


.. py:function:: ROCR([data, n=10])

    变动率指标: (price / prevPrice)

    n=0 时 prevPrice 固定为首个非零值，即相对起点的累计收益率。

    prevPrice 为 0 或非有限值时结果为无效值（nan）。

    :param data: 输入数据
    :param int|Indicator|IndParam n: 时间窗口
    :rtype: Indicator


.. py:function:: ROCR100([data, n=10])

    变动率指标: (price / prevPrice) * 100

    n=0 时 prevPrice 固定为首个非零值，即相对起点的累计变动率。

    prevPrice 为 0 或非有限值时结果为无效值（nan）。

    :param data: 输入数据
    :param int|Indicator|IndParam n: 时间窗口
    :rtype: Indicator


.. py:function:: RSRS_BULL([kdata, n=20, m=60])

    RSRS 右偏标准分指标（层级4），基于光大研报进阶版修正 RSRS。

    在修正标准分（Z × R²）基础上再乘一次原始 β，放大多头强势区间的分值、压缩空头弱势分值，专门做多择时用。

    **计算层次**：

    1. **层次1（β）**：滚动 N 日 OLS 回归计算 β 值，公式：High = α + β · Low
    2. **层次2（Z）**：滚动 M 日 Z-score 标准化，解决不同阶段 β 中枢漂移问题
    3. **层次3（修正标准分）**：Z × R²，R² 为回归拟合优度，过滤拟合差的噪音
    4. **层次4（右偏修正）**：Z × R² × β，放大多头强势区间

    NaN 口径：Low/High 非有限（NaN 或 ±Inf）的K线被剔除出回归；窗口内有限对不足两根时输出为 Null；结果永不为 ±Inf。

    :param KData kdata: K线数据
    :param int n: 回归窗口，默认为20
    :param int m: Z-score窗口，默认为60
    :rtype: Indicator

    **返回结果**：

    * result(0): 层级4修正值（右偏修正 = Z × R² × β）
    * result(1): β 值（回归斜率）
    * result(2): R² 值（回归拟合优度）
    * result(3): Z 值（Z-score 标准化值）

    **使用示例**::

        # 获取K线数据
        kdata = get_kdata('sh000001', Query(-1000))

        # 计算RSRS_BULL指标（默认n=20, m=60）
        bull = RSRS_BULL(kdata)

        # 获取层级4修正值（结果集0）
        bull_value = bull.get(-1, 0)

        # 获取 β 值（结果集1）
        beta = bull.get(-1, 1)

        # 获取 R² 值（结果集2）
        r2 = bull.get(-1, 2)

        # 获取 Z 值（结果集3）
        z_score = bull.get(-1, 3)

        # 只有当 R² > 0.8 时，指标才有效
        if r2 > 0.8:
            print(f"有效 RSRS_BULL 值: {bull_value}")
        else:
            print("R² 过低，指标不可信")


.. py:function:: RSRS_BETA([kdata, n=20])

    原始 RSRS（底层 β）指标，基于滚动N日OLS回归。

    每根K线贡献一个坐标点 (Low[i], High[i])，使用滚动窗口内的N个点进行OLS回归。
    公式：High = α + β · Low

    β 为最原始的 RSRS 斜率，代表支撑阻力强弱。
    缺陷：不同行情区间 β 中枢波动大，不能跨时段直接对比。

    NaN 口径：Low/High 非有限（NaN 或 ±Inf）的K线被剔除出回归；窗口内有限对不足两根时输出为 Null；结果永不为 ±Inf。

    :param KData kdata: K线数据
    :param int n: 滚动窗口，默认为20
    :rtype: Indicator

    **计算原理**：

    1. 每根K线取自身的最低价 Low[i] 和最高价 High[i]，形成坐标点 (Low[i], High[i])
    2. 使用滚动窗口内的N个点进行OLS线性回归，拟合直线 High = α + β · Low
    3. β 值即为回归斜率，反映支撑阻力的强弱程度

    **使用示例**::

        # 获取K线数据
        kdata = get_kdata('sh000001', Query(-200))

        # 计算RSRS_BETA指标（默认n=20）
        rsrs_beta = RSRS_BETA(kdata)

        # 计算RSRS_BETA指标（自定义窗口大小）
        rsrs_beta = RSRS_BETA(kdata, 10)


.. py:function:: ROUND([data, ndigits=2])

    四舍五入

    :param data: 输入数据
    :param int ndigits: 保留的小数点后位数，支持负数（向小数点左侧取整，如 -2 为取整到百位）
    :rtype: Indicator


.. py:function:: ROUNDDOWN([data, ndigits=2])

    向下截取，如10.1截取后为10

    :param data: 输入数据
    :param int ndigits: 保留的小数点后位数，支持负数（向小数点左侧取整，如 -2 为取整到百位）
    :rtype: Indicator


.. py:function:: ROUNDUP([data, ndigits=2])

    向上截取，如10.1截取后为11

    :param data: 输入数据
    :param int ndigits: 保留的小数点后位数，支持负数（向小数点左侧取整，如 -2 为取整到百位）
    :rtype: Indicator


.. py:function:: RSI([data, n=14])

    相对强弱指标

    :param Indicator data: 输入数据
    :param int|Indicator|IndParam n: 时间窗口
    :rtype: Indicator


.. py:function:: SAFTYLOSS([data, n1=10, n2=3, p=2.0])

    亚历山大 艾尔德安全地带止损线，参见 [BOOK2]_

    计算说明：在回溯周期内（一般为10到20天），将所有向下穿越的长度相加除以向下穿越的次数，得到噪音均值（即回溯期内所有最低价低于前一日最低价的长度除以次数），并用今日最低价减去（前日噪音均值乘以一个倍数）得到该止损线。为了抵消波动并且保证止损线的上移，在上述结果的基础上再取起N日（一般为3天）内的最高值

    注意：计算把输入序列当作最低价序列使用，应传入 LOW()；输入无数据的点不参与窗口（与 HHV、LLV 一致），窗口内全部无数据时返回 nan。

    :param Indicator data: 输入数据
    :param int n1: 计算平均噪音的回溯时间窗口
    :param int n2: 对初步止损线去n2日内的最高值
    :param float p: 噪音系数
    :rtype: Indicator


.. py:function:: SIN([data])

    正弦值

    :param Indicator data: 输入数据
    :rtype: Indicator


.. py:function:: SGN([data])

    求符号值, SGN(X)，当 X>0, X=0, X<0分别返回 1, 0, -1。

    :param Indicator data: 输入数据
    :rtype: Indicator


.. py:function:: SLICE(data, start, end, result_index=-1)

    获取某指标中指定范围 [start, end) 的数据，生成新的指标

    :param Indicator|sequence data: 输入数据
    :param int start: 起始位置
    :param int end: 终止位置（不包含本身）
    :param int result_index: 原输入数据中的结果集, 默认小于0时表示全部结果集


.. py:function:: SLOPE(data, n=22)

    计算线性回归斜率、拟合优度R²和相对最大残差，N支持变量

    NaN 口径：若回归窗口内任一 src 为非有限值（NaN 或 ±Inf），该 bar 的三个输出全为 Null（窗口滑过后自动恢复）。

    :param Indicator|sequence data: 输入数据
    :param int|Indicator|IndParam n: 时间窗口
    :rtype: Indicator

    **结果集**：

    * result(0): 斜率
    * result(1): 拟合优度 R²
    * result(2): 相对最大残差 RelMaxRes = max|yi - ŷi| / ȳ

    **相对最大残差说明**：

    * 分子：窗口内最大绝对残差（保证没有点严重远离回归线）
    * 分母：窗口 y 均值（消除股价量纲，百分比含义）
    * 当窗口 y 均值为 0 时该比值无定义，result(2) 返回空值（Null）
    * 指标越小 = 整段所有 K 线都紧贴回归线

    **判定阈值举例**：

    * RelMaxRes < 0.03：最远 K 线偏离均价不足 3%，全部点位贴合回归线


.. py:function:: SMA([data, n=22, m=2])

    求移动平均

    用法：若Y=SMA(X,N,M) 则 Y=[M*X+(N-M)*Y')/N,其中Y'表示上一周期Y值

    NaN 口径：若 x[i] 为非有限值（NaN 或 ±Inf），SMA[i] 保持 SMA[i-1]，不会一 NaN/Inf 就污染尾部。

    :param Indicator data: 输入数据
    :param int n: 时间窗口（>=1，不支持 0）
    :param float m: 系数（取值应在 [1, n] 内，越界会被钳制到该区间并告警）
    :rtype: Indicator


.. py:function:: SPEARMAN(ind1, ind2, n)

    Spearman 相关系数

    非有限值（NaN 或 ±Inf）在窗口内从截面剔除后才参与排名，与“极值/均值忽略缺失”库内约定一致。

    :param Indicator ind1: 输入参数1
    :param Indicator ind2: 输入参数2
    :param int n: 滚动窗口(>=2)，为0时使用扩展窗口：dst[i] 取 [max(ind.discard(), ref.discard()), i] 上的秩相关，discard 置为 1，首根为 nan


.. py:function:: SKEW([data, n=10])

    计算N周期内未调整的总体偏度

    :param Indicator data: 输入数据
    :param int n: N日时间窗口（>=3）；为0时使用扩展窗口：dst[i] 取 [discard(), i] 上的偏度，discard 置为 discard()+2，首两根为 nan
    :rtype: Indicator


.. py:function:: KURT([data, n=10])

    计算N周期内的超额峰度（未调整的总体峰度 - 3）

    超额峰度（Excess Kurtosis）是衡量数据分布峰态的指标，用于描述数据分布的尾部厚度。
    正态分布的超额峰度为0。正的超额峰度表示分布比正态分布有更厚的尾部（尖峰厚尾），
    负的超额峰度表示分布比正态分布有更薄的尾部（平峰薄尾）。

    :param Indicator data: 输入数据
    :param int n: N日时间窗口（>=4）；为0时使用扩展窗口：dst[i] 取 [discard(), i] 上的超额峰度，discard 置为 discard()+3，首三根为 nan
    :rtype: Indicator


.. py:function:: SQRT([data])

    开平方

    用法：SQRT(X)为X的平方根

    例如：SQRT(CLOSE)收盘价的平方根

    X < 0 时返回 null

    :param data: 输入数据
    :rtype: Indicator


.. py:function:: STD([data, n=10])

    计算N周期内样本标准差

    :param Indicator data: 输入数据
    :param int n|Indicator|IndParam: 时间窗口
    :rtype: Indicator


.. py:function:: STDEV([data, n=10])

    计算N周期内样本标准差

    :param Indicator data: 输入数据
    :param int|Indicator|IndParam n: 时间窗口（>=2）；为0时使用扩展窗口，dst[i] 取 [discard(), i] 上的样本标准差，discard 为 discard()+1，首根为 nan
    :rtype: Indicator


.. py:function:: STDP([data, n=10])

    总体标准差，STDP(X,N)为X的N日总体标准差

    :param data: 输入数据
    :param int|Indicator|IndParam n: 时间窗口（>=2）；为0时使用扩展窗口，dst[i] 取 [discard(), i] 上的总体标准差（单点为 0，discard 不额外增加）
    :rtype: Indicator


.. py:function:: STKTYPE([k])

    获取股票类型指标

    返回当前股票的类型值（StockType枚举值）

    示例::

        # 使用默认上下文
        stktype = STKTYPE()

        # 指定K线数据
        stock = sm.getStock("sh000001")
        kdata = stock.getKData(Query(0, 100))
        stktype = STKTYPE(kdata)

    :param KData k: K线数据上下文
    :rtype: Indicator


.. py:function:: SUM([data, n=20])

    求总和。SUM(X,N),统计N周期中X的总和,N=0则从第一个有效值开始。

    注：SUM 为纯累加器，窗口内出现非有限值时结果按契约向后传播（不同于极值/均值族忽略缺失点的口径）。

    :param Indicator data: 输入数据
    :param int|Indicator|IndParam n: 时间窗口
    :rtype: Indicator


.. py:function:: SUMBARS([data,] a)

    累加到指定周期数, 向前累加到指定值到现在的周期数

    用法：SUMBARS(X,A):将X向前累加直到大于等于A,返回这个区间的周期数

    例如：SUMBARS(VOL,CAPITAL)求完全换手到现在的周期数

    向前累加始终无法达到 A 时返回 null

    :param Indicator data: 输入数据
    :param float|Indicator|IndParam a: 指定累加和
    :rtype: Indicator


.. py:function:: TAN([data])

    正切值

    :param Indicator data: 输入数据
    :rtype: Indicator


.. py:function:: TIME([data])

    取得该周期的时分秒。用法: TIME 函数返回有效值范围为(000000-235959)。

    .. note::

        作为非叶子节点使用时，日期取自输入指标；叶子用法下取自绑定的上下文 KData

    :param data: 输入数据 KData
    :rtype: Indicator


.. py:function:: TIMELINE([k])

    分时价格数据

    .. note::

        仅支持叶子用法（绑定上下文后直接读取分时序列，如绘图）；结果长度跟随分时数据、与上下文 K 线条数无关，
        不可作为其他指标的输入；其日期访问返回的是上下文 K 线日期，而非分时时间戳

    :param KData k: 上下文
    :rtype: Indicator


.. py:function:: TIMELINEVOL([k])

    分时成交量数据

    .. note::

        仅支持叶子用法（绑定上下文后直接读取分时序列，如绘图）；结果长度跟随分时数据、与上下文 K 线条数无关，
        不可作为其他指标的输入；其日期访问返回的是上下文 K 线日期，而非分时时间戳

    :param KData k: 上下文
    :rtype: Indicator


.. py:function:: TR([kdata])

    真实波动幅度(TR)是以下三个值中的最大值:
    1. 当前周期最高价与最低价之差
    2. 当前周期最高价与前一周期收盘价之差的绝对值
    3. 当前周期最低价与前一周期收盘价之差的绝对值

    :param KData kdata: K线数据
    :rtype: Indicator


.. py:function:: TS_RANK([data, n=20])

    时间序列排名，计算当前值在过去N个周期内的排名比例（Alpha101）

    用法：TS_RANK(X,N)，表示X在过去N个周期内的升序排名（较小值排名靠前）除以窗口内**有效（非-NaN）样本数**。
    例如：TS_RANK(CLOSE,20)表示收盘价在过去20个周期内的排名比例。

    Alpha101中的定义：
    TS_RANK(x, n) = (rank of x in the last n observations) / n
    其中rank为升序排名，即较小的值排名靠前，输出为0～1的百分位值。

    该指标是单只股票在时间轴上的滚动排名，用于衡量当前值在历史序列中的相对位置。

    NaN 口径：窗口内的 NaN 同时从分子与分母剔除（与 MA/HHV/LLV/STDEV 一致）——当前值本身为 NaN 时返回 Null；停牌日不参与同一时间轴上的排名参考。

    :param Indicator data: 待计算的数据
    :param int n: 周期数，默认20
    :rtype: Indicator


.. py:function:: UPNDAY(data[, n=3])

    连涨周期数, UPNDAY(CLOSE,M)表示连涨M个周期

    :param Indicator data: 输入数据
    :param int|Indicator|IndParam n: 时间窗口
    :rtype: Indicator


.. py:function:: VAR([data, n=10])

    估算样本方差, VAR(X,N)为X的N日估算样本方差

    :param Indicator data: 输入数据
    :param int|Indicator|IndParam n: 时间窗口（>=2）；为0时使用扩展窗口，dst[i] 取 [discard(), i] 上的样本方差，discard 为 discard()+1，首根为 nan
    :rtype: Indicator


.. py:function:: VARP([data, n=10])

    总体样本方差, VARP(X,N)为X的N日总体样本方差

    :param Indicator data: 输入数据
    :param int|Indicator|IndParam n: 时间窗口（>=2）；为0时使用扩展窗口，dst[i] 取 [discard(), i] 上的总体方差（单点方差为0）
    :rtype: Indicator


.. py:function:: WMA([data, n=22])

    加权移动平均，算法：Yn=(1*X1+2*X2+...+n*Xn)/(1+2+...+n)

    NaN 口径：非有限值不参与权重，输出为窗口内剩余有效值的加权均值（与 MA/STDEV/VAR 同口径）；窗口内全部为非有限值时输出 null。

    :param Indicator data: 输入数据
    :param int|Indicator|IndParam n: 时间窗口（>=1，不支持 0 的扩展窗口）
    :rtype: Indicator


.. py:function:: VIGOR([kdata, n=2])

    亚历山大.艾尔德力度指数 [BOOK2]_

    计算公式：（收盘价今－收盘价昨）＊成交量今

    :param KData data: 输入数据
    :param int n: EMA平滑窗口
    :rtype: Indicator


.. py:function:: VOL([data])

    获取成交量，包装KData的成交量成Indicator

    :param data: 输入数据（KData 或 Indicator）
    :rtype: Indicator


.. py:function:: WEAVE(ind1, ind2[, ind3, ind4, ind5, ind6])

    将最多6个Indicator的结果组合在一起放在一个Indicator中。如ind = WEAVE(ind1, ind2), 则此时ind包含多个结果，按ind1、ind2的顺序存放。

    注意：各操作数必须与上下文等长，否则抛出异常；纯数据指标树（无上下文）以最长操作数为基准右端对齐合并。

    :param Indicator ind1: 指标1
    :param Indicator ind2: 指标2
    :param Indicator ind3: 指标3, 可省略
    :param Indicator ind4: 指标4, 可省略
    :param Indicator ind5: 指标5, 可省略
    :param Indicator ind6: 指标6, 可省略
    :rtype: Indicator


.. py:function:: WEEK([data])

    取得该周期的星期数。用法：WEEK 函数返回有效值范围为(0-6)，0表示星期天。

    .. note::

        作为非叶子节点使用时，日期取自输入指标；叶子用法下取自绑定的上下文 KData

    :param data: 输入数据 KData
    :rtype: Indicator


.. py:function:: WINNER([ind])

    获利盘比例

    用法: WINNER(CLOSE)　表示以当前收市价卖出的获利盘比例。

    例如: 返回0.1表示10%获利盘;WINNER(10.5)表示10.5元价格的获利盘比例

    该函数仅对日线分析周期有效，且仅对存在流通盘权息数据的证券有效，对指数、基金等无效。


.. py:function:: WITHKTYPE([ind, ktype, fill_null=False])

    将指标数据转换到指定的K线类型。相关便捷函数: WITHWEEK, WITHMONTH, WITHQUARTER, WITHYEAR, WITHMIN, WITHMIN5 ...

    :param Indicator ind: 指标数据
    :param bool fill_null: 是否填充空值
    :rtype: Indicator


.. py:function:: YEAR([data])

    取得该周期的年份。

    .. note::

        作为非叶子节点使用时，日期取自输入指标；叶子用法下取自绑定的上下文 KData

    :param data: 输入数据 KData
    :rtype: Indicator


.. py:function:: ZHBOND10([data, default_val])

    获取10年期中国国债收益率

    :param DatetimeList|KDate|Indicator data: 输入的日期参考，优先使用上下文中的日期
    :param float default_val: 如果输入的日期早于已有国债数据的最早记录，则使用此默认值


.. py:function:: ZONGGUBEN([data])

   获取总股本（单位：万股），在各权息记录之间延续

   需要 KData 上下文；首条有效权息记录之前的 bar 为 null。

   :param KData kdata: k线数据
   :rtype: Indicator


.. py:function:: ZSCORE([data, out_extreme, nsigma, recursive])

    对数据进行标准化（归一），可选进行极值排除

    注：非窗口滚动，如需窗口滚动的标准化，直接 (x - MA(x, n)) / STDEV(x, n) 即可。

    非有限值（NaN 或 ±Inf）不参与 mean 与 sigma 计算，对应输出为 Null。

    :param Indicator data: 待剔除异常值的数据
    :param bool outExtreme: 指示剔除极值，默认 False
    :param float nsigma: 剔除极值时使用的 nsigma 倍 sigma ,默认 3.0
    :param bool recursive: 是否进行递归剔除极值, 默认 False
    :rtype: Indicator
