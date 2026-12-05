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

import logging
import os
import socket
import time
from collections import OrderedDict
from concurrent import futures
from pytdx.hq import TdxHq_API
from pytdx.config.hosts import hq_hosts

logger = logging.getLogger(__name__)

try:
    from pytdx.parser.setup_commands import SetupCmd3
except ImportError:
    # 非官方 pytdx 变体可能缺少该类，此时降级为 pytdx 原始行为，不影响数据导入
    SetupCmd3 = None
    logger.warning("pytdx.parser.setup_commands.SetupCmd3 not found, skip protocol adaptation")

try:
    # Try to get the hosts configuration in the user directory
    import sys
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
# 探测出的版本持久化于 ~/.hikyuu/pytdx_protocol，
# 导入子进程在加载本模块时自动应用。
PYTDX_SETUP_CMD3_VERSIONS = OrderedDict((
    # pytdx 1.72 原版报文
    ('std',
     '0c031899000120002000db0fd5d0c9ccd6a4a8af0000008fc22540130000d500c9ccbdf0d7ea00000002'),
    # 2026-10 版通达信客户端报文（issue #524 中验证可用）
    ('202610',
     '0c031899000120002000db0fb9fabdf0d6a4c8af000000f628f440000000000000000000000000000004'),
))
PYTDX_PROTOCOL_CONFIG_FILE = os.path.expanduser('~') + '/.hikyuu/pytdx_protocol'
# 验证已保存/默认版本时最多探测的可达主机数（弱网/离线时避免逐主机超时拖慢启动）
PYTDX_PROBE_HOST_LIMIT = 5

_applied_setup_cmd3_version = None


def apply_pytdx_setup_cmd3(version):
    """运行时替换 pytdx 的 SetupCmd3 初始化报文（不修改 pytdx 安装文件）。
    当前 pytdx 缺少 SetupCmd3 时不做任何处理，返回 None"""
    if SetupCmd3 is None:
        return None
    if version not in PYTDX_SETUP_CMD3_VERSIONS:
        raise ValueError(
            f"Unknown pytdx SetupCmd3 version: {version}, "
            f"candidates: {list(PYTDX_SETUP_CMD3_VERSIONS)}")
    payload = PYTDX_SETUP_CMD3_VERSIONS[version]

    def _setup(self):
        self.send_pkg = bytearray.fromhex(payload)

    SetupCmd3.setup = _setup
    global _applied_setup_cmd3_version
    _applied_setup_cmd3_version = version
    return version


def get_pytdx_setup_cmd3_version():
    """返回当前进程已应用的 SetupCmd3 版本标识"""
    return _applied_setup_cmd3_version


def load_saved_pytdx_setup_cmd3_version():
    """读取持久化的 SetupCmd3 版本标识，无效或不存在时返回 None"""
    try:
        with open(PYTDX_PROTOCOL_CONFIG_FILE, 'r') as f:
            version = f.read().strip()
        if version in PYTDX_SETUP_CMD3_VERSIONS:
            return version
    except Exception:
        pass
    return None


def save_pytdx_setup_cmd3_version(version):
    """持久化 SetupCmd3 版本标识，供导入子进程在加载时应用"""
    if version not in PYTDX_SETUP_CMD3_VERSIONS:
        return
    try:
        os.makedirs(os.path.dirname(PYTDX_PROTOCOL_CONFIG_FILE), exist_ok=True)
        with open(PYTDX_PROTOCOL_CONFIG_FILE, 'w') as f:
            f.write(version)
    except Exception as e:
        logger.warning("Failed to save pytdx protocol version: %s", e)


def probe_pytdx_setup_cmd3(ip, port, timeout=3):
    """以当前已应用的 SetupCmd3 版本探测日K请求是否可用（issue #524 的失败场景探针）"""
    api = TdxHq_API()
    try:
        if not api.connect(ip, port, time_out=timeout):
            return False
        # 探针使用日K请求（category 9），旧报文的失败恰恰发生在日K请求上
        return bool(api.get_security_bars(9, 0, '000001', 0, 1))
    except Exception:
        return False
    finally:
        try:
            api.close()
        except Exception:
            pass


def _reachable_hosts(hosts, timeout=1, max_count=None):
    """并发做 TCP 可达性快筛，返回可达主机（保持原始顺序）。
    避免按配置顺序截断导致遗漏排在后面的可用服务器"""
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
    ret = [host for host, ok in zip(hosts, flags) if ok]
    return ret if max_count is None else ret[:max_count]


