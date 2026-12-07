#!/usr/bin/env python
# -*- coding: utf-8 -*-
"""Import the daily bars of the US / HK indices worth tracking for A-share research.

The market representative index is mandatory: ``get_trading_calendar(query, market)``
reads the bars of ``Stock(market, market.code)``, so an empty calendar means the whole
market cannot be driven by ``System.run`` / the portfolio axis:

    HK     -> HSI   (^HSI)
    NASDAQ -> NDX   (^NDX)
    NYSE   -> DJI   (^DJI)

Only the DAY bars are written; WEEK / MONTH / QUARTER / HALFYEAR / YEAR are derived by
``update_index``. The k-line backend follows the ``[kdata]`` section of the ini file
(hdf5 / mysql / clickhouse); the baseinfo registration follows ``[baseinfo]``.

Usage::

    python -m hikyuu.data.import_us_hk_index
    python -m hikyuu.data.import_us_hk_index --indices "HK:HSI,NASDAQ:NDX,NYSE:DJI"
    python -m hikyuu.data.import_us_hk_index --indices "NASDAQ:NDX:^NDX:纳斯达克100"
    python -m hikyuu.data.import_us_hk_index --ini ~/.hikyuu/hikyuu.ini --datapath D:/stock
    python -m hikyuu.data.import_us_hk_index --dry-run

The index syntax is ``MARKET:CODE[:TICKER[:NAME]]``. The default list imports 9 indices;
the 3 market representative indices above are always required for the trading calendar.
yfinance is the primary source, akshare is the fallback (Yahoo has no HSTECH symbol).

Note: the HDF5 target directory must not be the one currently loaded by hikyuu.
Restart ``hikyuu_init()`` after the import for the new stocks to be visible.
"""

import argparse
import configparser
import os
import sqlite3
import sys

import pandas as pd

from hikyuu import Query

DEFAULT_INDICES = [
    # market, code, yfinance ticker, name
    ("HK", "HSI", "^HSI", "恒生指数"),
    ("HK", "HSCEI", "^HSCE", "恒生中国企业指数"),
    ("HK", "HSTECH", "HSTECH", "恒生科技指数"),
    ("NASDAQ", "NDX", "^NDX", "纳斯达克100指数"),
    ("NASDAQ", "IXIC", "^IXIC", "纳斯达克综合指数"),
    ("NASDAQ", "SOX", "^SOX", "费城半导体指数"),
    ("NYSE", "DJI", "^DJI", "道琼斯工业平均指数"),
    ("NYSE", "GSPC", "^GSPC", "标普500指数"),
    ("NYSE", "VIX", "^VIX", "芝加哥期权交易所波动率指数"),
]

MARKET_META = {
    "HK": dict(name="香港交易所", description="香港市场", index_code="HSI",
               open1=930, close1=1200, open2=1300, close2=1600,
               tz_offset_min=480, dst_rule=0, data_lag=0),
    "NASDAQ": dict(name="纳斯达克交易所", description="纳斯达克市场", index_code="NDX",
                   open1=930, close1=1600, open2=0, close2=0,
                   tz_offset_min=-300, dst_rule=1, data_lag=1),
    "NYSE": dict(name="纽约证券交易所", description="纽约市场", index_code="DJI",
                 open1=930, close1=1600, open2=0, close2=0,
                 tz_offset_min=-300, dst_rule=1, data_lag=1),
}

MARKET_TYPE = {"HK": 14, "NASDAQ": 15, "NYSE": 15}

# akshare fallback symbols, used when yfinance has no data (e.g. ^HSTECH is missing on Yahoo)
AKSHARE_FALLBACK = {
    ("HK", "HSI"): ("hk", "HSI"),
    ("HK", "HSCEI"): ("hk", "HSCEI"),
    ("HK", "HSTECH"): ("hk", "HSTECH"),
    ("NASDAQ", "NDX"): ("us", ".NDX"),
    ("NASDAQ", "IXIC"): ("us", ".IXIC"),
    ("NASDAQ", "SOX"): ("us", ".SOX"),
    ("NYSE", "DJI"): ("us", ".DJI"),
    ("NYSE", "GSPC"): ("us", ".INX"),
    ("NYSE", "VIX"): ("us", ".VIX"),
}

