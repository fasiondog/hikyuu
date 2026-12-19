/*
 *  Copyright (c) 2026 hikyuu.org
 *
 *  Created on: 2026-12-19
 *      Author: fasiondog
 */

#pragma once

#include <cstdint>
#include <memory>
#include <string>
#include <unordered_map>

#include "hikyuu/DataType.h"
#include "hikyuu/trade_sys/system/SubSystemContext.h"
#include "hikyuu/trade_sys/system/SystemPart.h"
#include "hikyuu/trade_sys/system/TradeSuggestion.h"

namespace hku {

class KData;
class Stock;
class TradeManagerBase;
class System;
class MultiSystem;
class TradeRecord;

/** Neutral cause of a decision blocked or cut by the money manager or the market. */
enum class AttributionDecisionCause : uint16_t {
    None = 0,
    CashInsufficient = 1,
    MaxPosition = 2,
    LotSize = 3,
    Suspended = 4,
    LimitUp = 5,
    LimitDown = 6,
    TPlus1 = 7,
    MinTrade = 8,
    EvInvalid = 9,
    CnInvalid = 10,
    AfReject = 11,
    Delay = 12,
    DelayExceeded = 13,
};

/**
 * Runtime event hook of one system run. The plugin owns the recording format, the writer and
 * the run lifecycle: the core library only forwards events through this interface.
 */
class HKU_API AttributionRecorder {
public:
    virtual ~AttributionRecorder() = default;

    virtual uint32_t nodeId() const noexcept = 0;
    virtual uint64_t sysSn() const noexcept = 0;

    virtual void resetDecision() = 0;
    virtual uint16_t nextIntentId() = 0;
    virtual uint16_t lastIntentId() const noexcept = 0;
    virtual void setPendingIntentId(uint16_t intentId) = 0;
    virtual void clearPendingIntentId() = 0;
    virtual uint16_t takePendingIntentId() = 0;
    virtual void setLastDecisionCause(AttributionDecisionCause cause) = 0;
    virtual AttributionDecisionCause lastDecisionCause() const noexcept = 0;

    virtual uint16_t recordIntent(const Datetime& datetime, const Stock& stock, SystemPart from,
                                  double number, price_t price, bool shortSide,
                                  double resolved = 0.0) = 0;
    virtual void recordCut(const Datetime& datetime, const Stock& stock, double qtyIn,
                           double qtyOut, price_t price, bool shortSide,
                           AttributionDecisionCause cause, bool lotRound, uint16_t intentId) = 0;
    virtual void recordMoneyManagerTarget(const Datetime& datetime, const Stock& stock,
                                          double qtyLong, double qtyShort, bool stoploss) = 0;
    virtual void recordFill(const TradeRecord& record, double requested, price_t planPrice,
                            uint16_t intentId = 0) = 0;
    virtual void recordReject(const Datetime& datetime, const Stock& stock, double requested,
                              price_t price, bool shortSide, uint16_t intentId,
                              AttributionDecisionCause cause, bool decrease = false,
                              double resolved = 0.0) = 0;
    virtual void recordDelay(const Datetime& datetime, const Stock& stock, double requested,
                             price_t price, bool shortSide, uint16_t intentId, SystemPart from,
                             double resolved = 0.0, bool decrease = false) = 0;
    virtual void recordLotRound(const Datetime& datetime, const Stock& stock, double requested,
                                double rounded, price_t price, bool shortSide,
                                uint16_t intentId) = 0;
    virtual void recordGateExit(const Datetime& datetime, const Stock& stock, SystemPart part,
                                double held, bool shortSide, price_t price,
                                AttributionDecisionCause cause, uint16_t intentId) = 0;
    virtual void recordGateTarget(const Datetime& datetime, const Stock& stock) = 0;
    virtual void recordPathExit(const Datetime& datetime, const Stock& stock, double qtyLong,
                                double qtyShort, SystemPart from) = 0;

    virtual void finish(const KData& kdata, TradeManagerBase& tm) = 0;
};

/** Runtime hook of one aggregate run: owns the parent/leaf tree orchestration and closing. */
class HKU_API AttributionAggregateSession {
public:
    virtual ~AttributionAggregateSession() = default;

    virtual void recordParentTargets(const Datetime& date,
                                     const TradeSuggestionList& suggestions) = 0;
    virtual void recordParentLeg(const Datetime& date, const Stock& stock, price_t planPrice,
                                 bool shortSide, AttributionDecisionCause cause, double qtyIn,
                                 double qtyOut, bool cut, bool marketRefusal) = 0;
    virtual void recordAfRewrite(const Datetime& date, const TradeSuggestionList& before,
                                 const TradeSuggestionList& after) = 0;
    virtual void recordAfContext(const Datetime& date, const SubSystemContextList& contexts,
                                 const std::unordered_map<System*, price_t>* quotas = nullptr) = 0;
    virtual void finish(const KData& kdata) = 0;
};

/** Whether HIKYUU_DECISION_LEDGER switches the recorder on globally. */
HKU_API bool attributionDecisionLedgerEnvEnabled();

/** Open the run recorder of a standalone system; returns null when recording is off or refused. */
HKU_API std::shared_ptr<AttributionRecorder> createSystemAttributionRecorder(System& sys,
                                                                             const KData& kdata);

/** Open the aggregate run session; returns null when recording is off or refused. */
HKU_API std::shared_ptr<AttributionAggregateSession> createAggregateAttributionRecorder(
  MultiSystem& sys, const KData& kdata);

}  // namespace hku
