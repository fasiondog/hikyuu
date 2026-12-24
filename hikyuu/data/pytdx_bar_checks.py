"""Exceptional TDX minute formats. No writes to ClickHouse, no network retries."""
from collections import defaultdict
from datetime import datetime, timezone, timedelta
from decimal import Decimal
from pathlib import Path
import json
import math
import os

CN = timezone(timedelta(hours=8))
FIELDS = ("open", "high", "low", "close", "amount", "vol")


class Rejected(ValueError):
    def __init__(self, row, reason):
        self.row = row
        super().__init__(reason)


class MissingProof(Rejected):
    pass


class PartialImport(RuntimeError):
    def __init__(self, summary, written):
        self.written = written
        super().__init__(summary)


def describe(row):
    if not isinstance(row, dict):
        return "无可解析记录"

    def field(k):
        v = row.get(k)
        return v if isinstance(v, (int, float, Decimal)) else None
    try:
        at = datetime(*(field(k) for k in ("year", "month", "day")),
                      field("hour") or 0, field("minute") or 0).strftime("%Y-%m-%d %H:%M")
    except (ValueError, TypeError, OverflowError):
        at = "异常时间 " + " ".join(str(field(k)) for k in ("year", "month", "day", "hour", "minute"))
    return at + " " + " ".join(f"{k}={field(k)}" for k in FIELDS)


def audit(symbol, kind, state, detail, **items):
    path = Path.home() / ".hikyuu" / "logs" / "bar-import"
    path.mkdir(mode=0o700, parents=True, exist_ok=True)
    now = datetime.now(CN)
    name = path / f"{now:%Y%m%d}-{os.getpid()}.jsonl"
    record = dict(time=now.isoformat(), symbol=symbol, period=kind, status=state,
                  detail=detail, **items)
    line = json.dumps(record, ensure_ascii=False, allow_nan=False)
    with os.fdopen(os.open(name, os.O_WRONLY | os.O_CREAT | os.O_APPEND, 0o600),
                   "a", encoding="utf-8") as out:
        out.write(line + "\n")
        out.flush()
        os.fsync(out.fileno())


def grid(step, start=False):
    shift = 0 if start else step
    return [x+i+shift for x in (570, 780) for i in range(0, 120, step)]


def facts(db, symbol, dt, at):
    epoch = int(datetime(*dt, tzinfo=CN).timestamp())
    identity = f"market='{symbol[:2]}' AND code='{symbol[2:]}'"
    settings = {"readonly": 1, "max_threads": 1, "max_execution_time": 20}
    day = db.query("SELECT toUInt32(date),open,high,low,close,amount,volume "
                   f"FROM hku_data.day_k WHERE {identity} AND date=toDateTime({epoch}) LIMIT 2",
                   settings=settings).result_rows
    line = db.query("SELECT toUInt32(date),price,vol FROM hku_data.timeline "
                    f"WHERE {identity} AND date>=toDateTime({epoch}) AND date<toDateTime({epoch+86400}) "
                    "ORDER BY date LIMIT 241", settings=settings).result_rows
    if not day or len(line) < 240:
        raise MissingProof(at, f"缺少独立依据 日线 {len(day)} 分时 {len(line)}/240")
    if len(day) != 1 or day[0][0] != epoch or [x[0] for x in line] != [
            epoch + 60*i for i in grid(1, True)]:
        raise Rejected(at, "日线或分时日期、数量、时刻冲突")
    return day[0][1:], line


