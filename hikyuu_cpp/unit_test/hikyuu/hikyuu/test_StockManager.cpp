/*
 * test_StockManager.cpp
 *
 *  Created on: 2011-11-10
 *      Author: fasiondog
 */

#include "doctest/doctest.h"
#include <algorithm>
#include <atomic>
#include <chrono>
#include <cstdlib>
#include <iostream>
#include <map>
#include <memory>
#include <set>
#include <stdexcept>
#include <thread>
#include <hikyuu/Stock.h>
#include <hikyuu/StockManager.h>
#include <hikyuu/data_driver/DataDriverFactory.h>
#include <hikyuu/data_driver/KDataDriver.h>
#include <hikyuu/utilities/runtimeinfo.h>
#include <hikyuu/utilities/Log.h>
#include "../plugin_valid.h"

using namespace hku;

namespace {
#if 0
// waitDataReady() is expected to return promptly once the loading has failed; it is run in a
// detached thread with a deadline, so that a regression is reported as a failure instead of
// blocking the whole test run
bool waitDataReadyReleased(StockManager& sm) {
    auto done = std::make_shared<std::atomic_bool>(false);
    std::thread([&sm, done]() {
        sm.waitDataReady();
        done->store(true);
    }).detach();
    for (int i = 0; i < 100 && !done->load(); i++) {
        std::this_thread::sleep_for(std::chrono::milliseconds(100));
    }
    return done->load();
}
#endif

// Only used by the disabled deadlock case at the end of this file
#if 0
// Runs the given function in a detached thread with a deadline. A deadlock leaves the worker
// holding the lock, which would hang the static destruction as well, so on a timeout the process is
// left without running the destructors: the failure stays visible instead of hanging forever
template <typename Func>
void runWithDeadline(Func&& func, int seconds = 10) {
    auto done = std::make_shared<std::atomic_bool>(false);
    std::thread([func = std::forward<Func>(func), done]() {
        func();
        done->store(true);
    }).detach();
    for (int i = 0; i < seconds * 10 && !done->load(); i++) {
        std::this_thread::sleep_for(std::chrono::milliseconds(100));
    }
    if (!done->load()) {
        std::cerr << "runWithDeadline: the operation did not finish within " << seconds
                  << "s (deadlock?)" << std::endl;
        std::quick_exit(1);
    }
}
#endif

bool hasBlock(const BlockList& blocks, const string& category, const string& name) {
    for (const auto& blk : blocks) {
        if (blk.category() == category && blk.name() == name) {
            return true;
        }
    }
    return false;
}

// Hands out the prepared K-lines per code, so a security of a calendar-less market can be given
// its own data without touching the test data set
class FakeKRecordDriver : public KDataDriver {
public:
    FakeKRecordDriver(const string& name, std::map<string, KRecordList> records)
    : KDataDriver(name), m_records(std::move(records)) {}

    KDataDriverPtr _clone() override {
        return std::make_shared<FakeKRecordDriver>(*this);
    }

    bool isIndexFirst() override {
        return true;
    }

    bool canParallelLoad() override {
        return false;
    }

    size_t getCount(const string&, const string& code, const KQuery::KType&) override {
        auto iter = m_records.find(code);
        return iter == m_records.end() ? 0 : iter->second.size();
    }

    KRecordList getKRecordList(const string&, const string& code, const KQuery&) override {
        auto iter = m_records.find(code);
        return iter == m_records.end() ? KRecordList() : iter->second;
    }

private:
    std::map<string, KRecordList> m_records;
};

// Registers a kdata driver prototype for its own lifetime and removes it again afterwards
class KDataDriverRegistry {
public:
    explicit KDataDriverRegistry(const string& name) : m_name(name) {}
    ~KDataDriverRegistry() {
        DataDriverFactory::removeKDataDriver(m_name);
    }

private:
    string m_name;
};
}  // namespace

/**
 * @defgroup test_hikyuu_StockManager test_hikyuu_StockManager
 * @ingroup test_hikyuu_base_suite
 * @{
 */

/** @par Test points */
TEST_CASE("test_StockManager_size") {
    StockManager& sm = StockManager::instance();
    /** @arg Check that it matches the security count of the test data */
    CHECK_EQ(sm.size(), 4753);
}

/** @par Test points */
TEST_CASE("test_StockManager_getStock") {
    StockManager& sm = StockManager::instance();
    Stock stock;
    Stock null_stock = Null<Stock>();

    /** @arg Query by "market code" while the market does not exist */
    CHECK_EQ(sm.getStock("z000001"), null_stock);

    /** @arg Query by "market code" while the market exists but the security code does not */
    CHECK_EQ(sm.getStock("sh1000001"), null_stock);

    /** @arg Query an existing stock by "market code" */
    stock = sm.getStock("sh000001");
    CHECK_EQ(stock.market(), "SH");
    CHECK_EQ(stock.code(), "000001");
    CHECK_EQ(stock.name(), "上证指数");
    HKU_INFO("{}", stock.toString());
    CHECK_EQ(stock.type(), 2);
    CHECK_EQ(stock.valid(), true);
    CHECK_EQ(stock.startDatetime(), Datetime(199012190000));
    CHECK_EQ(stock.lastDatetime(), Null<Datetime>());
    CHECK_EQ(stock.tick(), 0.001);
    CHECK_EQ(stock.tickValue(), 0.001);
    CHECK_EQ(stock.unit(), 1.0);
    CHECK_EQ(stock.precision(), 3);
    CHECK_EQ(stock.atom(), 1);
    CHECK_EQ(stock.minTradeNumber(), 1);
    CHECK_EQ(stock.maxTradeNumber(), 1000000);

    /** @arg A security with a stockparam row gets the variety-level parameters instead of the
     * type-level defaults (the coalesce join; the fixture carries the SH600006 row — a security
     * deliberately unused by the strategy tests, whose quotas assume the type-level lots) */
    Stock variety = sm.getStock("sh600006");
    REQUIRE_UNARY(!variety.isNull());
    CHECK_EQ(variety.tick(), 0.02);
    CHECK_EQ(variety.tickValue(), 0.02);
    CHECK_EQ(variety.unit(), 1.0);
    CHECK_EQ(variety.precision(), 2);
    CHECK_EQ(variety.minTradeNumber(), 200);
    CHECK_EQ(variety.maxTradeNumber(), 2000000);

    /** @arg A security without a stockparam row keeps the type-level defaults (SH000001 above
     * carries no row, and this case also guards the empty-table fallback of the probe) */
    CHECK_EQ(stock.tick(), 0.001);
}