# Indices absent from Yahoo Finance: query akshare first to avoid a guaranteed 404
AKSHARE_FIRST = {("HK", "HSTECH")}

TYPE_META = {
    14: dict(precision=2, tick=0.01, tick_value=0.01, min_trade=1, max_trade=1000000, desc="港股"),
    15: dict(precision=2, tick=0.01, tick_value=0.01, min_trade=1, max_trade=1000000, desc="美股"),
}


def _clickhouse_http_port(cfg, section):
    """clickhouse_connect speaks HTTP, while the ini port is the native TCP port (9000)."""
    http_port = cfg.getint(section, "http_port", fallback=0)
    if http_port:
        return http_port
    native = cfg.getint(section, "port", fallback=9000)
    return native if native not in (0, 9000) else 8123


class BaseInfo:
    """Minimal baseinfo writer covering the sqlite3 / mysql / clickhouse layouts."""

    def __init__(self, cfg):
        self.backend = cfg.get("baseinfo", "type", fallback="sqlite3").strip().lower()
        self.ph = "?"
        self.conn = None
        if self.backend == "sqlite3":
            db = cfg.get("baseinfo", "db", fallback="").strip()
            if not db:
                raise RuntimeError("[baseinfo] 缺少 db（sqlite3 库文件路径）")
            db = os.path.abspath(os.path.expanduser(db))
            if not os.path.exists(db):
                raise RuntimeError(f"baseinfo 库不存在: {db}")
            self.conn = sqlite3.connect(db)
        elif self.backend == "mysql":
            import pymysql
            self.ph = "%s"
            self.conn = pymysql.connect(
                host=cfg.get("baseinfo", "host", fallback="127.0.0.1"),
                port=cfg.getint("baseinfo", "port", fallback=3306),
                user=cfg.get("baseinfo", "usr", fallback="root"),
                password=cfg.get("baseinfo", "pwd", fallback=""),
                database=cfg.get("baseinfo", "db", fallback="hku_base"),
                charset="utf8mb4",
            )
        elif self.backend == "clickhouse":
            import clickhouse_connect
            http_port = _clickhouse_http_port(cfg, "baseinfo")
            if http_port != cfg.getint("baseinfo", "port", fallback=9000):
                print(f"[提示] clickhouse baseinfo 使用 HTTP 端口 {http_port}（ini 的 port 为原生协议端口）")
            self.conn = clickhouse_connect.get_client(
                host=cfg.get("baseinfo", "host", fallback="127.0.0.1"),
                port=http_port,
                username=cfg.get("baseinfo", "usr", fallback="default"),
                password=cfg.get("baseinfo", "pwd", fallback=""),
            )
        else:
            raise RuntimeError(f"不支持的 baseinfo 类型: {self.backend}")

    @staticmethod
    def _lit(value):
        """Inline a literal for the clickhouse branch (only internal constants are used)."""
        if isinstance(value, str):
            return "'" + value.replace("'", "''") + "'"
        return str(value)

    def query(self, sql, params=()):
        if self.backend == "clickhouse":
            res = self.conn.query(sql)
            return [dict(zip(res.column_names, row)) for row in res.result_rows]
        cur = self.conn.cursor()
        cur.execute(sql, params)
        names = [d[0] for d in cur.description]
        return [dict(zip(names, row)) for row in cur.fetchall()]

    def execute(self, sql, params=()):
        if self.backend == "clickhouse":
            self.conn.command(sql)
            return
        cur = self.conn.cursor()
        cur.execute(sql, params)

    def commit(self):
        if self.backend != "clickhouse":
            self.conn.commit()

    def close(self):
        try:
            self.conn.close()
        except Exception:
            pass

    def columns(self, table):
        if self.backend == "sqlite3":
            rows = self.query(f"pragma table_info(`{table}`)")
            return {r["name"] for r in rows}
        if self.backend == "mysql":
            rows = self.query(f"show columns from `{table}`")
            return {list(r.values())[0] for r in rows}
        rows = self.query(f"describe table `hku_base`.`{table}`")
        return {r["name"] for r in rows}

    def get_market(self, market):
        market = market.upper()
        if self.backend == "clickhouse":
            rows = self.query(f"select * from `hku_base`.`market` where `market`={self._lit(market)}")
        else:
            rows = self.query(f"select * from `market` where `market`={self.ph}", (market,))
        return rows[0] if rows else None

    def add_market(self, market):
        meta = MARKET_META[market]
        cols = ["market", "name", "description", "code", "lastDate",
                "openTime1", "closeTime1", "openTime2", "closeTime2"]
        vals = [market, meta["name"], meta["description"], meta["index_code"], 19900101,
                meta["open1"], meta["close1"], meta["open2"], meta["close2"]]
        if {"tz_offset_min", "dst_rule", "data_lag"} <= self.columns("market"):
            cols += ["tz_offset_min", "dst_rule", "data_lag"]
            vals += [meta["tz_offset_min"], meta["dst_rule"], meta["data_lag"]]
        else:
            print("[警告] market 表缺少时区三列，注册后请手工 ALTER/UPDATE（见设计文档 W1'）")

        if self.backend == "clickhouse":
            sql = "insert into `hku_base`.`market` ({}) values ({})".format(
                ",".join(f"`{c}`" for c in cols), ",".join(self._lit(v) for v in vals))
        else:
            marketid = self.query("select coalesce(max(`marketid`),0)+1 as mid from `market`")[0]["mid"]
            cols = ["marketid"] + cols
            vals = [marketid] + vals
            sql = "insert into `market` ({}) values ({})".format(
                ",".join(f"`{c}`" for c in cols), ",".join([self.ph] * len(vals)))
        self.execute(sql, vals)

    def has_stock_type(self, type_id):
        if self.backend == "clickhouse":
            rows = self.query(f"select 1 as x from `hku_base`.`stocktypeinfo` "
                              f"where `type`={int(type_id)} limit 1")
        else:
            rows = self.query(f"select 1 as x from `stocktypeinfo` where `id`={self.ph}", (type_id,))
        return bool(rows)

    def add_stock_type(self, type_id):
        meta = TYPE_META[type_id]
        if self.backend == "clickhouse":
            sql = ("insert into `hku_base`.`stocktypeinfo` "
                   "(`type`,`precision`,`tick`,`tickValue`,`minTradeNumber`,`maxTradeNumber`,`description`) "
                   "values ({},{},{},{},{},{},{})").format(
                int(type_id), meta["precision"], meta["tick"], meta["tick_value"],
                meta["min_trade"], meta["max_trade"], self._lit(meta["desc"]))
        else:
            sql = ("insert into `stocktypeinfo` (`id`,`type`,`precision`,`tick`,`tickValue`,"
                   "`minTradeNumber`,`maxTradeNumber`,`description`) values ({})").format(
                ",".join([self.ph] * 8))
            self.execute(sql, (type_id, type_id, meta["precision"], meta["tick"], meta["tick_value"],
                               meta["min_trade"], meta["max_trade"], meta["desc"]))
            return
        self.execute(sql)

    def has_stock(self, market, code):
        if self.backend == "clickhouse":
            rows = self.query(f"select 1 as x from `hku_base`.`stock` "
                              f"where `market`={self._lit(market)} and `code`={self._lit(code)} limit 1")
        else:
            rows = self.query(
                f"select 1 as x from `stock` s join `market` m on s.marketid=m.marketid "
                f"where m.market={self.ph} and s.code={self.ph}", (market, code))
        return bool(rows)

    def add_stock(self, market, code, name):
        type_id = MARKET_TYPE[market]
        if self.backend == "clickhouse":
            sql = ("insert into `hku_base`.`stock` "
                   "(`market`,`code`,`name`,`type`,`valid`,`startDate`,`endDate`) "
                   "values ({},{},{},{},1,19900101,99999999)").format(
                self._lit(market), self._lit(code), self._lit(name), type_id)
        else:
            sql = ("insert into `stock` (`marketid`,`code`,`name`,`type`,`valid`,`startDate`,`endDate`) "
                   "select `marketid`,{},{},{},1,19900101,99999999 from `market` where `market`={}").format(
                self.ph, self.ph, self.ph, self.ph)
            self.execute(sql, (code, name, type_id, market))
            return
        self.execute(sql)