def zero_clock(db, symbol, kind, stype, dt, rows, at):
    step = int(kind[0])
    expected = [780 if m == 690 else m for m in grid(step)]
    # The historical /100 timeline decoder reports verified listed funds at 10x.
    # The type, exchange, code family, both independent feeds and the complete clock must agree.
    fund = (len(symbol) == 8 and symbol[2:].isascii() and symbol[2:].isdigit() and
            ((stype == 4 and symbol.startswith(("SH501", "SH502", "SZ16"))) or
             (stype == 5 and symbol.startswith("SZ159"))))
    if (symbol[:2] not in ("SH", "SZ") or (stype not in (1, 8, 9) and not fund) or
            [r["hour"]*60 + r["minute"] for r in rows] != expected):
        raise Rejected(at, "13:00 仅接受完整零成交日的 11:30 占位")
    price = at["close"]
    # pytdx.helper.get_volume(0) in the alternate decoder is exactly 2**-127.
    for r in rows:
        if (any(r[k] != price for k in FIELDS[:4]) or
                any(r[k] not in (0, 2.0**-127) for k in FIELDS[4:])):
            raise Rejected(r, "13:00 占位日有成交或价格不恒定")
    day, line = facts(db, symbol, dt, at)
    raw_price = price * 1000
    milli = round(raw_price)
    if abs(raw_price - milli) > 2 * math.ulp(raw_price):
        raise Rejected(at, "价格精度超过千分之一")
    line_price = milli * 10 if fund else milli
    if milli <= 0 or tuple(day) != (milli,)*4+(0, 0) or any(
            p != line_price or v != 0 for _, p, v in line):
        raise Rejected(at, "13:00 占位与日线或分时价格、量额不符")
    return dict(at, hour=11, minute=30, datetime=f"{dt[0]:04}-{dt[1]:02}-{dt[2]:02} 11:30")


def index_close(db, symbol, kind, stype, dt, row):
    # Only a single tick on the closing index bar can be corroborated.
    gap = Decimal(str(row["close"])) - Decimal(str(row["high"]))
    if (symbol[:2] != "SH" or stype != 2 or kind not in ("1MIN", "5MIN") or
            (row["hour"], row["minute"]) != (15, 0) or gap != Decimal("0.01")):
        raise Rejected(row, "最高价低于收盘价，无法核实该记录")
    day, line = facts(db, symbol, dt, row)
    close = Decimal(str(row["close"]))*1000
    if not (day[1] >= day[3] == close == line[-1][1] >= day[2] > 0 and
            day[4] >= row["amount"] > 0 and row["vol"] > 0 and line[-1][2] > 0):
        raise Rejected(row, "指数收盘与日线或分时不符")
    return dict(row, high=row["close"])


def validate_page(code, kind, exchange, rows, cutoff, previous):
    """Check identity, transport order and types before any per-day normalization."""

    for r in rows:
        try:
            if r.get("code", code) != code or r.get("market", exchange) != exchange:
                raise Rejected(r, "返回代码与请求不符")
            dt = (r["year"], r["month"], r["day"])
            h, m = (0, 0) if kind == "DAY" else (r["hour"], r["minute"])
            when = datetime(*dt, h, m)
            ts = ((when.year*100 + when.month)*100 + when.day)*10000 + h*100 + m
            if ts <= previous or ts > cutoff:
                raise Rejected(r, "时间乱序或越界")
            previous = ts
            if not all(math.isfinite(r[k]) for k in FIELDS):
                raise Rejected(r, "无效数值")
            if not (0 < r["low"] <= min(r["open"], r["close"]) and
                    r["high"] >= r["open"] and r["vol"] >= 0 and r["amount"] >= 0):
                raise Rejected(r, "无效价格或成交量额")
            if kind == "DAY" and r["close"] > r["high"]:
                raise Rejected(r, "日线收盘高于最高价")
            if kind != "DAY":
                minute = h*60 + m
                if minute != 780 and (not (570 < minute <= 690 or 780 < minute <= 900)
                                      or minute % int(kind[0])):
                    raise Rejected(r, "分钟线时间与周期不符")
                if minute == 780 and (r["vol"] not in (0, 2.0**-127) or
                                      r["amount"] not in (0, 2.0**-127)):
                    raise Rejected(r, "13:00 有实际成交，不可作为占位")
            if "_verified_zero" in r:
                raise Rejected(r, "无效外部标记")
        except Rejected:
            raise
        except (AttributeError, KeyError, ValueError, OverflowError, TypeError) as exc:
            raise Rejected(r, "记录字段异常 " + type(exc).__name__) from exc
    return previous