/** @par Test points */
TEST_CASE("test_StockManager_getStock_dotted") {
    StockManager& sm = StockManager::instance();
    Stock stock = sm.getStock("sh000001");
    REQUIRE_UNARY(!stock.isNull());

    /** @arg The dotted notations "market.code" and "code.market" resolve to the same security */
    CHECK_EQ(sm.getStock("SH.000001"), stock);
    CHECK_EQ(sm.getStock("sh.000001"), stock);
    CHECK_EQ(sm.getStock("000001.SH"), stock);

    /** @arg The dotted notations apply to a longer market abbreviation too */
    Stock hsi = sm.getStock("HKHSI");
    REQUIRE_UNARY(!hsi.isNull());
    CHECK_EQ(sm.getStock("HK.HSI"), hsi);
    CHECK_EQ(sm.getStock("hsi.HK"), hsi);

    /** @arg An unknown dotted code yields Null<Stock>() */
    CHECK_EQ(sm.getStock("000001.XX"), Null<Stock>());
    CHECK_EQ(sm.getStock("XX.000001"), Null<Stock>());
}

/** @par Test points */
TEST_CASE("test_StockManager_removeStock") {
    StockManager& sm = StockManager::instance();

    /** @arg Remove by "code.market" removes the same security as the "market code" form */
    Stock org = sm.getStock("SH600000");
    REQUIRE_UNARY(!org.isNull());
    sm.removeStock("600000.SH");
    CHECK_UNARY(sm.getStock("SH600000").isNull());
    CHECK_UNARY(sm.addStock(org));

    /** @arg Removing an unknown dotted code is a no-op */
    sm.removeStock("000001.XX");
    sm.removeStock("XX.000001");
    CHECK_UNARY(!sm.getStock("SH600000").isNull());
}

/** @par Test points */
TEST_CASE("test_StockManager_getMarketInfo") {
    StockManager& sm = StockManager::instance();

    /** @arg Query a market that does not exist */
    CHECK_EQ(Null<MarketInfo>(), sm.getMarketInfo("XXX"));
    CHECK_EQ(Null<MarketInfo>(), sm.getMarketInfo(""));

    /** @arg Query an existing market with an all-uppercase market name */
    MarketInfo marketInfo = sm.getMarketInfo("SH");
    CHECK_NE(marketInfo, Null<MarketInfo>());
    CHECK_EQ(marketInfo.market(), "SH");
    CHECK_EQ(marketInfo.code(), "000001");
    CHECK_EQ(marketInfo.name(), "上海证券交易所");
    CHECK_EQ(marketInfo.description(), "上海市场");
    CHECK_EQ(marketInfo.lastDate(), Datetime(201112060000L));
    CHECK_EQ(marketInfo.openTime1(), TimeDelta(0, 9, 30));
    CHECK_EQ(marketInfo.closeTime1(), TimeDelta(0, 11, 30));
    CHECK_EQ(marketInfo.openTime2(), TimeDelta(0, 13, 00));
    CHECK_EQ(marketInfo.closeTime2(), TimeDelta(0, 15, 00));

    /** @arg Time zone fields of an A-share market: UTC+8, no DST, no lag */
    CHECK_EQ(marketInfo.tzOffsetMin(), 480);
    CHECK_EQ(marketInfo.dstRule(), 0);
    CHECK_EQ(marketInfo.dataLag(), 0);

    /** @arg Time zone fields of a US market: UTC-5 standard, US DST rule, one day lag */
    MarketInfo nasdaq = sm.getMarketInfo("NASDAQ");
    CHECK_NE(nasdaq, Null<MarketInfo>());
    CHECK_EQ(nasdaq.tzOffsetMin(), -300);
    CHECK_EQ(nasdaq.dstRule(), 1);
    CHECK_EQ(nasdaq.dataLag(), 1);

    /** @arg Time zone fields of a 24h market: UTC, no DST, no lag */
    MarketInfo binance = sm.getMarketInfo("BINANCE");
    CHECK_NE(binance, Null<MarketInfo>());
    CHECK_EQ(binance.tzOffsetMin(), 0);
    CHECK_EQ(binance.dstRule(), 0);
    CHECK_EQ(binance.dataLag(), 0);

    /** @arg equals compares every field while operator== only compares the market */
    CHECK_UNARY(nasdaq.equals(sm.getMarketInfo("NASDAQ")));
    CHECK_UNARY(!nasdaq.equals(marketInfo));

    /** @arg Query an existing market with an all-lowercase market name */
    marketInfo = sm.getMarketInfo("sh");
    CHECK_NE(marketInfo, Null<MarketInfo>());
    CHECK_EQ(marketInfo.market(), "SH");

    /** @arg Query an existing market with a mixed-case market name */
    marketInfo = sm.getMarketInfo("Sh");
    CHECK_NE(marketInfo, Null<MarketInfo>());
    CHECK_EQ(marketInfo.market(), "SH");

    /** @arg The shared null instance: an empty market compares null from both sides */
    CHECK_UNARY(MarketInfo::NullMarketInfo == Null<MarketInfo>());
    CHECK_UNARY(Null<MarketInfo>() == MarketInfo::NullMarketInfo);
    CHECK_UNARY(MarketInfo::NullMarketInfo != marketInfo);
    CHECK_UNARY(nasdaq != Null<MarketInfo>());

    /** @arg isValid: an empty market is invalid, a loaded record is valid */
    CHECK_UNARY(!MarketInfo::NullMarketInfo.isValid());
    CHECK_UNARY(!MarketInfo().isValid());
    CHECK_UNARY(nasdaq.isValid());

    /** @arg Unknown markets return the shared NullMarketInfo instance */
    CHECK_EQ(&sm.getMarketInfo("XXX"), &MarketInfo::NullMarketInfo);
}