def parse_indices(text):
    """Parse ``MARKET:CODE[:TICKER[:NAME]]`` list; fall back to DEFAULT_INDICES."""
    if not text or not text.strip():
        return list(DEFAULT_INDICES)

    known = {(m, c): (t, n) for m, c, t, n in DEFAULT_INDICES}
    result = []
    for item in text.split(","):
        item = item.strip()
        if not item:
            continue
        fields = item.split(":")
        if len(fields) < 2:
            raise ValueError(f"无法解析指数: {item}（格式 MARKET:CODE[:TICKER[:NAME]]）")
        market = fields[0].strip().upper()
        code = fields[1].strip().upper()
        if market not in MARKET_TYPE:
            raise ValueError(f"不支持的市场: {market}（仅支持 {', '.join(sorted(MARKET_TYPE))}）")
        ticker, name = known.get((market, code), ("^" + code, code))
        if len(fields) >= 3 and fields[2].strip():
            ticker = fields[2].strip()
        if len(fields) >= 4 and fields[3].strip():
            name = fields[3].strip()
        result.append((market, code, ticker, name))
    return result


def check_calendar_axis(base, indices):
    """Warn when a market representative index is not covered by the import list."""
    for market in sorted({m for m, _, _, _ in indices}):
        row = base.get_market(market)
        code = (row or {}).get("code") or MARKET_META[market]["index_code"]
        if not any(m == market and c == code for m, c, _, _ in indices):
            print(f"[警告] {market} 的日历轴指数为 {code}，不在导入清单内，"
                  f"该市场 get_trading_calendar 仍为空")