def _detect_from_reachable(reachable, timeout=3, max_hosts=3, skip_version=None):
    """在已确认可达的主机上逐个尝试各版本 SetupCmd3 报文。
    skip_version 用于跳过刚验证失败的版本，避免重复探测必然失败的目标"""
    for ip, port in reachable[:max_hosts]:
        for version in PYTDX_SETUP_CMD3_VERSIONS:
            if version == skip_version:
                continue
            apply_pytdx_setup_cmd3(version)
            if probe_pytdx_setup_cmd3(ip, port, timeout):
                logger.info("pytdx SetupCmd3 version '%s' works on %s:%s", version, ip, port)
                return version
    apply_pytdx_setup_cmd3('std')
    return None


def detect_pytdx_setup_cmd3_version(hosts=None, timeout=3, max_hosts=3):
    """在可达服务器上逐个尝试各版本 SetupCmd3 报文，
    返回首个通过日K探测的版本标识，全部失败返回 None"""
    if SetupCmd3 is None:
        return None
    if hosts is None:
        hosts = [(host[1], host[2]) for host in hq_hosts]
    return _detect_from_reachable(_reachable_hosts(hosts, timeout=1, max_count=max_hosts),
                                  timeout, max_hosts)


def ensure_pytdx_setup_cmd3_version(hosts=None, timeout=3):
    """确保当前进程应用了可用的 SetupCmd3 版本，探测成功时持久化该版本。
    返回已应用的版本标识，无法确定可用版本时返回 None"""
    if SetupCmd3 is None:
        return None

    saved = load_saved_pytdx_setup_cmd3_version()
    apply_pytdx_setup_cmd3(saved or 'std')

    if hosts is None:
        hosts = [(host[1], host[2]) for host in hq_hosts]

    # 在全量主机中快筛可达者再验证，避免仅看配置顺序前几个而误判无可用版本
    reachable = _reachable_hosts(hosts, timeout=1)
    for ip, port in reachable[:PYTDX_PROBE_HOST_LIMIT]:
        if probe_pytdx_setup_cmd3(ip, port, timeout):
            if saved is None:
                save_pytdx_setup_cmd3_version(_applied_setup_cmd3_version)
            return _applied_setup_cmd3_version

    # 已保存/默认版本失效，重新探测（跳过刚验证失败的版本）
    version = _detect_from_reachable(reachable, timeout, skip_version=saved or 'std')
    if version is not None:
        apply_pytdx_setup_cmd3(version)
        save_pytdx_setup_cmd3_version(version)
        return version

    apply_pytdx_setup_cmd3('std')
    return None


# 本模块被导入时即应用持久化的版本（或默认版本），
# 使各导入子进程无需调用 search_best_tdx 也能使用正确的协议
apply_pytdx_setup_cmd3(load_saved_pytdx_setup_cmd3_version() or 'std')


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
    # 先确保 SetupCmd3 版本可用（服务器报文升级时自动切换并持久化）
    version = ensure_pytdx_setup_cmd3_version()
    if version is None:
        logger.warning("No available pytdx SetupCmd3 version detected")
    else:
        logger.info("pytdx SetupCmd3 version: %s", version)

    def ping2(host):
        return ping(host[0], host[1], host[2])

    hosts = [(host[1], host[2], True) for host in hq_hosts]
    with futures.ThreadPoolExecutor() as executor:
        res = executor.map(ping2, hosts, timeout=2)
    x = [i for i in res if i[0] == True]
    x.sort(key=lambda item: item[1])

    # 校验 host 是否存在错误，取同样数据，相同结果最多的集合
    values = {}
    for host in x:
        api = TdxHq_API(multithread=False)
        if api.connect(host[2], host[3]):
            x = api.get_security_bars(9, 0, '159915', 0, 1)
            if x and len(x) > 0:
                if x[0]['close'] not in values:
                    values[x[0]['close']] = [host]
                else:
                    values[x[0]['close']].append(host)
            api.close()
    ret = []
    for _, host in values.items():
        if len(host) > len(ret):
            ret = host
    return ret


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
    print("SetupCmd3 version:", get_pytdx_setup_cmd3_version())
    print(len(hq_hosts))

    endtime = time.time()
    print("\nTotal time:")
    print("%.2fs" % (endtime - starttime))
    print("%.2fm" % ((endtime - starttime) / 60))