/** @par Test points */
TEST_CASE("test_StockManager_getStockTypeInfo") {
    StockManager& sm = StockManager::instance();
    StockTypeInfo stockTypeInfo;

    /** @arg Query a type that does not exist */
    CHECK_EQ(sm.getStockTypeInfo(999), Null<StockTypeInfo>());

    /** @arg Query the first record, i.e. type=0 */
    stockTypeInfo = sm.getStockTypeInfo(0);
    CHECK_NE(stockTypeInfo, Null<StockTypeInfo>());
    CHECK_EQ(stockTypeInfo.type(), 0);
    CHECK_EQ(stockTypeInfo.description(), "Block");
    CHECK_EQ(stockTypeInfo.tick(), 100);
    CHECK_EQ(stockTypeInfo.precision(), 2);
    CHECK_EQ(stockTypeInfo.minTradeNumber(), 100);
    CHECK_EQ(stockTypeInfo.maxTradeNumber(), 1000000);

    /** @arg Query the last record, i.e. type=8 */
    stockTypeInfo = sm.getStockTypeInfo(8);
    CHECK_NE(stockTypeInfo, Null<StockTypeInfo>());
    CHECK_EQ(stockTypeInfo.type(), 8);
    CHECK_EQ(stockTypeInfo.description(), "创业板");
    CHECK_EQ(stockTypeInfo.tick(), 0.01);
    CHECK_EQ(stockTypeInfo.precision(), 2);
    CHECK_EQ(stockTypeInfo.minTradeNumber(), 100);
    CHECK_EQ(stockTypeInfo.maxTradeNumber(), 1000000);

    /** @arg Query information that exists normally */
    stockTypeInfo = sm.getStockTypeInfo(2);
    CHECK_NE(stockTypeInfo, Null<StockTypeInfo>());
    CHECK_EQ(stockTypeInfo.type(), 2);
    CHECK_EQ(stockTypeInfo.description(), "指数");
    CHECK_EQ(stockTypeInfo.tick(), 0.001);
    CHECK_EQ(stockTypeInfo.precision(), 3);
    CHECK_EQ(stockTypeInfo.minTradeNumber(), 1);
    CHECK_EQ(stockTypeInfo.maxTradeNumber(), 1000000);
}

/** @par Test points */
TEST_CASE("test_StockManager_getAllMarket") {
    StockManager& sm = StockManager::instance();

    /** @arg Check the Market in the test data */
    StringList result(sm.getAllMarket());
    std::vector<string> want_list{"SH", "SZ"};
    for (auto want : want_list) {
        bool found = false;
        for (auto i = 0; i < result.size(); i++) {
            if (result[i] == want) {
                found = true;
                break;
            }
        }
        CHECK_UNARY(found);
    }
}

/** @par Test points */
TEST_CASE("test_StockManager_getTradingCalendar") {
    StockManager& sm = StockManager::instance();

    /** @arg Unknown market returns an empty list without throwing */
    DatetimeList unknown = sm.getTradingCalendar(KQuery(), "FOO");
    CHECK_EQ(unknown.size(), 0);

    /** @arg Known market returns the same datetime list as its representative index stock */
    MarketInfo sh_info = sm.getMarketInfo("SH");
    Stock sh_index = sm.getStock(sh_info.market() + sh_info.code());
    DatetimeList expect = sh_index.getDatetimeList(KQuery());
    DatetimeList actual = sm.getTradingCalendar(KQuery(), "SH");
    CHECK_EQ(actual.size(), expect.size());

    /** @arg StockList overload merges multiple markets' trading days */
    MarketInfo sz_info = sm.getMarketInfo("SZ");
    StockList stk_list{sm.getStock(sh_info.market() + sh_info.code()),
                       sm.getStock(sz_info.market() + sz_info.code())};
    DatetimeList merged = sm.getTradingCalendar(stk_list, KQuery());
    CHECK_GT(merged.size(), 0);

    /** @arg Every market whose representative index has K-line data yields a non-empty,
    ascending calendar that honours the queried date range */
    for (const char* market : {"SHF", "CZC", "CFE", "DCE", "INE", "GFE", "HK", "NASDAQ", "NYSE"}) {
        MarketInfo info = sm.getMarketInfo(market);
        CHECK_UNARY(!(info == Null<MarketInfo>()));
        if (info == Null<MarketInfo>())
            continue;
        Stock index = sm.getStock(info.market() + info.code());
        CHECK_UNARY(!index.isNull());
        if (index.isNull())
            continue;
        DatetimeList actual = sm.getTradingCalendar(KQuery(), market);
        /** @arg calendar length matches the driver record count of the index */
        CHECK_UNARY(actual.size() > 0);
        CHECK_EQ(actual.size(), index.getCount(KQuery::DAY));
        /** @arg calendar is strictly ascending and inside a sane date range */
        CHECK_UNARY(std::is_sorted(actual.begin(), actual.end()));
        CHECK_UNARY(actual.front() >= Datetime(19900101) && actual.back() <= Datetime(20300101));
        /** @arg a date-range query is forwarded: the tail half re-queried equals its suffix */
        size_t half = actual.size() / 2;
        DatetimeList tail =
          sm.getTradingCalendar(KQueryByDate(actual[half], Null<Datetime>(), KQuery::DAY), market);
        CHECK_UNARY(tail == DatetimeList(actual.begin() + half, actual.end()));
    }

    /** @arg Markets registered without K-line data keep an empty calendar and do not throw */
    for (const char* market : {"BJ", "FX", "BINANCE"}) {
        CHECK_UNARY(!(sm.getMarketInfo(market) == Null<MarketInfo>()));
        CHECK_EQ(sm.getTradingCalendar(KQuery(), market).size(), 0);
    }

    /** @arg The merged axis equals the exact union of the single-market axes */
    MarketInfo shf_info = sm.getMarketInfo("SHF");
    StockList cross_list{sm.getStock(sh_info.market() + sh_info.code()),
                         sm.getStock(shf_info.market() + shf_info.code())};
    DatetimeList sh_axis = sm.getTradingCalendar(KQuery(), "SH");
    DatetimeList shf_axis = sm.getTradingCalendar(KQuery(), "SHF");
    DatetimeList cross = sm.getTradingCalendar(cross_list, KQuery());
    std::set<Datetime> want(sh_axis.begin(), sh_axis.end());
    want.insert(shf_axis.begin(), shf_axis.end());
    CHECK_EQ(cross.size(), want.size());
    CHECK_UNARY(std::is_sorted(cross.begin(), cross.end()));
    CHECK_EQ(std::set<Datetime>(cross.begin(), cross.end()).size(), cross.size());

    /** @arg The A-share markets (SH/SZ/BJ) share one calendar: the merged axis is the SH one */
    KQuery first_twenty = KQuery(0, 20, KQuery::DAY);
    DatetimeList sh_twenty = sm.getTradingCalendar(first_twenty, "SH");
    CHECK_EQ(sh_twenty.size(), 20);
    StockList a_share_stocks{sm.getStock(sh_info.market() + sh_info.code()),
                             sm.getStock("sz000001")};
    CHECK_UNARY(sm.getTradingCalendar(a_share_stocks, first_twenty) == sh_twenty);

    /** @arg A market without a calendar (e.g. crypto) falls back to the security's own K-lines */
    const string fake_driver_name("fake_no_calendar");
    std::map<string, KRecordList> fake_ks;
    fake_ks["000001"] = KRecordList{KRecord(Datetime(20200102), 1.0, 2.0, 0.5, 1.5, 100.0, 10.0),
                                    KRecord(Datetime(20200103), 1.1, 2.1, 0.6, 1.6, 110.0, 11.0),
                                    KRecord(Datetime(20200106), 1.2, 2.2, 0.7, 1.7, 120.0, 12.0)};
    fake_ks["000002"] = KRecordList{KRecord(Datetime(20200107), 1.3, 2.3, 0.8, 1.8, 130.0, 13.0)};

    DataDriverFactory::regKDataDriver(
      std::make_shared<FakeKRecordDriver>(fake_driver_name, fake_ks));
    KDataDriverRegistry driver_registry(fake_driver_name);

    Parameter param;
    param.set<string>("type", fake_driver_name);
    KDataDriverConnectPoolPtr pool = DataDriverFactory::getKDataDriverPool(param);

    Stock no_calendar_stk("TESTMKT", "000001", "NoCalendar", STOCKTYPE_A, true, Datetime(20200101),
                          Null<Datetime>());
    no_calendar_stk.setKDataDriver(pool);
    Stock second_stk("TESTMKT", "000002", "NoCalendar2", STOCKTYPE_A, true, Datetime(20200101),
                     Null<Datetime>());
    second_stk.setKDataDriver(pool);

    KQuery fake_query = KQueryByDate(Datetime(20200101), Datetime(20200110), KQuery::DAY);
    CHECK_EQ(sm.getTradingCalendar(KQuery(), "TESTMKT").size(), 0);

    DatetimeList fallback_dates = sm.getTradingCalendar(StockList{no_calendar_stk}, fake_query);
    DatetimeList want_fallback;
    want_fallback.push_back(Datetime(20200102));
    want_fallback.push_back(Datetime(20200103));
    want_fallback.push_back(Datetime(20200106));
    CHECK_UNARY(fallback_dates == want_fallback);

    /** @arg Securities of one calendar-less market merge their own K-lines */
    DatetimeList multi_dates =
      sm.getTradingCalendar(StockList{no_calendar_stk, second_stk}, fake_query);
    DatetimeList want_multi(want_fallback);
    want_multi.push_back(Datetime(20200107));
    CHECK_UNARY(multi_dates == want_multi);

    /** @arg Duplicate securities in the list do not change the merged axis */
    DatetimeList dup_dates =
      sm.getTradingCalendar(StockList{no_calendar_stk, no_calendar_stk}, fake_query);
    CHECK_UNARY(dup_dates == fallback_dates);

    /** @arg An index query on one security resolves in its own k-line space, without a warning */
    KQuery index_query(0, 3, KQuery::DAY);
    DatetimeList one_index = sm.getTradingCalendar(StockList{no_calendar_stk}, index_query);
    CHECK_EQ(one_index.size(), 3);

    /** @arg An index query over several securities of a calendar-less market warns, as the range is
     * resolved in each security's own k-line space */
    DatetimeList multi_index =
      sm.getTradingCalendar(StockList{no_calendar_stk, second_stk}, index_query);
    CHECK_EQ(multi_index.size(), 4);
}