def ensure_market(base, market):
    meta = MARKET_META[market]
    row = base.get_market(market)
    if row is not None:
        if str(row.get("code", "")).strip().upper() != meta["index_code"]:
            print(f"[警告] 市场 {market} 已存在但代表指数为 {row.get('code')}，"
                  f"与默认 {meta['index_code']} 不一致，日历轴请以库内为准")
        tz = row.get("tz_offset_min")
        dst = row.get("dst_rule")
        if tz is not None and (int(tz) != meta["tz_offset_min"] or int(dst or 0) != meta["dst_rule"]):
            print(f"[警告] 市场 {market} 时区为 {tz}/{dst}/{row.get('data_lag')}，"
                  f"预期 {meta['tz_offset_min']}/{meta['dst_rule']}/{meta['data_lag']}，请按需 UPDATE")
        return
    base.add_market(market)
    print(f"[新增] 市场 {market} ({meta['name']})，代表指数 {meta['index_code']}")


def ensure_stock_type(base, type_id):
    if base.has_stock_type(type_id):
        return
    base.add_stock_type(type_id)
    print(f"[新增] 证券类型 {type_id} ({TYPE_META[type_id]['desc']})")


def ensure_stock(base, market, code, name):
    if base.get_market(market) is None:
        raise RuntimeError(f"市场 {market} 未注册，无法登记证券 {code}")
    if base.has_stock(market, code):
        return
    base.add_stock(market, code, name)
    print(f"[新增] 证券 {market}{code} {name} (type={MARKET_TYPE[market]})")


def resolve_datapath(cfg, args):
    if args.datapath:
        return os.path.abspath(os.path.expanduser(args.datapath))
    if cfg.has_section("kdata"):
        for key, value in cfg.items("kdata"):
            value = value.strip()
            if key.lower().endswith("_day") and value:
                return os.path.dirname(os.path.abspath(os.path.expanduser(value)))
    datadir = cfg.get("hikyuu", "datadir", fallback="").strip()
    if datadir:
        return os.path.abspath(os.path.expanduser(datadir))
    raise RuntimeError("无法确定 HDF5 数据目录，请使用 --datapath 指定")