def checked(db, market, code, stype, kind, rows):
    if kind == "DAY":
        return rows, []
    groups = defaultdict(list)
    for r in rows:
        groups[r["year"], r["month"], r["day"]].append(r)
    normalized, changes = [], []
    symbol = market+code
    for dt, part in groups.items():
        shifted = any(r["hour"] == 13 and r["minute"] == 0 for r in part)
        for r in part:
            minute = r["hour"]*60 + r["minute"]
            try:
                if minute == 780:
                    new = zero_clock(db, symbol, kind, stype, dt, part, r)
                elif r["high"] < r["close"]:
                    new = index_close(db, symbol, kind, stype, dt, r)
                else:
                    new = r
            except Rejected:
                raise
            except Exception as exc:
                raise Rejected(r, "独立证据读取失败 " + type(exc).__name__) from exc
            if new is not r:
                changes.append((describe(r), describe(new)))
            if shifted:
                new = dict(new, _verified_zero=True)
            normalized.append(new)
    return normalized, changes


class LocalPages:
    """A second proof pass reads the very same responses, never the supplier."""

    def __init__(self, pages, anchor):
        self.pages = iter(pages)
        self.anchor = anchor
        self.client = None

    def read(self, *request):
        expected, result = next(self.pages)
        if request != expected:
            raise RuntimeError("复核请求身份改变")
        return result

    get_index_bars = get_security_bars = read

    def disconnect(self):
        pass


class WaitForFacts(Exception):
    def __init__(self, pages, anchor):
        self.replay = LocalPages(pages, anchor)
        super().__init__("等日线和分时入库后核对留存回包")


def read_pages(api, get_bars, prepare, params, kind, cutoff, n, step, recent_first):
    """Read each offset once. Never commit an earlier page before a later failure."""
    category, exchange, code = params
    pages = []
    previous = 0
    indexes = range(n + 1) if recent_first else range(n, -1, -1)
    for i in indexes:
        offset = i * 800
        if offset > 65535:
            raise Rejected(None, f"分页偏移量超出范围 offset={offset}")
        req = category, exchange, code, offset, step
        try:
            prepare(api)
            page = get_bars(*req)
        except Exception as exc:
            reason = getattr(exc, 'original_exception', None) or exc
            raise Rejected(None, f"{type(reason).__name__} offset={offset}") from exc
        if not isinstance(page, list) or len(page) > step:
            raise Rejected(None, f"请求或解包失败 offset={offset}")
        if not page and previous and not recent_first:
            raise Rejected(None, f"中途空页 offset={offset}")
        previous = validate_page(code, kind, exchange, page, cutoff, 0 if recent_first else previous)
        if recent_first and pages and page:
            first_newer = pages[-1][1][0]
            validate_page(code, kind, exchange, [first_newer], cutoff, previous)
        pages.append((req, page))
        if recent_first and len(page) < step:
            break
    ordered = reversed(pages) if recent_first else pages
    return pages, [row for _, page in ordered for row in page]


def empty_index_reason(db, market, code, cutoff):
    """A current daily bar requires minute evidence, even on initial load."""
    today = datetime.strptime(str(cutoff // 10000), '%Y%m%d').replace(tzinfo=CN)
    query = ("SELECT 1 FROM hku_data.day_k "
             f"WHERE market='{market}' AND code='{code}' "
             f"AND date=toDateTime({int(today.timestamp())}) LIMIT 1")
    try:
        day = db.query(query, settings={"readonly": 1, "max_threads": 1,
                                        "max_execution_time": 20}).result_rows
    except Exception as exc:
        raise Rejected(None, "核对当日日线失败 " + type(exc).__name__) from exc
    if day:
        raise Rejected(None, "指数已有当日日线，分钟线最近一页返回空，未补齐")
    return "首次导入指数分钟线，最近一页为空，未查到当日日线，无行情可写"