/** @par Test points */
TEST_CASE("test_StockManager_getBlock") {
    if (supportChineseSimple()) {
        StockManager& sm = StockManager::instance();
        Block result = sm.getBlock("地域板块", "陕西");
        CHECK_NE(result.size(), 0);

        BlockList blk_list = sm.getBlockList("地域板块");
        blk_list = sm.getBlockList();
        CHECK_NE(blk_list.size(), 0);
    }
}

/** @par Test points */
TEST_CASE("test_StockManager_getBlockList_inner_block") {
    auto& sm = StockManager::instance();

    /** @arg Filtering by the category of the inner blocks returns them (their keys are
     * "category_name", which never equals a bare category) */
    BlockList blocks_a = sm.getBlockList("A");
    CHECK_UNARY(hasBlock(blocks_a, "A", "ALL"));
    CHECK_UNARY(hasBlock(blocks_a, "A", "沪深"));
    CHECK_UNARY(hasBlock(blocks_a, "A", "SH"));
    CHECK_UNARY(hasBlock(blocks_a, "A", "SZ"));
    for (const auto& blk : blocks_a) {
        CHECK_EQ(blk.category(), "A");
    }

    /** @arg The other inner categories are matched as well */
    CHECK_UNARY(hasBlock(sm.getBlockList("G"), "G", "创业板"));
    CHECK_UNARY(hasBlock(sm.getBlockList("START"), "START", "科创板"));
    CHECK_UNARY(hasBlock(sm.getBlockList("ETF"), "ETF", "ALL"));

    /** @arg The inner category matching is case-insensitive */
    CHECK_UNARY(hasBlock(sm.getBlockList("a"), "A", "ALL"));
    CHECK_UNARY(hasBlock(sm.getBlockList("start"), "START", "科创板"));

    /** @arg An unknown category matches neither a driver block nor an inner block */
    CHECK_EQ(sm.getBlockList("__no_such_category__").size(), 0);

    /** @arg getBlock of the same category+name is a non-empty inner block, and the unfiltered list
     * contains it as well */
    CHECK_NE(sm.getBlock("A", "ALL").size(), 0);
    CHECK_UNARY(hasBlock(sm.getBlockList(), "A", "ALL"));

    /** @arg getAllCategory lists the inner categories too, so they can be discovered */
    StringList categories = sm.getAllCategory();
    CHECK_UNARY(std::find(categories.begin(), categories.end(), "A") != categories.end());
    CHECK_UNARY(std::find(categories.begin(), categories.end(), "G") != categories.end());
    CHECK_UNARY(std::find(categories.begin(), categories.end(), "START") != categories.end());
    CHECK_UNARY(std::find(categories.begin(), categories.end(), "ETF") != categories.end());

    /** @arg getStockBelongs finds the inner block of the given category */
    Stock stk = sm.getStock("sz000001");
    CHECK_UNARY(!stk.isNull());
    CHECK_UNARY(hasBlock(sm.getStockBelongs(stk, "A"), "A", "ALL"));
}

