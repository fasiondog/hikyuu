# coding:utf-8
#
# The MIT License (MIT)
#
# Copyright (c) 2010-2019 fasiondog/hikyuu
#
# Permission is hereby granted, free of charge, to any person obtaining a copy
# of this software and associated documentation files (the "Software"), to deal
# in the Software without restriction, including without limitation the rights
# to use, copy, modify, merge, publish, distribute, sublicense, and/or sell
# copies of the Software, and to permit persons to whom the Software is
# furnished to do so, subject to the following conditions:
#
# The above copyright notice and this permission notice shall be included in all
# copies or substantial portions of the Software.
#
# THE SOFTWARE IS PROVIDED "AS IS", WITHOUT WARRANTY OF ANY KIND, EXPRESS OR
# IMPLIED, INCLUDING BUT NOT LIMITED TO THE WARRANTIES OF MERCHANTABILITY,
# FITNESS FOR A PARTICULAR PURPOSE AND NONINFRINGEMENT. IN NO EVENT SHALL THE
# AUTHORS OR COPYRIGHT HOLDERS BE LIABLE FOR ANY CLAIM, DAMAGES OR OTHER
# LIABILITY, WHETHER IN AN ACTION OF CONTRACT, TORT OR OTHERWISE, ARISING FROM,
# OUT OF OR IN CONNECTION WITH THE SOFTWARE OR THE USE OR OTHER DEALINGS IN THE
# SOFTWARE.

import os
import socket
import struct
import sys
import threading
import time
from collections import OrderedDict
from concurrent import futures
from pytdx.hq import TdxHq_API
from pytdx.config.hosts import hq_hosts
from hikyuu.util import hku_trace, hku_warn, hku_info, hku_error

try:
    from pytdx.parser.setup_commands import SetupCmd3
except ImportError:
    # 非官方 pytdx 变体可能缺少该类，此时降级为 pytdx 原始行为，不影响数据导入
    SetupCmd3 = None
    hku_warn("pytdx.parser.setup_commands.SetupCmd3 not found, skip protocol adaptation")

try:
    # Try to get the hosts configuration in the user directory
    import importlib
    config_path = "{}/.hikyuu".format(os.path.expanduser('~'))
    host_file = f"{config_path}/hosts.py"
    if os.path.exists(host_file):
        if config_path not in sys.path:
            sys.path.append(config_path)
        tmp = importlib.import_module(f'hosts')
        hq_hosts = tmp.hq_hosts
except:
    pass


# pytdx 连接初始化报文 SetupCmd3 的可用版本集合（参见 hikyuu issue #524）。
# 不同时期通达信客户端的初始化报文不同，旧报文会导致日K请求失败
# （TdxFunctionCallError: unpack requires a buffer of 4 bytes）。
# 不修改 pytdx 安装文件，运行时替换 SetupCmd3 的报文进行适配；
# 不同服务器可能要求不同的报文，故版本按服务器探测并随搜索结果返回，不做持久化。
PYTDX_SETUP_CMD3_VERSIONS = OrderedDict((
    # 2026-10 版通达信客户端报文，优先使用
    ('202610',
     '0c031899000120002000db0fb9fabdf0d6a4c8af000000f628f440000000000000000000000000000004'),
    # pytdx 1.72 原版报文，作为回退
    ('std',
     '0c031899000120002000db0fd5d0c9ccd6a4a8af0000008fc22540130000d500c9ccbdf0d7ea00000002'),
))

DEFAULT_SETUP_CMD3_VERSION = '202610'
_applied_setup_cmd3_version = DEFAULT_SETUP_CMD3_VERSION
_default_setup_cmd3_payload = PYTDX_SETUP_CMD3_VERSIONS[DEFAULT_SETUP_CMD3_VERSION]
# 探测时用于线程局部覆盖报文，使多台服务器可并发探测而互不干扰
_probe_tls = threading.local()


def _setup_with_payload(self):
    payload = getattr(_probe_tls, 'setup_cmd3_payload', None) or _default_setup_cmd3_payload
    self.send_pkg = bytearray.fromhex(payload)