def create_importer(cfg, args, markets):
    """Build the importer matching the [kdata] backend. Returns (importer, backend, datapath)."""
    from hikyuu import KDataToClickHouseImporter, KDataToHdf5Importer, KDataToMySQLImporter

    backend = cfg.get("kdata", "type", fallback="hdf5").strip().lower()
    if backend in ("hdf5", "h5"):
        datapath = resolve_datapath(cfg, args)
        importer = KDataToHdf5Importer()
        ok = importer.set_config(datapath, markets, ["DAY"])
        if not ok:
            raise RuntimeError("set_config 失败：检查目录可写权限 / import2hdf5 插件")
        return importer, "hdf5", datapath

    host = cfg.get("kdata", "host", fallback="127.0.0.1")
    port = cfg.getint("kdata", "port", fallback=0)
    usr = cfg.get("kdata", "usr", fallback="")
    pwd = cfg.get("kdata", "pwd", fallback="")
    if backend == "mysql":
        importer = KDataToMySQLImporter()
        ok = importer.set_config(host, port or 3306, usr or "root", pwd, "hku_base")
    elif backend == "clickhouse":
        importer = KDataToClickHouseImporter()
        ok = importer.set_config(host, port or 9000, usr or "default", pwd, "hku_base")
    else:
        raise RuntimeError(f"不支持的数据后端: {backend}（SQLite 无导入插件，请改用 hdf5/mysql/clickhouse）")
    if not ok:
        raise RuntimeError(f"set_config 失败：检查 {backend} 连接 / import2{backend[:2]} 插件")
    return importer, backend, None


def ensure_kdata_keys(ini_path, datapath, markets):
    """Append the missing {market}_day keys to the [kdata] section (hdf5 only)."""
    with open(ini_path, "r", encoding="utf-8", newline="") as f:
        text = f.read()
    lines = text.splitlines(keepends=True)
    nl = "\r\n" if "\r\n" in text else "\n"

    start = None
    end = len(lines)
    for i, line in enumerate(lines):
        title = line.strip()
        if title.startswith("[") and title.endswith("]"):
            if start is None and title.lower() == "[kdata]":
                start = i
            elif start is not None:
                end = i
                break

    wanted = [(f"{m.lower()}_day", os.path.join(datapath, f"{m.lower()}_day.h5").replace("\\", "/"))
              for m in markets]

    if start is None:
        if lines and not lines[-1].endswith(("\n", "\r")):
            lines[-1] += nl
        lines.append(f"[kdata]{nl}")
        lines.append(f"type = hdf5{nl}")
        missing = wanted
        end = len(lines)
    else:
        existing = set()
        for line in lines[start + 1:end]:
            head = line.strip()
            if "=" in head and not head.startswith((";", "#")):
                existing.add(head.split("=", 1)[0].strip().lower())
        missing = [(k, v) for k, v in wanted if k not in existing]

    if not missing:
        return
    # Keep the blank line that separates [kdata] from the next section
    insert_at = end
    if start is not None:
        while insert_at > start + 1 and not lines[insert_at - 1].strip():
            insert_at -= 1
    if insert_at and not lines[insert_at - 1].endswith(("\n", "\r")):
        lines[insert_at - 1] += nl
    lines[insert_at:insert_at] = [f"{key} = {value}{nl}" for key, value in missing]
    with open(ini_path, "w", encoding="utf-8", newline="") as f:
        f.write("".join(lines))
    print(f"[配置] 已补充 {ini_path} 的 [kdata] 键: {', '.join(k for k, _ in missing)}")


def _clean_bars(df, amount_scale=1.0):
    """Validate the raw bars and normalize them to the hikyuu API columns."""
    for col in ("open", "high", "low", "close"):
        if col not in df.columns:
            raise RuntimeError(f"缺少列 {col}")
        df[col] = pd.to_numeric(df[col], errors="coerce")
    if "volume" in df.columns:
        df["volume"] = pd.to_numeric(df["volume"], errors="coerce").fillna(0.0)
    else:
        df["volume"] = 0.0

    df = df.dropna(subset=["open", "high", "low", "close"])
    df = df[(df[["open", "high", "low", "close"]] > 0).all(axis=1)]
    df = df[df["high"] >= df[["open", "close"]].max(axis=1)]
    df = df[df["low"] <= df[["open", "close"]].min(axis=1)]
    df = df.drop_duplicates(subset="datetime").sort_values("datetime")

    # API convention: amount in ten-thousand yuan, volume kept at the source unit.
    # Index volume is the constituent aggregate, so the estimate has no economic meaning.
    estimate = df["close"] * df["volume"] / 10000.0
    if "amount" in df.columns:
        amount = pd.to_numeric(df["amount"], errors="coerce").fillna(0.0) * amount_scale
        df["amount"] = amount.where(amount > 0, estimate)
    else:
        df["amount"] = estimate
    return df[["datetime", "open", "high", "low", "close", "amount", "volume"]].reset_index(drop=True)