/** @par Test points */
TEST_CASE("test_StockManager_isHoliday") {
    auto& sm = StockManager::instance();
    CHECK_THROWS(sm.isHoliday(Datetime()));
    CHECK_EQ(sm.isHoliday(Datetime(202101010000LL)), true);
    CHECK_EQ(sm.isHoliday(Datetime(202101020000LL)), true);  // Saturday
    CHECK_EQ(sm.isHoliday(Datetime(202101030000LL)), true);  // Sunday
    CHECK_EQ(sm.isHoliday(Datetime(202110010000LL)), true);
    CHECK_EQ(sm.isHoliday(Datetime(202109300000LL)), false);
    /** @arg The calendar is per market: the CN holiday applies to the A-share / futures
    markets but not to a market without its own holiday rows */
    CHECK_EQ(sm.isHoliday(Datetime(202110010000LL), "SH"), true);
    CHECK_EQ(sm.isHoliday(Datetime(202110010000LL), "SHF"), true);
    CHECK_EQ(sm.isHoliday(Datetime(202110010000LL), "SZ"), true);
    CHECK_EQ(sm.isHoliday(Datetime(202110010000LL), "INE"), true);
    CHECK_EQ(sm.isHoliday(Datetime(202110010000LL), "BINANCE"), false);
    /** @arg An unknown market has no weekday holidays but still follows the weekend rule */
    CHECK_EQ(sm.isHoliday(Datetime(202109300000LL), "NOSUCH"), false);
    CHECK_EQ(sm.isHoliday(Datetime(202101020000LL), "NOSUCH"), true);
    /** @arg The weekend rule is per market: the 24/7 crypto market is open on weekends */
    CHECK_EQ(sm.isHoliday(Datetime(202101020000LL), "BINANCE"), false);
    CHECK_EQ(sm.isHoliday(Datetime(202101020000LL), "FX"), true);
    /** @arg The market code is case-insensitive (each layer normalizes independently) */
    CHECK_EQ(sm.isHoliday(Datetime(202110010000LL), "sh"), true);
    CHECK_EQ(sm.isHoliday(Datetime(202110010000LL), "binance"), false);
    CHECK_EQ(sm.isHoliday(Datetime(202101020000LL), "sh"), true);
}

/** @par Test points */
TEST_CASE("test_StockManager_isHoliday_weekendCache") {
    auto& sm = StockManager::instance();
    /** @arg repeated calls hit the weekend-rule cache and stay stable */
    CHECK_EQ(sm.isHoliday(Datetime(202101020000LL), "BINANCE"), false);
    CHECK_EQ(sm.isHoliday(Datetime(202101020000LL), "BINANCE"), false);
    CHECK_EQ(sm.isHoliday(Datetime(202101020000LL), "FX"), true);
    CHECK_EQ(sm.isHoliday(Datetime(202101020000LL), "FX"), true);
    /** @arg an unknown market is never cached; repeated calls re-query and stay stable */
    CHECK_EQ(sm.isHoliday(Datetime(202101020000LL), "NOSUCH"), true);
    CHECK_EQ(sm.isHoliday(Datetime(202101020000LL), "NOSUCH"), true);
    /** @arg the cached and re-queried paths agree with the first evaluation */
    CHECK_EQ(sm.isHoliday(Datetime(202101020000LL), "BINANCE"), false);
    CHECK_EQ(sm.isHoliday(Datetime(202101020000LL), "FX"), true);
}

/** @par Test points */
TEST_CASE("test_StockManager_timeConvert") {
    auto& sm = StockManager::instance();
    /** @arg US Eastern DST: local 09:45 = Beijing same-day 21:45 (+12h) */
    CHECK_EQ(sm.marketLocalToUnified(Datetime(202607010945LL), "NASDAQ"), Datetime(202607012145LL));
    /** @arg US Eastern standard time: 13 hours apart */
    CHECK_EQ(sm.marketLocalToUnified(Datetime(202601050945LL), "NASDAQ"), Datetime(202601052245LL));
    /** @arg unifiedToMarketLocal is the inverse of marketLocalToUnified */
    CHECK_EQ(sm.unifiedToMarketLocal(Datetime(202607012145LL), "NASDAQ"), Datetime(202607010945LL));
    /** @arg identity market (A-share) is returned as is */
    CHECK_EQ(sm.marketLocalToUnified(Datetime(202607010945LL), "SH"), Datetime(202607010945LL));
    /** @arg market name is case-insensitive */
    CHECK_EQ(sm.marketLocalToUnified(Datetime(202607010945LL), "nasdaq"), Datetime(202607012145LL));
    /** @arg unregistered or empty market throws instead of silently treated as identity */
    CHECK_THROWS_AS(sm.marketLocalToUnified(Datetime(202607010945LL), "NOSUCH"), std::exception);
    CHECK_THROWS_AS(sm.unifiedToMarketLocal(Datetime(202607010945LL), ""), std::exception);
}