def apply_pytdx_setup_cmd3(version):
    """设置默认的 SetupCmd3 初始化报文（不修改 pytdx 安装文件）。
    探测时可通过线程局部覆盖报文，不影响其他线程。pytdx 缺少 SetupCmd3 时不做处理，返回 None"""
    if SetupCmd3 is None:
        return None
    if version not in PYTDX_SETUP_CMD3_VERSIONS:
        raise ValueError(
            f"Unknown pytdx SetupCmd3 version: {version}, "
            f"candidates: {list(PYTDX_SETUP_CMD3_VERSIONS)}")
    SetupCmd3.setup = _setup_with_payload
    global _applied_setup_cmd3_version, _default_setup_cmd3_payload
    _default_setup_cmd3_payload = PYTDX_SETUP_CMD3_VERSIONS[version]
    _applied_setup_cmd3_version = version
    return version


def get_pytdx_setup_cmd3_version():
    """返回当前进程默认应用（最近一次 apply）的 SetupCmd3 版本标识"""
    return _applied_setup_cmd3_version


def probe_pytdx_setup_cmd3(ip, port, timeout=3, version=None):
    """探测指定服务器上日K请求是否可用（issue #524 的失败场景探针）。
    version 为 None 时使用默认报文版本；指定时仅在本线程生效，不影响其他线程"""
    if version is not None and version not in PYTDX_SETUP_CMD3_VERSIONS:
        raise ValueError(f"Unknown pytdx SetupCmd3 version: {version}")
    _probe_tls.setup_cmd3_payload = PYTDX_SETUP_CMD3_VERSIONS[version] if version is not None else None
    api = TdxHq_API()
    try:
        if not api.connect(ip, port, time_out=timeout):
            return False
        # 探针使用日K请求（category 9），旧报文的失败恰恰发生在日K请求上
        return bool(api.get_security_bars(9, 0, '000001', 0, 1))
    except Exception:
        return False
    finally:
        _probe_tls.setup_cmd3_payload = None
        try:
            api.close()
        except Exception:
            pass


def _reachable_hosts(hosts, timeout=1):
    """并发做 TCP 可达性快筛，返回可达主机（保持原始顺序）"""
    def _check(host):
        try:
            with socket.create_connection(host, timeout=timeout):
                return True
        except OSError:
            return False

    if not hosts:
        return []

    with futures.ThreadPoolExecutor(max_workers=16) as executor:
        flags = list(executor.map(_check, hosts))
    return [host for host, ok in zip(hosts, flags) if ok]


def detect_pytdx_setup_cmd3_version(ip, port, timeout=1):
    """在指定服务器上逐个尝试各版本 SetupCmd3 报文，
    返回首个通过日K探测的版本标识，全部失败返回 None"""
    if SetupCmd3 is None:
        return None
    for version in PYTDX_SETUP_CMD3_VERSIONS:
        if probe_pytdx_setup_cmd3(ip, port, timeout, version):
            hku_trace("pytdx SetupCmd3 version '{}' works on {}:{}", version, ip, port)
            return version
    return None


# 安装 SetupCmd3 报文分发（默认使用 202610 报文，各线程可临时覆盖）
apply_pytdx_setup_cmd3(DEFAULT_SETUP_CMD3_VERSION)


def _fixed_pytdx_get_volume(ivol):
    """按 IEEE 754 小端 float32 解码，替代 pytdx get_volume 的错误手写实现。"""
    return struct.unpack('<f', struct.pack('<I', ivol))[0]


def apply_pytdx_volume_fix():
    """替换 pytdx.helper 及已加载 parser 模块中的 get_volume 引用。"""
    import pytdx.helper
    orig = pytdx.helper.get_volume
    if getattr(orig, '_hku_fixed', False):
        return
    _fixed_pytdx_get_volume._hku_fixed = True
    pytdx.helper.get_volume = _fixed_pytdx_get_volume
    for name, module in list(sys.modules.items()):
        if name.startswith('pytdx') and getattr(module, 'get_volume', None) is orig:
            module.get_volume = _fixed_pytdx_get_volume


