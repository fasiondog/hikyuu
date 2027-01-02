/*
 *  Copyright (c) 2025 hikyuu.org
 *
 *  Created on: 2025-05-30
 *      Author: fasiondog
 */

#include <numeric>

#include "hikyuu/plugin/interface/plugins.h"
#include "hikyuu/plugin/device.h"
#include "TradeManagerBase.h"
#include "Performance.h"
#include "hikyuu/utilities/arithmetic.h"

#if HKU_SUPPORT_SERIALIZATION
BOOST_CLASS_EXPORT(hku::TradeManagerBase)
#endif

namespace hku {

TradeManagerBase::TradeManagerBase(const string& name, const TradeCostPtr& costFunc)
: m_name(name), m_costfunc(costFunc), m_broker_last_datetime(Datetime::now()) {
    setParam<int>("precision", 2);  // Account currency settlement precision
    // Off by default so plain cash books stay unchanged
    setParam<bool>("margin_accounting", false);
    setParam<bool>("settle_with_close", true);
    setParam<bool>("force_liquidate", false);
    // The proration base of the daily margin interest
    setParam<int>("annual_days", 365);
    // The fixed rate of each foreign market, see currency_rates
    setParam<string>("currency_rates", "");
}

CostRecord TradeManagerBase::_roundCost(const CostRecord& cost) const {
    int precision = getParam<int>("precision");
    CostRecord result;
    result.commission = roundEx(cost.commission, precision);
    result.stamptax = roundEx(cost.stamptax, precision);
    result.transferfee = roundEx(cost.transferfee, precision);
    result.others = roundEx(cost.others, precision);
    // Keep total consistent with the rounded components for standard records, while preserving a
    // custom total that does not equal the component sum
    price_t component_sum = cost.commission + cost.stamptax + cost.transferfee + cost.others;
    result.total =
      nearly_equal(cost.total, component_sum)
        ? roundEx(result.commission + result.stamptax + result.transferfee + result.others,
                  precision)
        : roundEx(cost.total, precision);
    return result;
}

shared_ptr<TradeManagerBase> TradeManagerBase::clone() {
    shared_ptr<TradeManagerBase> p = _clone();
    HKU_CHECK(p, "Invalid ptr from _clone!");
    p->m_params = m_params;
    p->m_name = m_name;
    p->m_is_python_object = m_is_python_object;
    p->m_broker_last_datetime = m_broker_last_datetime;
    // Deep copy: models are cloned, not shared, so the copy never drives the source's instances
    p->m_costfunc = m_costfunc ? m_costfunc->clone() : m_costfunc;
    p->m_margin = m_margin ? m_margin->clone() : m_margin;
    // Brokers are live connections and stay shared by design
    p->m_broker_list = m_broker_list;
    return p;
}

PriceList TradeManagerBase::getFundsCurve(const DatetimeList& dates, const KQuery::KType& ktype) {
    FundsList funds_list = getFundsList(dates, ktype);
    PriceList ret(funds_list.size());
    int precision = getParam<int>("precision");
    for (size_t i = 0, total = funds_list.size(); i < total; i++) {
        ret[i] = roundEx(funds_list[i].total_assets(), precision);
    }
    return ret;
}

PriceList TradeManagerBase::getProfitCurve(const DatetimeList& dates, const KQuery::KType& ktype) {
    FundsList funds_list = getFundsList(dates, ktype);
    PriceList ret(funds_list.size());
    int precision = getParam<int>("precision");
    for (size_t i = 0, total = funds_list.size(); i < total; i++) {
        ret[i] = roundEx(funds_list[i].profit(), precision);
    }
    return ret;
}

PriceList TradeManagerBase::getProfitCumChangeCurve(const DatetimeList& dates,
                                                    const KQuery::KType& ktype) {
    FundsList funds_list = getFundsList(dates, ktype);
    PriceList ret(funds_list.size());
    int precision = getParam<int>("precision");
    for (size_t i = 0, total = funds_list.size(); i < total; i++) {
        price_t base = funds_list[i].total_base();
        ret[i] =
          base != 0.0 ? roundEx(funds_list[i].total_assets() / base, precision) : Null<price_t>();
    }
    return ret;
}

PriceList TradeManagerBase::getBaseAssetsCurve(const DatetimeList& dates,
                                               const KQuery::KType& ktype) {
    FundsList funds_list = getFundsList(dates, ktype);
    PriceList ret(funds_list.size());
    for (size_t i = 0, total = funds_list.size(); i < total; i++) {
        ret[i] = funds_list[i].total_base();
    }
    return ret;
}

price_t TradeManagerBase::_currencyRate(const Stock& stock) const {
    // An empty table keeps single-currency books untouched, with no warning
    HKU_IF_RETURN(stock.isNull() || m_currency_rates.empty(), 1.0);
    if (m_currency_rates.has(stock)) {
        return m_currency_rates.lookup(stock, 1.0);
    }

    // A market missing from a configured table is still billed at 1.0: warn once per market
    {
        // getFundsList values the dates in parallel, so the one-off set needs the lock
        std::lock_guard<std::mutex> lock(m_fx_warned_mutex);
        HKU_IF_RETURN(!m_fx_warned.insert(stock.market()).second, 1.0);
    }
    HKU_WARN("{} {} has no currency rate, its amounts are billed at 1.0!", m_name,
             stock.market_code());
    return 1.0;
}

FundsList TradeManagerBase::getFundsList(const DatetimeList& dates, const KQuery::KType& ktype) {
    size_t total = dates.size();
    FundsList result;
    HKU_IF_RETURN(total == 0, result);

    // Calculate the last date first, to prevent the thread safety issue of updating the
    // ex-rights/ex-dividend data in the subsequent parallel calculation
    auto last_funds = getFunds(dates.back(), ktype);

    result = global_parallel_for_index(
      0, total - 1, [&, this](size_t i) -> FundsRecord { return getFunds(dates[i], ktype); }, 2,
      false);

    result.push_back(last_funds);
    return result;
}

Performance TradeManagerBase::getPerformance(const Datetime& datetime, const KQuery::KType& ktype,
                                             bool ext) {
    Performance ret;
    if (ext && isValidLicense()) {
        auto& sm = StockManager::instance();
        auto* plugin = sm.getPlugin<TMReportPluginInterface>(HKU_PLUGIN_TMREPORT);
        HKU_ERROR_IF_RETURN(!plugin, ret, "Can't find {} plugin!", HKU_PLUGIN_TMREPORT);
        ret = plugin->getExtPerformance(shared_from_this(), datetime, ktype);
    } else {
        ret = Performance();
        ret.statistics(shared_from_this(), datetime);
    }

    return ret;
}

price_t TradeManagerBase::getMaxPullBack(const Datetime& date, const KQuery::KType& ktype) {
    auto& sm = StockManager::instance();
    auto* plugin = sm.getPlugin<TMReportPluginInterface>(HKU_PLUGIN_TMREPORT);
    HKU_ERROR_IF_RETURN(!plugin, 0.0, "Can't find {} plugin!", HKU_PLUGIN_TMREPORT);
    return plugin->getMaxPullBack(shared_from_this(), date, ktype);
}

std::vector<PositionExtInfo> TradeManagerBase::getHistoryPositionExtInfoList(
  const KQuery::KType& ktype, int trade_mode) {
    std::vector<PositionExtInfo> ret;
    auto& sm = StockManager::instance();
    auto* plugin = sm.getPlugin<TMReportPluginInterface>(HKU_PLUGIN_TMREPORT);
    HKU_ERROR_IF_RETURN(!plugin, ret, "Can't find {} plugin!", HKU_PLUGIN_TMREPORT);
    ret = plugin->getHistoryPositionExtInfoList(shared_from_this(), ktype, trade_mode);
    return ret;
}

std::vector<PositionExtInfo> TradeManagerBase::getPositionExtInfoList(const Datetime& current_time,
                                                                      const KQuery::KType& ktype,
                                                                      int trade_mode) {
    std::vector<PositionExtInfo> ret;
    auto& sm = StockManager::instance();
    auto* plugin = sm.getPlugin<TMReportPluginInterface>(HKU_PLUGIN_TMREPORT);
    HKU_ERROR_IF_RETURN(!plugin, ret, "Can't find {} plugin!", HKU_PLUGIN_TMREPORT);
    ret = plugin->getPositionExtInfoList(shared_from_this(), current_time, ktype, trade_mode);
    return ret;
}

std::unordered_map<Stock, PositionExtInfo> TradeManagerBase::getPositionExtInfoDict(
  const Datetime& datetime, const KQuery::KType& ktype, int trade_mode) {
    auto ext_info_list = getPositionExtInfoList(datetime, ktype, trade_mode);
    std::unordered_map<Stock, PositionExtInfo> ret;
    for (auto& info : ext_info_list) {
        ret.insert(std::make_pair(info.position.stock, info));
    }
    return ret;
}

PositionExtInfo TradeManagerBase::getPositionExtInfo(const Stock& stock,
                                                     const Datetime& current_time,
                                                     const KQuery::KType& ktype, int trade_mode) {
    PositionExtInfo ret;
    auto& sm = StockManager::instance();
    auto* plugin = sm.getPlugin<TMReportPluginInterface>(HKU_PLUGIN_TMREPORT);
    HKU_ERROR_IF_RETURN(!plugin, ret, "Can't find {} plugin!", HKU_PLUGIN_TMREPORT);
    ret = plugin->getPositionExtInfo(shared_from_this(), stock, current_time, ktype, trade_mode);
    return ret;
}

std::vector<std::pair<Datetime, double>> TradeManagerBase::getProfitPercentMonthly(
  const Datetime& datetime) {
    std::vector<std::pair<Datetime, double>> ret;
    auto& sm = StockManager::instance();
    auto* plugin = sm.getPlugin<TMReportPluginInterface>(HKU_PLUGIN_TMREPORT);
    HKU_ERROR_IF_RETURN(!plugin, ret, "Can't find {} plugin!", HKU_PLUGIN_TMREPORT);
    ret = plugin->getProfitPercentMonthly(shared_from_this(), datetime);
    return ret;
}

std::vector<std::pair<Datetime, double>> TradeManagerBase::getProfitPercentYearly(
  const Datetime& datetime) {
    std::vector<std::pair<Datetime, double>> ret;
    auto& sm = StockManager::instance();
    auto* plugin = sm.getPlugin<TMReportPluginInterface>(HKU_PLUGIN_TMREPORT);
    HKU_ERROR_IF_RETURN(!plugin, ret, "Can't find {} plugin!", HKU_PLUGIN_TMREPORT);
    ret = plugin->getProfitPercentYearly(shared_from_this(), datetime);
    return ret;
}

price_t TradeManagerBase::getOpenMarginToLock(const Datetime& datetime, const Stock& stock,
                                              price_t price, double num, MarginSide side) const {
    price_t raw = getOpenMargin(datetime, stock, price, num, side);
    HKU_IF_RETURN(!(raw > 0.0), 0.0);

    int precision = getParam<int>("precision");
    price_t locked = roundEx(raw, precision);
    return locked > 0.0 ? locked : 1.0 / std::pow(10.0, double(precision));
}

bool TradeManagerBase::isMarginAccounted(const Stock& stock) const {
    HKU_IF_RETURN(!m_margin || stock.isNull(), false);
    // An archive written before this switch existed carries no such key
    HKU_IF_RETURN(!tryGetParam<bool>("margin_accounting", false), false);
    HKU_IF_RETURN(!m_margin->isMarginTrading(stock), false);
    bool borrow_cash = haveParam("support_borrow_cash") && getParam<bool>("support_borrow_cash");
    return borrow_cash || !m_margin->needBorrowAsset(stock);
}

price_t TradeManagerBase::getOccupiedMargin(const Datetime& datetime, KQuery::KType ktype) const {
    price_t result = 0.0;
    HKU_IF_RETURN(!m_margin, result);

    // Mirror getFunds: unset or last trade date values at the last trade moment, others at that
    // day's close
    Datetime valued = _valuationDatetime(datetime);

    PositionRecordList positions = getPositionList();
    for (const auto& record : positions) {
        if (!m_margin->isMarginTrading(record.stock))
            continue;
        price_t price = record.stock.getMarketValue(valued, ktype);
        // The model answers in the security's currency, the account sums in its own
        result += toAccount(record.stock, m_margin->getOpenMargin(valued, record.stock, price,
                                                                  record.number, MarginSide::LONG));
    }

    positions = getShortPositionList();
    for (const auto& record : positions) {
        if (!m_margin->isMarginTrading(record.stock))
            continue;
        price_t price = record.stock.getMarketValue(valued, ktype);
        result += toAccount(
          record.stock,
          m_margin->getOpenMargin(valued, record.stock, price, record.number, MarginSide::SHORT));
    }
    return result;
}

price_t TradeManagerBase::getAvailableMargin(const Datetime& datetime, KQuery::KType ktype) {
    HKU_CHECK(datetime == Null<Datetime>() || datetime >= lastDatetime(),
              "getAvailableMargin supports only the current or a future moment!");
    // getFunds applies pending weights first, changing holdings the other two operands price
    price_t net_assets = getFunds(datetime, ktype).net_assets();
    price_t haircut = getCollateralHaircut(datetime, ktype);
    return net_assets - haircut - getOccupiedMargin(datetime, ktype);
}

price_t TradeManagerBase::getCollateralHaircut(const Datetime& datetime,
                                               KQuery::KType ktype) const {
    // Only current holdings are discounted; a past date pairs them with a stale price, as in
    // getAvailableMargin
    HKU_CHECK(datetime.isNull() || datetime >= lastDatetime(),
              "getCollateralHaircut supports only the current or a future moment!");
    price_t result = 0.0;
    HKU_IF_RETURN(!m_margin, result);

    Datetime valued = _valuationDatetime(datetime);
    int precision = getParam<int>("precision");
    for (const auto& record : getPositionList()) {
        if (!m_margin->isMarginTrading(record.stock))
            continue;
        double rate = getCollateralRate(valued, record.stock, MarginSide::LONG);
        // A rate outside (0, 1] breaks the contract (a Python model can return it silently):
        // discount nothing and warn, as a bad margin rate falls back to cash
        if (!(rate > 0.0 && rate <= 1.0)) {
            HKU_WARN(
              "{} {} collateral rate({}) is out of (0, 1], the holding is not "
              "discounted!",
              valued, record.stock.market_code(), rate);
            continue;
        }
        // The default 1.0 discounts nothing, so no pricing is needed
        if (rate >= 1.0) {
            continue;
        }
        // Round the nominal before discounting, as for margin bases, to avoid half-cent drift
        // per holding
        price_t mv =
          roundEx(record.stock.getMarketValue(valued, ktype) * record.number * record.stock.unit(),
                  precision);
        // The discount is a share of net assets, so the base is in account currency
        price_t base = toAccount(record.stock, mv);
        if (record.margin > 0.0) {
            // Only a margin holding's equity contribution counts: a loss deeper than the margin
            // leaves nothing to discount. Locked margin is already in account currency, floating
            // profit is not
            base =
              roundEx(record.margin + toAccount(record.stock, mv - record.settleBasis), precision);
            if (base < 0.0) {
                base = 0.0;
            }
        }
        result = roundEx(result + base * (1.0 - rate), precision);
    }
    return result;
}

void TradeManagerBase::replayTradeList_(const TradeRecordList& trades, const DatetimeList& dates,
                                        const std::vector<size_t>& replay_pos,
                                        const std::vector<Datetime>& d_ends,
                                        std::vector<ReplaySnapshot>& snapshots) const {
    size_t num_replay = replay_pos.size();

    // Same as the local accumulator struct of the getFunds replay branch
    struct StockNumber {
        StockNumber() : number(0), margin(0), settle_basis(0) {}
        StockNumber(const Stock& stock, double number)
        : stock(stock), number(number), margin(0), settle_basis(0) {}

        Stock stock;
        double number;
        price_t margin;        // locked margin, 0 for the plain cash holding
        price_t settle_basis;  // notional basis of the held lots, mirrors PositionRecord
    };

    int precision = getParam<int>("precision");
    price_t cash = initCash();
    price_t checkin_cash = 0.0, checkout_cash = 0.0;
    price_t checkin_stock = 0.0, checkout_stock = 0.0;
    price_t borrow_cash = 0.0, borrow_asset = 0.0;
    std::map<uint64_t, StockNumber> stock_map;
    std::map<uint64_t, StockNumber> short_stock_map;
    std::map<uint64_t, BorrowRecord> bor_stock_map;
    // Remaining opening notional of the still-open holding; unrounded, like settle_basis above
    auto basis_of = [](const StockNumber& sn) -> price_t { return sn.settle_basis; };
    auto trade_iter = trades.begin();
    size_t consumed = 0;
    std::shared_ptr<const std::vector<ReplayHolding>> last_holdings, last_short_holdings;
    size_t last_snapshot_consumed = 0;

    for (size_t r = 0; r < num_replay; ++r) {
        const Datetime& d = dates[replay_pos[r]];
        const Datetime& d_end = d_ends[r];

        for (; trade_iter != trades.end() && trade_iter->datetime <= d_end; ++trade_iter) {
            ++consumed;
            cash = trade_iter->cash;
            switch (trade_iter->business) {
                case BUSINESS_INIT:
                    checkin_cash += trade_iter->realPrice;
                    break;

                case BUSINESS_BUY: {
                    auto iter = stock_map.find(trade_iter->stock.id());
                    if (iter == stock_map.end()) {
                        iter = stock_map
                                 .emplace(trade_iter->stock.id(),
                                          StockNumber(trade_iter->stock, trade_iter->number))
                                 .first;
                    } else {
                        iter->second.number += trade_iter->number;
                    }
                    // The cost pool covers the held lots, so the average opening price matches
                    // the live books
                    iter->second.settle_basis = roundEx(
                      iter->second.settle_basis +
                        trade_iter->realPrice * trade_iter->number * trade_iter->stock.unit(),
                      precision);
                    if (trade_iter->margin > 0.0) {
                        iter->second.margin =
                          roundEx(iter->second.margin + trade_iter->margin, precision);
                    } else if (isMarginAccounted(trade_iter->stock) &&
                               trade_iter->realPrice > 0.0) {
                        iter->second.margin = roundEx(
                          iter->second.margin +
                            toAccount(trade_iter->stock,
                                      getOpenMarginToLock(trade_iter->datetime, trade_iter->stock,
                                                          trade_iter->realPrice, trade_iter->number,
                                                          MarginSide::LONG)),
                          precision);
                    }
                    break;
                }

                case BUSINESS_GIFT:
                case BUSINESS_SUOGU: {
                    auto iter = stock_map.find(trade_iter->stock.id());
                    if (iter == stock_map.end()) {
                        stock_map.emplace(trade_iter->stock.id(),
                                          StockNumber(trade_iter->stock, trade_iter->number));
                    } else {
                        // Gift shares and consolidation only change the quantity; the cost pool
                        // keeps its total
                        iter->second.number += trade_iter->number;
                    }
                    break;
                }

                case BUSINESS_SELL: {
                    auto iter = stock_map.find(trade_iter->stock.id());
                    if (iter != stock_map.end()) {
                        // Release the margin proportionally, in two steps like the live sell; a
                        // placeholder price never releases it
                        price_t released = 0.0;
                        if (iter->second.margin > 0.0 && iter->second.number > 0.0) {
                            if (trade_iter->realPrice <= 0.0) {
                                HKU_WARN(
                                  "{} {} Margin holding closed at a placeholder price(0) "
                                  "in the trade list, the locked margin stays!",
                                  d, trade_iter->stock.market_code());
                            } else {
                                released = roundEx(
                                  iter->second.margin * (trade_iter->number / iter->second.number),
                                  precision);
                            }
                        }
                        // Release the basis proportionally before the quantity shrinks
                        price_t basis =
                          iter->second.number > 0.0
                            ? iter->second.settle_basis * (trade_iter->number / iter->second.number)
                            : 0.0;
                        iter->second.number -= trade_iter->number;
                        iter->second.margin = iter->second.number > 0.0
                                                ? roundEx(iter->second.margin - released, precision)
                                                : 0.0;
                        iter->second.settle_basis =
                          iter->second.number > 0.0
                            ? roundEx(iter->second.settle_basis - basis, precision)
                            : 0.0;
                    } else {
                        HKU_WARN("{} {} Sell error in the trade list!", d,
                                 trade_iter->stock.market_code());
                    }
                    break;
                }

                case BUSINESS_SELL_SHORT: {
                    auto iter = short_stock_map.find(trade_iter->stock.id());
                    if (iter == short_stock_map.end()) {
                        iter = short_stock_map
                                 .emplace(trade_iter->stock.id(),
                                          StockNumber(trade_iter->stock, trade_iter->number))
                                 .first;
                    } else {
                        iter->second.number += trade_iter->number;
                    }
                    iter->second.settle_basis = roundEx(
                      iter->second.settle_basis +
                        trade_iter->realPrice * trade_iter->number * trade_iter->stock.unit(),
                      precision);
                    if (trade_iter->margin > 0.0) {
                        iter->second.margin =
                          roundEx(iter->second.margin + trade_iter->margin, precision);
                    } else if (isMarginAccounted(trade_iter->stock) &&
                               trade_iter->realPrice > 0.0) {
                        iter->second.margin = roundEx(
                          iter->second.margin +
                            toAccount(trade_iter->stock,
                                      getOpenMarginToLock(trade_iter->datetime, trade_iter->stock,
                                                          trade_iter->realPrice, trade_iter->number,
                                                          MarginSide::SHORT)),
                          precision);
                    }
                    break;
                }

                case BUSINESS_BUY_SHORT: {
                    auto iter = short_stock_map.find(trade_iter->stock.id());
                    if (iter != short_stock_map.end()) {
                        // Release the margin proportionally, in two steps like the live buyShort;
                        // a placeholder price never releases it
                        price_t released = 0.0;
                        if (iter->second.margin > 0.0 && iter->second.number > 0.0) {
                            if (trade_iter->realPrice <= 0.0) {
                                HKU_WARN(
                                  "{} {} Margin short closed at a placeholder price(0) in "
                                  "trades, the locked margin stays!",
                                  d, trade_iter->stock.market_code());
                            } else {
                                released = roundEx(
                                  iter->second.margin * (trade_iter->number / iter->second.number),
                                  precision);
                            }
                        }
                        // Release the basis proportionally before the quantity shrinks
                        price_t basis =
                          iter->second.number > 0.0
                            ? iter->second.settle_basis * (trade_iter->number / iter->second.number)
                            : 0.0;
                        iter->second.number -= trade_iter->number;
                        iter->second.margin = iter->second.number > 0.0
                                                ? roundEx(iter->second.margin - released, precision)
                                                : 0.0;
                        iter->second.settle_basis =
                          iter->second.number > 0.0
                            ? roundEx(iter->second.settle_basis - basis, precision)
                            : 0.0;
                    } else {
                        HKU_WARN("{} {} BuyShort Error in the trade list!", d,
                                 trade_iter->stock.market_code());
                    }
                    break;
                }

                case BUSINESS_BORROW_ADJUST: {
                    auto iter = bor_stock_map.find(trade_iter->stock.id());
                    if (iter != bor_stock_map.end()) {
                        BorrowRecord& bor = iter->second;
                        double total = 0.0;
                        for (auto& entry : bor.record_list) {
                            total += entry.number;
                        }
                        // Scale the entries so that the sum follows the new quantity while the
                        // total value (price x number) stays invariant
                        if (total != 0.0) {
                            double factor = (total + trade_iter->number) / total;
                            for (auto& entry : bor.record_list) {
                                entry.number *= factor;
                                entry.price /= factor;
                            }
                        }
                    }
                    break;
                }

                case BUSINESS_SHORT_ADJUST: {
                    auto iter = short_stock_map.find(trade_iter->stock.id());
                    if (iter == short_stock_map.end()) {
                        iter = short_stock_map
                                 .emplace(trade_iter->stock.id(),
                                          StockNumber(trade_iter->stock, trade_iter->number))
                                 .first;
                    } else {
                        // Gift and consolidation are quantity changes; the cost pool keeps its
                        // total
                        iter->second.number += trade_iter->number;
                    }
                    break;
                }

                case BUSINESS_BONUS:
                case BUSINESS_DIVIDEND_COMPENSATION:
                    break;

                case BUSINESS_CHECKIN:
                    checkin_cash += trade_iter->realPrice;
                    break;

                case BUSINESS_CHECKOUT:
                    checkout_cash += trade_iter->realPrice;
                    break;

                case BUSINESS_CHECKIN_STOCK: {
                    auto iter = stock_map.find(trade_iter->stock.id());
                    if (iter == stock_map.end()) {
                        iter = stock_map
                                 .emplace(trade_iter->stock.id(),
                                          StockNumber(trade_iter->stock, trade_iter->number))
                                 .first;
                    } else {
                        iter->second.number += trade_iter->number;
                    }
                    // The deposit adds its market value to the cost pool, leaving the average
                    // opening price unchanged
                    iter->second.settle_basis = roundEx(
                      iter->second.settle_basis +
                        trade_iter->realPrice * trade_iter->number * trade_iter->stock.unit(),
                      precision);
                    checkin_stock =
                      roundEx(checkin_stock + toAccount(trade_iter->stock,
                                                        trade_iter->realPrice * trade_iter->number *
                                                          trade_iter->stock.unit()),
                              precision);
                    break;
                }

                case BUSINESS_CHECKOUT_STOCK: {
                    auto iter = stock_map.find(trade_iter->stock.id());
                    if (iter != stock_map.end()) {
                        // The withdrawal releases the cost basis proportionally (as in the live
                        // checkoutStock)
                        price_t basis =
                          iter->second.number > 0.0
                            ? iter->second.settle_basis * (trade_iter->number / iter->second.number)
                            : 0.0;
                        iter->second.number -= trade_iter->number;
                        iter->second.settle_basis =
                          iter->second.number > 0.0
                            ? roundEx(iter->second.settle_basis - basis, precision)
                            : 0.0;
                    } else {
                        HKU_WARN("{} {} CheckoutStock Error in the trade list!", d,
                                 trade_iter->stock.market_code());
                    }
                    checkout_stock = roundEx(
                      checkout_stock +
                        toAccount(trade_iter->stock, trade_iter->realPrice * trade_iter->number *
                                                       trade_iter->stock.unit()),
                      precision);
                    break;
                }

                case BUSINESS_BORROW_CASH:
                    borrow_cash += trade_iter->realPrice;
                    break;

                case BUSINESS_RETURN_CASH:
                    borrow_cash -= trade_iter->realPrice;
                    break;

                case BUSINESS_INTEREST:
                    borrow_cash += trade_iter->realPrice;
                    break;

                case BUSINESS_BORROW_STOCK: {
                    borrow_asset =
                      roundEx(borrow_asset + toAccount(trade_iter->stock,
                                                       trade_iter->realPrice * trade_iter->number *
                                                         trade_iter->stock.unit()),
                              precision);
                    auto iter = bor_stock_map.find(trade_iter->stock.id());
                    if (iter == bor_stock_map.end()) {
                        BorrowRecord bor;
                        BorrowRecord::Data data(trade_iter->datetime, trade_iter->realPrice,
                                                trade_iter->number);
                        bor.record_list.push_back(data);
                        bor_stock_map.emplace(trade_iter->stock.id(), std::move(bor));
                    } else {
                        BorrowRecord::Data data(trade_iter->datetime, trade_iter->realPrice,
                                                trade_iter->number);
                        iter->second.record_list.push_back(data);
                    }
                    break;
                }

                case BUSINESS_RETURN_STOCK: {
                    auto iter = bor_stock_map.find(trade_iter->stock.id());
                    if (iter == bor_stock_map.end()) {
                        HKU_WARN("{} {} Error return stock in the trade list!",
                                 trade_iter->datetime, trade_iter->stock.market_code());
                    } else {
                        BorrowRecord& bor = iter->second;
                        double remain_num = trade_iter->number;
                        do {
                            auto bor_iter = bor.record_list.begin();
                            if (remain_num == bor_iter->number) {
                                borrow_asset -= toAccount(
                                  trade_iter->stock,
                                  roundEx(bor_iter->price * remain_num * trade_iter->stock.unit(),
                                          precision));
                                bor.record_list.pop_front();
                                break;

                            } else if (remain_num < bor_iter->number) {
                                borrow_asset -= toAccount(
                                  trade_iter->stock,
                                  roundEx(bor_iter->price * remain_num * trade_iter->stock.unit(),
                                          precision));
                                bor_iter->number -= remain_num;
                                break;

                            } else {  // remain_num > bor_iter->number
                                borrow_asset -= toAccount(
                                  trade_iter->stock, roundEx(bor_iter->price * bor_iter->number *
                                                               trade_iter->stock.unit(),
                                                             precision));
                                remain_num -= bor_iter->number;
                                bor.record_list.pop_front();
                            }
                        } while (!bor.record_list.empty());

                        if (bor.record_list.empty()) {
                            bor_stock_map.erase(iter);
                        }
                    }
                    break;
                }

                case BUSINESS_SETTLEMENT: {
                    // As in the getFunds replay: quantity sign is the side, price is the
                    // settlement price, margin is the lock recomputed at it
                    auto& holding_map = trade_iter->number >= 0.0 ? stock_map : short_stock_map;
                    auto iter = holding_map.find(trade_iter->stock.id());
                    if (iter != holding_map.end()) {
                        iter->second.settle_basis = roundEx(
                          trade_iter->realPrice * iter->second.number * trade_iter->stock.unit(),
                          precision);
                        // The record always carries the lock snapshot: zero demotes the holding
                        // to the cash books, as in live settlement and the getFunds replay
                        iter->second.margin =
                          roundEx(std::max<price_t>(trade_iter->margin, 0.0), precision);
                    }
                    break;
                }

                default:
                    HKU_WARN("{} {} Unknown business in the trade list!", d,
                             trade_iter->stock.market_code());
                    break;
            }
        }

        // Snapshot the current accumulators; the map iteration order (ascending by the stock id)
        // is preserved, so the market value accumulation below is identical to the per-date
        // replay of getFunds
        ReplaySnapshot& snap = snapshots[r];
        snap.cash = cash;
        snap.checkin_cash = checkin_cash;
        snap.checkout_cash = checkout_cash;
        snap.checkin_stock = checkin_stock;
        snap.checkout_stock = checkout_stock;
        snap.borrow_cash = borrow_cash;
        snap.borrow_asset = borrow_asset;
        // Reuse the previous snapshot vectors while no trade was consumed
        if (!last_holdings || consumed != last_snapshot_consumed) {
            auto holdings = std::make_shared<std::vector<ReplayHolding>>();
            holdings->reserve(stock_map.size());
            for (const auto& kv : stock_map) {
                holdings->push_back(ReplayHolding{kv.second.stock, kv.second.number,
                                                  kv.second.margin, basis_of(kv.second)});
            }
            auto short_holdings = std::make_shared<std::vector<ReplayHolding>>();
            short_holdings->reserve(short_stock_map.size());
            for (const auto& kv : short_stock_map) {
                short_holdings->push_back(ReplayHolding{kv.second.stock, kv.second.number,
                                                        kv.second.margin, basis_of(kv.second)});
            }
            snap.holdings = std::move(holdings);
            snap.short_holdings = std::move(short_holdings);
            last_holdings = snap.holdings;
            last_short_holdings = snap.short_holdings;
            last_snapshot_consumed = consumed;
        } else {
            snap.holdings = last_holdings;
            snap.short_holdings = last_short_holdings;
        }
    }
}

DateSnapshotList TradeManagerBase::getPositionSnapshots(const DatetimeList& dates) {
    size_t total = dates.size();
    DateSnapshotList result(total);
    HKU_IF_RETURN(total == 0, result);

    // Partition like getFundsList: the latest date reads the live books first (it may advance
    // the ex-rights data), the rest take the replay or the current-state branch
    size_t max_pos = 0;
    for (size_t i = 1; i < total; ++i) {
        if (dates[max_pos] == Null<Datetime>() ||
            (dates[i] != Null<Datetime>() && dates[max_pos] < dates[i])) {
            max_pos = i;
        }
    }
    if (dates[max_pos] == Null<Datetime>()) {
        for (size_t i = 0; i < total; ++i) {
            result[i] = currentPositionSnapshot_(dates[i]);
        }
        return result;
    }
    result[max_pos] = currentPositionSnapshot_(dates[max_pos]);
    Datetime last_dt = lastDatetime();

    std::vector<size_t> sorted_index(total);
    std::iota(sorted_index.begin(), sorted_index.end(), 0);
    std::stable_sort(sorted_index.begin(), sorted_index.end(),
                     [&dates](size_t a, size_t b) { return dates[a] < dates[b]; });

    std::vector<size_t> replay_pos;
    for (size_t pos : sorted_index) {
        if (pos == max_pos) {
            continue;
        }
        const Datetime& d = dates[pos];
        if (d == Null<Datetime>() || d == last_dt) {
            result[pos] = currentPositionSnapshot_(d);
            continue;
        }
        if (d < initDatetime()) {
            // Nothing to report before the account exists, matching getFunds
            result[pos].date = d;
            continue;
        }
        Datetime d_end(d.year(), d.month(), d.day(), 23, 59);
        if (d_end > last_dt) {
            result[pos] = currentPositionSnapshot_(d);
        } else {
            replay_pos.push_back(pos);
        }
    }
    HKU_IF_RETURN(replay_pos.empty(), result);

    std::vector<ReplaySnapshot> snapshots(replay_pos.size());
    std::vector<Datetime> d_ends(replay_pos.size());
    for (size_t r = 0; r < replay_pos.size(); ++r) {
        const Datetime& d = dates[replay_pos[r]];
        d_ends[r] = Datetime(d.year(), d.month(), d.day(), 23, 59);
    }
    replayTradeList_(getRefTradeList(), dates, replay_pos, d_ends, snapshots);
    for (size_t r = 0; r < replay_pos.size(); ++r) {
        const ReplaySnapshot& snap = snapshots[r];
        DateSnapshot& out = result[replay_pos[r]];
        out.date = dates[replay_pos[r]];
        out.cash = snap.cash;
        for (const auto& h : *snap.holdings) {
            if (h.number != 0.0) {
                out.holdings.push_back(PositionHolding{h.stock, h.number, h.margin, h.basis});
            }
        }
        for (const auto& h : *snap.short_holdings) {
            if (h.number != 0.0) {
                out.short_holdings.push_back(PositionHolding{h.stock, h.number, h.margin, h.basis});
            }
        }
    }
    return result;
}

DateSnapshot TradeManagerBase::currentPositionSnapshot_(const Datetime& date) {
    DateSnapshot snap;
    snap.date = date;
    // Nothing to report before the account exists, matching getFunds
    HKU_IF_RETURN(date < initDatetime(), snap);
    // The books are updated lazily; advancing them first keeps the live snapshot consistent with
    // getFunds at the same date (ex-rights data may move cash and quantities)
    getFunds(date, KQuery::DAY);
    snap.cash = currentCash();
    auto fill = [](const PositionRecordList& records, std::vector<PositionHolding>& out) {
        for (const auto& pos : records) {
            if (pos.number == 0.0) {
                continue;
            }
            out.push_back(PositionHolding{pos.stock, pos.number, pos.margin, pos.settleBasis});
        }
        // Keep the same ascending-by-stock-id order as the replay branch
        std::sort(out.begin(), out.end(), [](const PositionHolding& a, const PositionHolding& b) {
            return a.stock.id() < b.stock.id();
        });
    };
    fill(getPositionList(), snap.holdings);
    fill(getShortPositionList(), snap.short_holdings);
    return snap;
}

}  // namespace hku