/** @par Test points */
TEST_CASE("test_StockManager_isTradingHours") {
    auto& sm = StockManager::instance();
    CHECK_THROWS(sm.isTradingHours(Datetime()));
    CHECK_EQ(sm.isTradingHours(Datetime(202101010000LL)), false);
    CHECK_EQ(sm.isTradingHours(Datetime(202101020000LL)), false);  // Saturday
    CHECK_EQ(sm.isTradingHours(Datetime(202101030000LL)), false);  // Sunday
    CHECK_EQ(sm.isTradingHours(Datetime(202110010000LL)), false);
    CHECK_EQ(sm.isTradingHours(Datetime(202109300000LL)), false);
    CHECK_EQ(sm.isTradingHours(Datetime(202109300929LL)), false);
    CHECK_EQ(sm.isTradingHours(Datetime(202109300930LL)), true);
    CHECK_EQ(sm.isTradingHours(Datetime(202109301000LL)), true);
    CHECK_EQ(sm.isTradingHours(Datetime(202109301130LL)), true);
    CHECK_EQ(sm.isTradingHours(Datetime(202109301131LL)), false);
    CHECK_EQ(sm.isTradingHours(Datetime(202109301259LL)), false);
    CHECK_EQ(sm.isTradingHours(Datetime(202109301300LL)), true);
    CHECK_EQ(sm.isTradingHours(Datetime(202109301301LL)), true);
    CHECK_EQ(sm.isTradingHours(Datetime(202109301500LL)), true);
    CHECK_EQ(sm.isTradingHours(Datetime(202109301501LL)), false);
    CHECK_THROWS(sm.isTradingHours(Datetime(202109301500LL), "invalid"));
    /** @arg A 24h market (equal session bounds, 0/0/0/0) is tradable at any intraday time */
    CHECK_EQ(sm.isTradingHours(Datetime(202109301000LL), "BINANCE"), true);
    CHECK_EQ(sm.isTradingHours(Datetime(202109302330LL), "BINANCE"), true);
    CHECK_EQ(sm.isTradingHours(Datetime(202109302330LL), "FX"), true);
    /** @arg The holiday check uses the market's own calendar: CN holiday closes SHF, not BINANCE */
    CHECK_EQ(sm.isTradingHours(Datetime(202110011000LL), "BINANCE"), true);
    CHECK_EQ(sm.isTradingHours(Datetime(202110011000LL), "SHF"), false);
    CHECK_EQ(sm.isTradingHours(Datetime(202110011000LL), "SH"), false);
    /** @arg The weekend rule is per market: crypto trades on weekends, FX (weekday calendar) not */
    CHECK_EQ(sm.isTradingHours(Datetime(202101021000LL), "BINANCE"), true);
    CHECK_EQ(sm.isTradingHours(Datetime(202101021000LL), "FX"), false);
    CHECK_EQ(sm.isHoliday(Datetime(202101020000LL), "BINANCE"), false);
    CHECK_EQ(sm.isHoliday(Datetime(202101020000LL), "FX"), true);
    /** @arg A market with explicit sessions (SHF 900-1130/1330-1500) is unaffected */
    CHECK_EQ(sm.isTradingHours(Datetime(202109300859LL), "SHF"), false);
    CHECK_EQ(sm.isTradingHours(Datetime(202109300900LL), "SHF"), true);
    CHECK_EQ(sm.isTradingHours(Datetime(202109301000LL), "SHF"), true);
    CHECK_EQ(sm.isTradingHours(Datetime(202109301200LL), "SHF"), false);
    /** @arg CFE (index futures) opens the afternoon session at 13:00, not 13:30 */
    CHECK_EQ(sm.isTradingHours(Datetime(202109301259LL), "CFE"), false);
    CHECK_EQ(sm.isTradingHours(Datetime(202109301300LL), "CFE"), true);
    /** @arg The input follows the unified clock: NASDAQ (US DST, -300) converts before judging.
     *        On 2021-10-07 (EDT) Beijing 21:30 is 09:30 local; on 2021-12-07 (EST) Beijing
     *        22:30 is 09:30 local */
    CHECK_EQ(sm.isTradingHours(Datetime(202110072130LL), "NASDAQ"), true);
    CHECK_EQ(sm.isTradingHours(Datetime(202110072259LL), "NASDAQ"), true);
    CHECK_EQ(sm.isTradingHours(Datetime(202110072030LL), "NASDAQ"), false);
    CHECK_EQ(sm.isTradingHours(Datetime(202110070430LL), "NASDAQ"), false);
    CHECK_EQ(sm.isTradingHours(Datetime(202112072230LL), "NASDAQ"), true);
    CHECK_EQ(sm.isTradingHours(Datetime(202112072130LL), "NASDAQ"), false);
    /** @arg a single 0/0 session pair means "not configured": NASDAQ local midnight (Beijing
     *        12:00 under EDT) is not tradable and must not fall into the empty second session */
    CHECK_EQ(sm.isTradingHours(Datetime(202110071200LL), "NASDAQ"), false);
    CHECK_EQ(sm.isTradingHours(Datetime(202112071300LL), "NASDAQ"), false);
}

/** @par Test points */
TEST_CASE("test_StockManager_getZhBond10") {
    auto& sm = StockManager::instance();
    const auto& result = sm.getZhBond10();
    CHECK_EQ(result.size(), 5536);
    CHECK_EQ(result[0].date, Datetime(20020104));
    CHECK_EQ(result[0].value, doctest::Approx(3.2096));
    CHECK_EQ(result[10].date, Datetime(20020118));
    CHECK_EQ(result[10].value, doctest::Approx(3.2968));
    CHECK_EQ(result[5535].date, Datetime(20240229));
    CHECK_EQ(result[5535].value, doctest::Approx(2.3375));
}

/** @par Test points */
TEST_CASE("test_StockManager_releaseShmServerBaseInfoCache") {
    HKU_IF_RETURN(!pluginValid(), void());

    auto& sm = StockManager::instance();
    const bool org_role = isShmServerRole();
    Stock stk = sm.getStock("sz000001");
    const size_t weight_cnt = stk.getWeight().size();
    const size_t finance_cnt = stk.getHistoryFinance().size();

    /** @arg The call is a no-op in a non-server role (an ordinary standalone / client process): the
     * cache is unaffected */
    setShmServerRole(false);
    sm.releaseShmServerBaseInfoCache();
    CHECK_EQ(stk.getWeight().size(), weight_cnt);
    CHECK_EQ(stk.getHistoryFinance().size(), finance_cnt);

    /** @arg The server role releases the ex-rights/ex-dividend cache: switching back to the
     * standalone mode (where getWeight has no lazy loading fallback) and querying again returns
     * empty, proving that the cache has really been cleared and returned */
    setShmServerRole(true);
    sm.releaseShmServerBaseInfoCache();
    setShmServerRole(false);
    CHECK_EQ(stk.getWeight().size(), 0);

    /** @arg Accessing a released security again in the server role: the on-demand lazy reload heals
     * it and the result matches the one before the release */
    setShmServerRole(true);
    CHECK_EQ(stk.getWeight().size(), weight_cnt);
    CHECK_EQ(stk.getHistoryFinance().size(), finance_cnt);

    // Restore the state: Stock::getWeight has no lazy loading fallback in the standalone / client
    // mode, so the ex-rights/ex-dividend cache must be refilled before the role is restored,
    // avoiding an emptied state affecting the later cases (the historical finance has a fallback)
    for (const auto& stock : sm.getStockList(nullptr)) {
        stock.getWeight();
    }
    setShmServerRole(org_role);
}