apply_pytdx_volume_fix()


def to_pytdx_market(market):
    """转换为pytdx的market"""
    pytdx_market = {'SZ': 0, 'SH': 1, 'BJ': 2}
    return pytdx_market[market.upper()]


def ping(ip, port=7709, multithread=False, timeout=1):
    api = TdxHq_API(multithread=multithread)
    success = False
    starttime = time.time()
    success = False
    try:
        if api.connect(ip, port, time_out=timeout):
            # x = api.get_security_count(0)
            # x = api.get_index_bars(7, 1, '000001', 800, 100)
            x = api.get_security_bars(7, 0, '000001', 800, 100)
            if x:
                success = True
            api.close()
    except Exception as e:
        print(e)
        pass
    endtime = time.time()
    return (success, endtime - starttime, ip, port)


def search_best_tdx():
    """搜索可用的通达信行情服务器。
    返回 [(success, elapsed, ip, port, version), ...]，其中 version 为该服务器
    可用的 SetupCmd3 报文版本，后续连接该服务器时应先应用对应版本"""
    hosts = [(host[1], host[2]) for host in hq_hosts]
    reachable = _reachable_hosts(hosts, timeout=1)

    # 并发逐服务器探测可用报文版本（不同服务器可能要求不同版本）
    def probe_host(host):
        ip, port = host
        starttime = time.time()
        version = detect_pytdx_setup_cmd3_version(ip, port)
        if version is None:
            return None
        return (True, time.time() - starttime, ip, port, version)

    with futures.ThreadPoolExecutor(max_workers=16) as executor:
        x = [i for i in executor.map(probe_host, reachable) if i is not None]
    x.sort(key=lambda item: item[1])

    # 校验 host 是否存在错误，取同样数据，相同结果最多的集合
    values = {}
    for host in x:
        apply_pytdx_setup_cmd3(host[4])
        api = TdxHq_API(multithread=False)
        if api.connect(host[2], host[3]):
            ret = api.get_security_bars(9, 0, '159915', 0, 1)
            if ret and len(ret) > 0:
                values.setdefault(ret[0]['close'], []).append(host)
            api.close()
    # 校验逐个 apply 会覆盖进程全局默认，结束后恢复
    apply_pytdx_setup_cmd3(DEFAULT_SETUP_CMD3_VERSION)

    ret = []
    for _, host in values.items():
        if len(host) > len(ret):
            ret = host
    return ret


