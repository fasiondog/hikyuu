"""Backtrader engine: EMA cross strategy on pandas data converted from hikyuu KData."""

import gc
import math
import statistics
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import common as C  # noqa: E402


def _to_bt_df(kd):
    import pandas as pd

    df = kd.to_df()
    df["datetime"] = pd.to_datetime(df["datetime"])
    df = df.set_index("datetime")[["open", "high", "low", "close", "volume"]].astype(float)
    return df


def prepare(max_stocks, cost=False, curve=False, perf=False, dividends=False):
    t0 = time.perf_counter()
    hk, stocks, kdata_list, _calendar, meta = C.load_universe(max_stocks)
    load_sec = time.perf_counter() - t0

    t1 = time.perf_counter()
    dfs = [_to_bt_df(kd) for kd in kdata_list]
    sizes = [C.min_trade_unit(st) for st in stocks]
    max_shares = [C.max_order_shares(st) for st in stocks]
    import pandas as pd

    events = None
    if dividends:
        events = [
            [
                (pd.Timestamp(date_text).date(), bonus, gift, suogu)
                for date_text, bonus, gift, suogu in C.stock_weight_events(hk, st)
            ]
            for st in stocks
        ]
    convert_sec = time.perf_counter() - t1
    return {
        "dfs": dfs,
        "sizes": sizes,
        "max_shares": max_shares,
        "events": events,
        "dividends": bool(dividends),
        "cost": bool(cost),
        "curve": bool(curve),
        "perf": bool(perf),
    }, meta, load_sec, convert_sec


def _make_ema_class(bt):
    class EmaSeedFirst(bt.Indicator):
        """Recursive EMA seeded with the first close, matching hikyuu EMA / pandas ewm."""

        lines = ("ema",)
        params = (("period", 12),)

        def __init__(self):
            self.addminperiod(1)

        def next(self):
            alpha = 2.0 / (1.0 + self.p.period)
            if len(self) == 1:
                self.lines.ema[0] = self.data[0]
            else:
                prev = self.lines.ema[-1]
                self.lines.ema[0] = prev + alpha * (self.data[0] - prev)

        def once(self, start, end):
            alpha = 2.0 / (1.0 + self.p.period)
            darray = self.data.array
            larray = self.lines.ema.array
            prev = darray[0]
            larray[0] = prev
            for i in range(1, end):
                prev = prev + alpha * (darray[i] - prev)
                larray[i] = prev

    return EmaSeedFirst


def _round_tick(value):
    return math.floor(value * 100.0 + 0.5 + 1e-9) / 100.0