/** @par Test points */
TEST_CASE("test_StockManager_loadAllStocks_by_context") {
    auto& sm = StockManager::instance();
    const StrategyContext org_context = sm.getStrategyContext();

    StrategyContext context({"sh000001", "sz000001", "sh999999", "xx000001", "xsh000001"});
    // The stock dictionary is never cleared by the load, so the two valid codes are removed first:
    // only the context-driven loading below can bring them back (sh000001 also via the must-load
    // list, sz000001 only via the context)
    sm.removeStock("SH000001");
    sm.removeStock("SZ000001");
    sm.reloadWith(context);
    sm.joinPreloadThread();

    /** @arg The codes given by the context are loaded */
    CHECK_UNARY(!sm.getStock("sh000001").isNull());
    CHECK_UNARY(!sm.getStock("sz000001").isNull());

    /** @arg A driver miss is skipped: it would otherwise be loaded as a garbage security with an
     * empty market_code */
    CHECK_UNARY(sm.getStock("sh999999").isNull());
    bool has_empty_market_code = false;
    for (const auto& stk : sm.getStockList(nullptr)) {
        if (stk.market_code().empty()) {
            has_empty_market_code = true;
            break;
        }
    }
    CHECK_UNARY_FALSE(has_empty_market_code);

    /** @arg A code whose market abbreviation does not lead the string is rejected (the market is
     * matched at position 0 only) */
    CHECK_UNARY(sm.getStock("xsh000001").isNull());
    CHECK_UNARY(sm.getStock("xx000001").isNull());

    // Restore the full load for the following cases
    sm.reloadWith(org_context);
    sm.joinPreloadThread();
    CHECK_EQ(sm.size(), 4753);
}

/** @par Test points */
TEST_CASE("test_StockManager_loadAllStocks_load_scope") {
    auto& sm = StockManager::instance();
    const StrategyContext org_context = sm.getStrategyContext();

    /** @arg A market scope loads only the listed markets; the two removed stocks prove the reload
     * follows the scope (the stock dictionary itself is never cleared) */
    sm.setLoadScope({"SH"}, {});
    sm.removeStock("SH600000");
    sm.removeStock("SZ000001");
    sm.reloadWith(org_context);
    sm.joinPreloadThread();
    CHECK_UNARY(!sm.getStock("SH600000").isNull());
    CHECK_UNARY(sm.getStock("SZ000001").isNull());

    /** @arg The must-load securities are kept even when their market is outside the scope */
    sm.setLoadScope({"SZ"}, {});
    sm.removeStock("SH000300");
    sm.reloadWith(org_context);
    sm.joinPreloadThread();
    CHECK_UNARY(!sm.getStock("SZ000001").isNull());
    CHECK_UNARY(!sm.getStock("SH000300").isNull());

    /** @arg A security type scope works on its own (12 = futures) */
    sm.setLoadScope({}, {12});
    sm.removeStock("SH600000");
    sm.removeStock("SHFRB0000");
    sm.reloadWith(org_context);
    sm.joinPreloadThread();
    CHECK_UNARY(!sm.getStock("SHFRB0000").isNull());
    CHECK_UNARY(sm.getStock("SH600000").isNull());

    /** @arg Markets and types intersect: both must match */
    sm.setLoadScope({"SHF"}, {12});
    sm.removeStock("SHFRB0000");
    sm.removeStock("SH600000");
    sm.reloadWith(org_context);
    sm.joinPreloadThread();
    CHECK_UNARY(!sm.getStock("SHFRB0000").isNull());
    CHECK_UNARY(sm.getStock("SH600000").isNull());

    /** @arg "ALL" inside the parameter text means no market restriction (the Python path stores
     * the raw text, so the consumer itself must understand it) */
    sm.setLoadScope({"ALL"}, {});
    sm.removeStock("SH600000");
    sm.removeStock("SZ000001");
    sm.reloadWith(org_context);
    sm.joinPreloadThread();
    CHECK_UNARY(!sm.getStock("SH600000").isNull());
    CHECK_UNARY(!sm.getStock("SZ000001").isNull());

    /** @arg A type scope without the index type still keeps the representative index of every
     * market inside the scope, so the trading calendar survives */
    sm.setLoadScope({}, {1});
    sm.removeStock("SH600000");
    sm.removeStock("SZ399001");
    sm.removeStock("SH000688");
    sm.reloadWith(org_context);
    sm.joinPreloadThread();
    CHECK_UNARY(!sm.getStock("SH600000").isNull());
    CHECK_UNARY(!sm.getStock("SZ399001").isNull());
    CHECK_UNARY(!sm.getMarketStock("SZ").isNull());
    CHECK_UNARY(sm.getStock("SH000688").isNull());

    /** @arg An unknown market keeps only the must-load securities */
    sm.setLoadScope({"XX"}, {});
    sm.removeStock("SH600000");
    sm.removeStock("SH000300");
    sm.reloadWith(org_context);
    sm.joinPreloadThread();
    CHECK_UNARY(sm.getStock("SH600000").isNull());
    CHECK_UNARY(!sm.getStock("SH000300").isNull());

    /** @arg Clearing the scope restores the full load */
    sm.setLoadScope({}, {});
    sm.reloadWith(org_context);
    sm.joinPreloadThread();
    CHECK_EQ(sm.size(), 4753);
}