def _fetch_yfinance(ticker):
    try:
        import yfinance as yf
    except ImportError as e:
        raise RuntimeError("缺少 yfinance，请先 pip install yfinance") from e

    df = yf.download(ticker, period="max", interval="1d", auto_adjust=False,
                     actions=False, progress=False, threads=False)
    if df is None or df.empty:
        raise RuntimeError("yfinance 返回空数据")

    if isinstance(df.columns, pd.MultiIndex):
        df.columns = [c[0] for c in df.columns]
    df = df.reset_index()

    date_col = next((c for c in df.columns if pd.api.types.is_datetime64_any_dtype(df[c])), None)
    if date_col is None:
        raise RuntimeError(f"无法识别日期列: {list(df.columns)}")

    dates = pd.to_datetime(df[date_col])
    if dates.dt.tz is not None:
        # Keep the exchange local wall clock: day bars use the trading day label
        dates = dates.dt.tz_localize(None)
    df["datetime"] = dates.dt.normalize()
    df = df.rename(columns=lambda c: str(c).strip().lower())
    return _clean_bars(df)


def _fetch_akshare(market, code):
    """Fallback source; e.g. ^HSTECH has no data on Yahoo Finance."""
    try:
        import akshare as ak
    except ImportError as e:
        raise RuntimeError("缺少 akshare，请先 pip install akshare") from e

    kind, symbol = AKSHARE_FALLBACK.get((market, code),
                                        ("hk", code) if market == "HK" else ("us", "." + code))
    if kind == "hk":
        func = getattr(ak, "index_hk_daily_sina", None) or ak.stock_hk_index_daily_sina
    else:
        func = getattr(ak, "index_us_daily_sina", None) or ak.index_us_stock_sina

    df = func(symbol=symbol)
    if df is None or df.empty:
        raise RuntimeError(f"akshare({symbol}) 返回空数据")

    df = df.rename(columns={"日期": "date", "开盘价": "open", "最高价": "high", "最低价": "low",
                            "收盘价": "close", "成交量": "volume", "成交额": "amount"})
    df = df.rename(columns=lambda c: str(c).strip().lower())
    if "date" not in df.columns:
        raise RuntimeError(f"无法识别日期列: {list(df.columns)}")
    df["datetime"] = pd.to_datetime(df["date"]).dt.normalize()
    return _clean_bars(df, amount_scale=0.0001)  # akshare amount is in yuan


def fetch_bars(ticker, market=None, code=None):
    """Download the full daily history, yfinance first and akshare as the fallback."""
    errors = []
    if market and code and (market, code) in AKSHARE_FIRST:
        sources = [("akshare", lambda: _fetch_akshare(market, code)),
                   ("yfinance", lambda: _fetch_yfinance(ticker))]
    else:
        sources = [("yfinance", lambda: _fetch_yfinance(ticker))]
        if market and code:
            sources.append(("akshare", lambda: _fetch_akshare(market, code)))
    for name, func in sources:
        try:
            return func()
        except Exception as e:  # noqa: BLE001 - fall through to the next source
            errors.append(f"{name}: {e}")
    raise RuntimeError("; ".join(errors))