class TdxHqApiPool:
    """按 host 列表轮换重连的 pytdx 行情接口。

    hosts 支持 search_best_tdx() 返回的 (ok, elapsed, ip, port, version) 形式，
    也支持 (ip, port, version) 和 (ip, port)。无版本信息的 host 会先调用
    detect_pytdx_setup_cmd3_version 探测可用 SetupCmd3 报文并缓存，探测失败时回退默认 202610 报文。
    接口方法与 TdxHq_API 保持一致，可直接作为 api 参数传入数据导入函数；
    请求发生传输失败（超时、异常、对端断开等）时自动切换到下一个 host 重连并重试当前请求。
    """

    def __init__(self, hosts, multithread=False):
        self._hosts = [self._normalize_host(host) for host in (hosts or [])]
        if not self._hosts:
            raise ValueError("hosts must not be empty")
        self._multithread = multithread
        self._index = 0
        self._api = None

    @staticmethod
    def _normalize_host(host):
        if isinstance(host, dict):
            return host["ip"], host["port"], host.get("version")
        host = tuple(host)
        if len(host) >= 5:
            return host[2], host[3], host[4]
        if len(host) == 3:
            return host[0], host[1], host[2]
        if len(host) == 2:
            return host[0], host[1], None
        raise ValueError(f"invalid host entry: {host!r}")

    @property
    def hosts(self):
        return list(self._hosts)

    @property
    def host_count(self):
        return len(self._hosts)

    @property
    def connected(self):
        return self._api is not None

    @property
    def ip(self):
        return self._api.ip if self._api is not None else None

    @property
    def port(self):
        return self._api.port if self._api is not None else None

    def _connect_current(self):
        for _ in range(len(self._hosts)):
            ip, port, version = self._hosts[self._index]
            if version is None:
                # 版本未知时先探测可用 SetupCmd3 报文并缓存，探测失败回退默认 202610
                version = detect_pytdx_setup_cmd3_version(ip, port)
                if version is not None:
                    self._hosts[self._index] = (ip, port, version)
            apply_pytdx_setup_cmd3(version or DEFAULT_SETUP_CMD3_VERSION)
            api = TdxHq_API(multithread=self._multithread, raise_exception=True)
            try:
                if api.connect(ip, port):
                    self._api = api
                    hku_info("pytdx connected to {}:{}", ip, port)
                    return True
            except Exception as exc:
                hku_warn("pytdx connect {}:{} failed: {}", ip, port, exc)
            try:
                api.disconnect()
            except Exception:
                pass
            self._index = (self._index + 1) % len(self._hosts)
        return False

    def _disconnect_api(self):
        if self._api is not None:
            try:
                self._api.disconnect()
            except Exception:
                pass
            self._api = None

    def connect(self):
        self._disconnect_api()
        return self._connect_current()

    def rotate(self):
        """切换到下一个候选 host 并重连，全部失败返回 False。"""
        self._disconnect_api()
        self._index = (self._index + 1) % len(self._hosts)
        return self._connect_current()

    def disconnect(self):
        self._disconnect_api()

    close = disconnect

    def _call(self, method, *args, **kwargs):
        for _ in range(len(self._hosts)):
            if self._api is None and not self._connect_current():
                return None
            api = self._api
            sent_before = getattr(getattr(api, "client", None), "send_pkg_num", None)
            try:
                ret = getattr(api, method)(*args, **kwargs)
                failed = bool(getattr(api, "last_transaction_failed", False))
            except Exception as exc:
                orig = getattr(exc, "original_exception", None) or exc
                sent_after = getattr(getattr(api, "client", None), "send_pkg_num", None)
                if isinstance(orig, struct.error) and isinstance(sent_before, int) and sent_after == sent_before:
                    # 本地请求参数编码失败（未发送数据包），不是服务器故障，不切换 host
                    hku_error("pytdx {} invalid request on {}:{}: {}", method, api.ip, api.port, orig)
                    api.last_transaction_failed = False
                    return None
                hku_warn("pytdx {} failed on {}:{}: {}", method, api.ip, api.port, orig)
                failed = True
                ret = None
            if not failed:
                return ret
            hku_warn("pytdx {} failed on {}:{}, switch to next host", method, api.ip, api.port)
            self._disconnect_api()
            self._index = (self._index + 1) % len(self._hosts)
        return None

    def get_security_bars(self, category, market, code, start, count):
        return self._call("get_security_bars", category, market, code, start, count)

    def get_index_bars(self, category, market, code, start, count):
        return self._call("get_index_bars", category, market, code, start, count)

    def get_history_minute_time_data(self, market, code, date):
        return self._call("get_history_minute_time_data", market, code, date)

    def get_history_transaction_data(self, market, code, start, count, date):
        return self._call("get_history_transaction_data", market, code, start, count, date)


def pytdx_get_day_trans(api, pymarket, code, date):
    buf = []
    for i in range(21):
        x = api.get_history_transaction_data(pymarket, code, i * 2000, 2000,
                                             date)
        # x = api.get_transaction_data(TDXParams.MARKET_SZ, '000001', (9-i)*800, 800)
        if not x:
            break
        buf = x + buf
    return buf


if __name__ == '__main__':
    import time
    starttime = time.time()

    x = search_best_tdx()
    for i in x:
        print(i)
    print(len(x))
    print(len(hq_hosts))

    endtime = time.time()
    print("\nTotal time:")
    print("%.2fs" % (endtime - starttime))
    print("%.2fm" % ((endtime - starttime) / 60))