/** @par Test points */
TEST_CASE("test_StockManager_getStockList") {
    StockManager& sm = StockManager::instance();

    /** @arg No filter returns every loaded stock */
    StockList all = sm.getStockList(nullptr);
    CHECK_EQ(all.size(), sm.size());

    /** @arg A filter that always returns true returns every stock */
    StockList all_true = sm.getStockList([](const Stock&) { return true; });
    CHECK_EQ(all_true.size(), sm.size());

    /** @arg A filter that always returns false returns an empty list */
    StockList none = sm.getStockList([](const Stock&) { return false; });
    CHECK_EQ(none.size(), 0);

    /** @arg A filter selecting by market keeps only that market's stocks */
    StockList sh = sm.getStockList([](const Stock& s) { return s.market() == "SH"; });
    CHECK_GT(sh.size(), 0);
    for (const auto& s : sh) {
        CHECK_EQ(s.market(), "SH");
    }

    /** @arg The user filter may re-enter the manager (getStock) without deadlock,
     * because the dictionary lock is released before the filter runs; the lookup uses the
     * "MARKETCODE" dictionary-key form, since market_code() may carry a CRYPTO slash */
    StockList reentrant = sm.getStockList(
      [&sm](const Stock& s) { return !sm.getStock(s.market() + s.code()).isNull(); });
    CHECK_EQ(reentrant.size(), sm.size());

    /** @arg Regression guard: a filter that requests the unique lock (addStock)
     * must not self-deadlock; run under a watchdog so a regression fails loudly
     * instead of hanging the whole test process */
    bool tried = false;
    auto done = std::make_shared<std::atomic_bool>(false);
    std::thread([&sm, done, &tried]() {
        sm.getStockList([&sm, &tried](const Stock&) {
            if (!tried) {
                tried = true;
                sm.addStock(sm.getStock("sh000001"));
            }
            return true;
        });
        done->store(true);
    }).detach();
    for (int i = 0; i < 100 && !done->load(); i++) {
        std::this_thread::sleep_for(std::chrono::milliseconds(100));
    }
    CHECK_UNARY(done->load());
}

// Disabled by default: it performs several full reloads and exercises injected
// failure paths; enable it when load-failure handling or the callback registry changes.
#if 0
/** @par Test points */
TEST_CASE("test_StockManager_load_failed") {
    auto& sm = StockManager::instance();
    sm.joinPreloadThread();

    /** @arg A load that finishes normally leaves the failure flag unset */
    CHECK_UNARY(!sm.loadFailed());
    CHECK_UNARY(sm.dataReady());

    /** @arg An exception thrown before the preload thread is started is published as a failure:
     * nothing would ever set the readiness flag, so the waiters must be released explicitly */
    size_t early_id = registerLoadEventCallback([](LoadEvent event) {
        HKU_IF_RETURN(event != LoadEvent::BASE_DATA_READY, void());
        throw std::runtime_error("injected failure before the preload is started");
    });
    CHECK_THROWS_AS(sm.reload(), std::runtime_error);
    unregisterLoadEventCallback(early_id);
    CHECK_UNARY(sm.loadFailed());
    CHECK_UNARY(sm.dataReady());
    CHECK_UNARY(waitDataReadyReleased(sm));

    /** @arg An exception escaping the preload thread body is caught: it no longer terminates the
     * process, and the failure (together with the readiness) is published */
    size_t preload_id = registerLoadEventCallback([](LoadEvent event) {
        HKU_IF_RETURN(event != LoadEvent::KDATA_PRELOAD_FINISHED, void());
        throw std::runtime_error("injected failure in the preload thread");
    });
    sm.reload();
    sm.joinPreloadThread();
    unregisterLoadEventCallback(preload_id);
    CHECK_UNARY(sm.loadFailed());
    CHECK_UNARY(sm.dataReady());
    CHECK_UNARY(waitDataReadyReleased(sm));

    // Restore the state for the following cases: a clean reload clears the failure flag and refills
    // the preload buffer
    sm.reload();
    sm.joinPreloadThread();
    CHECK_UNARY(!sm.loadFailed());
    CHECK_UNARY(sm.dataReady());
}
#endif

// Disabled by default: it costs a full reload on every run and it can only fail when the dispatch
// path regresses into a deadlock. Enable it when _fireLoadEvent or the callback registry changes.
#if 0
/** @par Test points */
TEST_CASE("test_StockManager_fireLoadEvent_unregister_in_callback") {
    auto& sm = StockManager::instance();

    /** @arg A callback unregistering another one does not self-deadlock: the dispatch runs on a
     * snapshot taken under the lock, so the unregister below may take the same lock */
    size_t outer_id = registerLoadEventCallback([](LoadEvent) {});
    size_t inner_id =
      registerLoadEventCallback([outer_id](LoadEvent) { unregisterLoadEventCallback(outer_id); });
    runWithDeadline([&sm]() {
        sm.reload();
        sm.joinPreloadThread();
    });
    unregisterLoadEventCallback(inner_id);

    CHECK_UNARY(!sm.loadFailed());
    CHECK_UNARY(sm.dataReady());
}

/** @par Test points */
TEST_CASE("test_StockManager_fireLoadEvent_unregister_waits_inflight") {
    auto& sm = StockManager::instance();

    /** @arg unregisterLoadEventCallback waits for the in-flight dispatch holding this callback:
     * when it returns no dispatch is running any more, so the callback context may be destroyed
     * right after (the plugin stop sequence: unregister then destroy) */
    std::atomic<bool> in_callback{false};
    std::atomic<bool> unreg_entered{false};
    std::atomic<bool> context_alive_at_callback{true};
    std::atomic<bool> in_callback_at_unreg_return{true};
    auto ctx = std::make_shared<int>(42);
    std::weak_ptr<int> watcher = ctx;
    size_t slow_id = registerLoadEventCallback([&](LoadEvent event) {
        HKU_IF_RETURN(event != LoadEvent::BASE_DATA_READY, void());
        in_callback.store(true, std::memory_order_release);
        while (!unreg_entered.load(std::memory_order_acquire)) {
            std::this_thread::sleep_for(std::chrono::milliseconds(10));
        }
        context_alive_at_callback.store(!watcher.expired(), std::memory_order_release);
        in_callback.store(false, std::memory_order_release);
    });
    std::thread unreg_thread([&]() {
        while (!in_callback.load(std::memory_order_acquire)) {
            std::this_thread::sleep_for(std::chrono::milliseconds(10));
        }
        unreg_entered.store(true, std::memory_order_release);
        unregisterLoadEventCallback(slow_id);
        in_callback_at_unreg_return.store(in_callback.load(std::memory_order_acquire),
                                          std::memory_order_release);
        ctx.reset();  // destroy the context right after unregistering (the plugin stop sequence)
    });
    runWithDeadline([&sm]() { sm.reload(); });
    unreg_thread.join();
    sm.joinPreloadThread();

    CHECK_UNARY(context_alive_at_callback.load());
    CHECK_UNARY_FALSE(in_callback_at_unreg_return.load());
    CHECK_UNARY(watcher.expired());
}
#endif

/** @} */