def _make_strategy(bt):
    ema_cls = _make_ema_class(bt)

    class EmaCrossStrategy(bt.Strategy):
        params = (
            ("fast", C.EMA_FAST),
            ("slow", C.EMA_SLOW),
            ("cost", False),
            ("min_lot", C.LOT_SIZE),
            ("max_shares", None),
            ("events", None),
        )

        def __init__(self):
            self.fast = ema_cls(self.data.close, period=self.p.fast)
            self.slow = ema_cls(self.data.close, period=self.p.slow)
            self.order = None
            self.pending = None
            self.fills = 0
            self.round_trips = 0
            self.event_ptr = 0
            self.buy_date = None

        def notify_order(self, order):
            if order.status == order.Completed:
                self.fills += 1
                if order.isbuy():
                    self.buy_date = self.data.datetime.date(0)
            if order.status in (order.Completed, order.Canceled, order.Margin, order.Rejected):
                self.order = None

        def notify_trade(self, trade):
            if trade.isclosed:
                self.round_trips += 1

        def _apply_dividends(self):
            # Apply the ex-rights/ex-dividend events dated (buy_date, today] before today's
            # open orders, mirroring hikyuu TradeManager::updateWithWeight semantics.
            if self.p.events is None:
                return
            pos = self.broker.getposition(self.data)
            if pos.size <= 0.0 or self.buy_date is None:
                return
            events = self.p.events
            today = self.data.datetime.date(0)
            while self.event_ptr < len(events) and events[self.event_ptr][0] <= today:
                ev_date, bonus, gift, suogu = events[self.event_ptr]
                self.event_ptr += 1
                if ev_date <= self.buy_date:
                    continue
                if bonus != 0.0:
                    amount = _round_tick(pos.size * bonus * 0.1)
                    if amount != 0.0:
                        self.broker.add_cash(amount)
                if gift != 0.0:
                    old = pos.size
                    new = old + (old / 10.0) * gift
                    pos.size = new
                    if old > 0.0:
                        pos.price = pos.price * old / new
                        self._adjust_open_trade(new)
                if suogu > 0.0:
                    old = pos.size
                    scaled = old * suogu
                    if scaled < old:
                        new = float(math.ceil(scaled))
                    elif scaled > old:
                        new = float(math.floor(scaled))
                    else:
                        new = old
                    if new != old and new > 0.0:
                        pos.size = new
                        pos.price = pos.price * old / new
                        self._adjust_open_trade(new)

        def _adjust_open_trade(self, new_size):
            # Keep the open Trade's size/price consistent with the gifted/scaled position so
            # the subsequent all-out sale closes the trade exactly (notify_trade/metrics).
            trades_by_id = self._trades.get(self.data)
            if not trades_by_id:
                return
            for trade_list in trades_by_id.values():
                for trade in trade_list:
                    if trade.isopen and trade.size:
                        old = trade.size
                        trade.price = trade.price * old / new_size
                        trade.size = new_size

        def _exec_price(self, side):
            op = float(self.data.open[0])
            hi = float(self.data.high[0])
            lo = float(self.data.low[0])
            if self.p.cost:
                raw = (
                    op * (1.0 + C.SLIPPAGE_RATE)
                    if side == "buy"
                    else op * (1.0 - C.SLIPPAGE_RATE)
                )
            else:
                raw = op
            return min(max(_round_tick(raw), lo), hi)

        def next(self):
            if self.pending is not None or self.order is not None or len(self) < 2:
                return
            fast0, slow0 = self.fast[0], self.slow[0]
            fast1, slow1 = self.fast[-1], self.slow[-1]
            # Unified T+1 execution: signal at close T, order submitted and filled at T+1 open.
            if not self.position:
                if fast1 < slow1 and fast0 > slow0:
                    self.pending = "buy"
            elif fast1 > slow1 and fast0 < slow0:
                self.pending = "sell"

        def next_open(self):
            self._apply_dividends()
            if self.pending is None or self.order is not None:
                return
            side = self.pending
            self.pending = None
            if side == "buy":
                if self.position:
                    return
                price = self._exec_price("buy")
                cash = float(self.broker.getcash())
                pct = C.all_in_percent(bool(self.p.cost))
                lot = self.p.min_lot
                number = int(cash * pct / price / lot) * lot
                if self.p.max_shares is not None:
                    number = min(number, int(self.p.max_shares))
                if number > 0:
                    self.order = self.buy(size=number)
            elif self.position:
                self.order = self.sell(size=self.position.size)

    return EmaCrossStrategy


def _make_broker(bt):
    from backtrader.brokers import BackBroker

    class TickBroker(BackBroker):
        """Round fills to A-share 0.01 tick and clamp to the bar range (like hikyuu)."""

        def _execute(self, order, ago=None, price=None, cash=None, position=None, dtcoc=None):
            if ago is not None and price is not None:
                price = _round_tick(price)
                try:
                    high = float(order.data.high[0])
                    low = float(order.data.low[0])
                    price = min(max(price, low), high)
                except (IndexError, TypeError, ValueError):
                    pass
            # The all-in sizing matches hikyuu's exact-price sizing; a float product such as
            # 95000 * 5.19 can exceed cash by ~1e-10 and trigger a spurious Margin rejection.
            # cover_both: the pseudo-execution in check_submitted (ago is None) and real fills.
            if order.isbuy():
                p = price
                if p is None:
                    try:
                        p = float(order.data.open[0])
                        high = float(order.data.high[0])
                        low = float(order.data.low[0])
                        p = min(max(_round_tick(p), low), high)
                    except (IndexError, TypeError, ValueError):
                        p = None
                if p is not None:
                    comminfo = self.getcommissioninfo(order.data)
                    size = order.executed.remsize
                    need = comminfo.getoperationcost(size, p) + comminfo.getcommission(size, p)
                    base = self.cash if cash is None else cash
                    if base < need <= base + 1e-6:
                        if cash is None:
                            self.cash = need
                        else:
                            cash = need
            return super()._execute(
                order, ago=ago, price=price, cash=cash, position=position, dtcoc=dtcoc
            )

    return TickBroker