def import_index(importer, market, code, bars):
    from hikyuu import df_to_krecords

    last = importer.get_last_datetime(market, code, Query.DAY)
    if not last.is_null():
        last_ymd = last.number // 10000
        ymd = bars["datetime"].dt.strftime("%Y%m%d").astype("int64")
        bars = bars[ymd > last_ymd]
    if bars.empty:
        return 0

    ks = df_to_krecords(bars, ["datetime", "open", "high", "low", "close", "amount", "volume"])
    importer.add_krecord_list(market, code, ks, Query.DAY)
    importer.update_index(market, code, Query.DAY)
    return len(ks)


def parse_args(argv=None):
    parser = argparse.ArgumentParser(
        description="用 yfinance 导入 A 股参考价值较大的美股 / 港股指数日线（含市场代表指数）")
    parser.add_argument("--ini", default="~/.hikyuu/hikyuu.ini", help="hikyuu.ini 路径")
    parser.add_argument("--indices", default="",
                        help="逗号分隔的 MARKET:CODE[:TICKER[:NAME]]，缺省导入内置 9 个指数")
    parser.add_argument("--datapath", default="", help="HDF5 数据目录（缺省按 ini 推导）")
    parser.add_argument("--dry-run", action="store_true", help="只下载并统计，不写 baseinfo 与 K 线")
    return parser.parse_args(argv)


def main(argv=None):
    args = parse_args(argv)
    ini_path = os.path.abspath(os.path.expanduser(args.ini))
    if not os.path.exists(ini_path):
        print(f"[错误] 未找到配置文件: {ini_path}", file=sys.stderr)
        return 1

    cfg = configparser.ConfigParser()
    cfg.read(ini_path, encoding="utf-8")

    try:
        indices = parse_indices(args.indices)
        markets = sorted({m for m, _, _, _ in indices})
    except ValueError as e:
        print(f"[错误] {e}", file=sys.stderr)
        return 1

    try:
        base = BaseInfo(cfg)
    except Exception as e:  # noqa: BLE001 - surface a readable message instead of a traceback
        print(f"[错误] 连接 baseinfo 失败: {e}", file=sys.stderr)
        return 1
    try:
        check_calendar_axis(base, indices)
        if not args.dry_run:
            for market in markets:
                ensure_market(base, market)
                ensure_stock_type(base, MARKET_TYPE[market])
            for market, code, _, name in indices:
                ensure_stock(base, market, code, name)
            base.commit()
    finally:
        base.close()

    importer = None
    if not args.dry_run:
        try:
            importer, backend, datapath = create_importer(cfg, args, markets)
        except RuntimeError as e:
            print(f"[错误] {e}", file=sys.stderr)
            return 1
        if backend == "hdf5":
            ensure_kdata_keys(ini_path, datapath, markets)
        if not cfg.getboolean("preload", "day", fallback=True):
            print("[提示] [preload] day = False，导入后需启动加载日线才能回读")

    failures = []
    total = 0
    for market, code, ticker, name in indices:
        try:
            bars = fetch_bars(ticker, market, code)
            if args.dry_run:
                print(f"[预览] {market}{code} {name} ({ticker}): {len(bars)} 根 "
                      f"{bars['datetime'].iloc[0].date()} ~ {bars['datetime'].iloc[-1].date()}")
                continue
            count = import_index(importer, market, code, bars)
            total += count
            last = importer.get_last_datetime(market, code, Query.DAY)
            print(f"[完成] {market}{code} {name}: 新增 {count} 根，最新 {last}")
        except Exception as e:  # noqa: BLE001 - one bad ticker must not stop the rest
            failures.append(f"{market}{code}({ticker}): {e}")
            print(f"[失败] {market}{code} {name} ({ticker}): {e}")

    if args.dry_run:
        print("\n预览完成（--dry-run，未写入任何数据）")
    else:
        print(f"\n导入完成，共写入 {total} 条日线。请重启 hikyuu_init() 后校验：")
        print("  sm = StockManager.instance()")
        print("  sm.get_trading_calendar(Query(0, ktype=Query.DAY), 'NASDAQ')  # 非空即可用")
        print("  sm['NASDAQNDX'].get_kdata(Query(0, ktype=Query.DAY)).to_df()")

    if failures:
        print("\n以下指数失败，可稍后重跑本脚本（自动增量）：")
        for item in failures:
            print(f"  - {item}")
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