def _run_df(
    bt,
    strategy_cls,
    df,
    cost=False,
    curve=False,
    perf=False,
    min_lot=C.LOT_SIZE,
    max_shares=None,
    events=None,
):
    # cheat_on_open lets next_open() size the all-in order with the T+1 open price before
    # the broker executes it on the same bar
    cerebro = bt.Cerebro(stdstats=False, cheat_on_open=True)
    cerebro.setbroker(_make_broker(bt)())
    cerebro.adddata(bt.feeds.PandasData(dataname=df, openinterest=None))
    cerebro.addstrategy(
        strategy_cls,
        cost=bool(cost),
        min_lot=min_lot,
        max_shares=max_shares,
        events=events,
    )
    if curve:
        # Asset-curve scenario: backtrader's native Value observer records the broker
        # portfolio value every bar inside cerebro.run().
        cerebro.addobserver(bt.observers.Value)
    if perf:
        # Performance scenario: backtrader's native analyzers accumulate the returns,
        # trade, drawdown, Sharpe and return statistics inside cerebro.run().
        cerebro.addanalyzer(bt.analyzers.PyFolio, _name="pf")
        cerebro.addanalyzer(bt.analyzers.TradeAnalyzer, _name="ta")
        cerebro.addanalyzer(bt.analyzers.DrawDown, _name="dd")
        cerebro.addanalyzer(bt.analyzers.SharpeRatio, _name="sharpe")
        cerebro.addanalyzer(bt.analyzers.Returns, _name="returns")
    cerebro.broker.setcash(C.INIT_CASH)
    if cost:
        cerebro.broker.setcommission(commission=C.COMMISSION_RATE)
        cerebro.broker.set_slippage_perc(
            perc=C.SLIPPAGE_RATE,
            slip_open=True,
            slip_limit=True,
            slip_match=True,
            slip_out=True,
        )
    else:
        cerebro.broker.setcommission(commission=0.0)
    strategy = cerebro.run()[0]
    if curve:
        # Materialize the observer line into the per-account curve inside the timed region
        obs = strategy.observers.getbyname("value")
        strategy.bench_curve = [
            float(v) for v in obs.lines.value.get(size=len(obs.lines.value))
        ]
    if perf:
        # Materialize the analyzer results inside the timed region
        strategy.bench_perf = {
            name: strategy.analyzers.getbyname(name).get_analysis()
            for name in ("pf", "ta", "dd", "sharpe", "returns")
        }
    return cerebro, strategy


def run_once(prepared):
    import backtrader as bt

    strategy_cls = _make_strategy(bt)
    cost = prepared.get("cost", False)
    curve = prepared.get("curve", False)
    perf = prepared.get("perf", False)
    events_list = prepared.get("events") or [None] * len(prepared["dfs"])
    caps = prepared.get("max_shares") or [None] * len(prepared["dfs"])
    fills = 0
    round_trips = 0
    equity = 0.0
    perf_list = []
    for df, size, cap, events in zip(prepared["dfs"], prepared["sizes"], caps, events_list):
        cerebro, strategy = _run_df(
            bt,
            strategy_cls,
            df,
            cost,
            curve,
            perf,
            min_lot=size,
            max_shares=cap,
            events=events,
        )
        fills += strategy.fills
        round_trips += strategy.round_trips
        equity += float(cerebro.broker.getvalue())
        if perf:
            perf_list.append(strategy.bench_perf)
    if perf:
        prepared["perf_stats"] = perf_list
    return {"fills": fills, "round_trips": round_trips, "final_equity": equity}


def extract_metrics(prepared, metrics):
    return metrics


def warmup(prepared):
    import backtrader as bt

    strategy_cls = _make_strategy(bt)
    if prepared["dfs"]:
        events_list = prepared.get("events") or [None] * len(prepared["dfs"])
        _run_df(
            bt,
            strategy_cls,
            prepared["dfs"][0],
            prepared.get("cost", False),
            prepared.get("curve", False),
            prepared.get("perf", False),
            min_lot=prepared["sizes"][0],
            max_shares=(prepared.get("max_shares") or [None])[0],
            events=events_list[0],
        )


def main():
    args = C.parse_engine_args("Backtrader EMA cross benchmark")
    prepared, meta, load_sec, convert_sec = prepare(
        args.stocks,
        cost=args.cost,
        curve=args.curve,
        perf=args.perf,
        dividends=args.dividends,
    )
    payload = C.common_result_fields(
        meta,
        args.mode,
        load_sec,
        convert_sec,
        cost=args.cost,
        curve=args.curve,
        perf=args.perf,
    )
    payload["engine"] = "backtrader"
    import backtrader as bt

    payload["backtrader_version"] = bt.__version__
    payload["engine_dividends"] = bool(args.dividends)

    if args.mode == "speed":
        warmup(prepared)
        gc.collect()
        times = []
        artifacts = None
        for _ in range(args.repeats):
            t0 = time.perf_counter()
            artifacts = run_once(prepared)
            times.append(time.perf_counter() - t0)
            gc.collect()
        payload.update(extract_metrics(prepared, artifacts))
        payload["times"] = times
        payload["median_sec"] = statistics.median(times)
        payload["min_sec"] = min(times)
        payload["max_sec"] = max(times)
    else:
        warmup(prepared)
        artifacts, baseline, peak = C.measure_peak_rss(lambda: run_once(prepared))
        payload.update(extract_metrics(prepared, artifacts))
        payload["baseline_rss_mb"] = baseline / (1024 * 1024)
        payload["peak_rss_mb"] = peak / (1024 * 1024)
        payload["delta_rss_mb"] = (peak - baseline) / (1024 * 1024)

    C.emit_result(payload)


if __name__ == "__main__":
    main()
