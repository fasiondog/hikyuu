# -*- coding: utf-8 -*-
"""
测试模块: test_pytdx_protocol.py

验证 pytdx SetupCmd3 初始化报文的动态替换机制（参见 hikyuu issue #524）：
- 不修改 pytdx 安装文件，运行时替换 SetupCmd3 报文
- 按服务器探测可用报文版本，版本随搜索结果返回（不做持久化）
- 对 TdxHq_API.setup() 的实际生效

除 search_best_tdx 用例外，不依赖网络。
"""
import math
import os
import struct
import sys
import unittest
from unittest.mock import patch, MagicMock

# 确保项目根目录在Python的模块搜索路径中, 以便正确导入hikyuu库
project_root = os.path.abspath(os.path.join(os.path.dirname(__file__), '..', '..'))
if project_root not in sys.path:
    sys.path.insert(0, project_root)

try:
    from pytdx.parser.setup_commands import SetupCmd3
except ImportError:
    SetupCmd3 = None

from hikyuu.data.common_pytdx import (
    DEFAULT_SETUP_CMD3_VERSION,
    PYTDX_SETUP_CMD3_VERSIONS,
    _fixed_pytdx_get_volume,
    apply_pytdx_setup_cmd3,
    apply_pytdx_volume_fix,
    detect_pytdx_setup_cmd3_version,
    get_pytdx_setup_cmd3_version,
    probe_pytdx_setup_cmd3,
    search_best_tdx,
)


class TestPytdxProtocol(unittest.TestCase):

    def tearDown(self):
        # 恢复默认版本，避免影响其他测试
        apply_pytdx_setup_cmd3(DEFAULT_SETUP_CMD3_VERSION)

    def test_default_version_prefers_202610(self):
        """默认及探测顺序应优先使用 202610 报文，std 作为回退"""
        self.assertEqual(DEFAULT_SETUP_CMD3_VERSION, '202610')
        self.assertEqual(list(PYTDX_SETUP_CMD3_VERSIONS), ['202610', 'std'])
        self.assertEqual(get_pytdx_setup_cmd3_version(), '202610')

    @unittest.skipUnless(SetupCmd3 is not None, "当前 pytdx 缺少 SetupCmd3")
    def test_apply_pytdx_setup_cmd3(self):
        """应用各版本后 SetupCmd3 生成的报文应与对应版本一致"""
        for version, payload in PYTDX_SETUP_CMD3_VERSIONS.items():
            apply_pytdx_setup_cmd3(version)
            self.assertEqual(get_pytdx_setup_cmd3_version(), version)
            cmd = SetupCmd3(None)
            cmd.setup()
            self.assertEqual(bytes(cmd.send_pkg), bytes.fromhex(payload))

    @unittest.skipUnless(SetupCmd3 is not None, "当前 pytdx 缺少 SetupCmd3")
    def test_apply_invalid_version(self):
        """应用未知版本应抛出 ValueError"""
        with self.assertRaises(ValueError):
            apply_pytdx_setup_cmd3('not_exist')

    @unittest.skipUnless(SetupCmd3 is not None, "当前 pytdx 缺少 SetupCmd3")
    def test_apply_take_effect_on_api_setup(self):
        """替换后 TdxHq_API.setup() 应使用新报文"""
        from pytdx.hq import TdxHq_API

        apply_pytdx_setup_cmd3('202610')
        api = TdxHq_API()
        # setup() 需依次调用 SetupCmd1/2/3 并经由 BaseParser.call_api 发送，
        # 这里 mock call_api 使其仅执行 setup 并捕获生成的报文，
        # SetupCmd3 最后调用，捕获到的即为 SetupCmd3 的报文
        captured = {}

        def fake_call_api(self):
            self.setup()
            captured['pkg'] = bytes(self.send_pkg)

        with patch('pytdx.parser.base.BaseParser.call_api', fake_call_api):
            api.client = None
            api.setup()
        self.assertEqual(captured['pkg'], bytes.fromhex(PYTDX_SETUP_CMD3_VERSIONS['202610']))

    def test_probe_returns_false_when_connect_failed(self):
        """连接失败时探测应返回 False"""
        with patch('hikyuu.data.common_pytdx.TdxHq_API') as mock_api:
            mock_api.return_value.connect.return_value = False
            self.assertFalse(probe_pytdx_setup_cmd3('127.0.0.1', 7709))

    def test_probe_returns_false_when_request_raises(self):
        """日K请求抛异常时探测应返回 False 而非向外传播"""
        with patch('hikyuu.data.common_pytdx.TdxHq_API') as mock_api:
            mock_api.return_value.connect.return_value = True
            mock_api.return_value.get_security_bars.side_effect = Exception("unpack requires a buffer of 4 bytes")
            self.assertFalse(probe_pytdx_setup_cmd3('127.0.0.1', 7709))

    @unittest.skipUnless(SetupCmd3 is not None, "当前 pytdx 缺少 SetupCmd3")
    def test_probe_version_is_thread_local(self):
        """探测指定版本不应改变进程默认版本"""
        apply_pytdx_setup_cmd3('std')
        with patch('hikyuu.data.common_pytdx.TdxHq_API') as mock_api:
            mock_api.return_value.connect.return_value = True
            mock_api.return_value.get_security_bars.return_value = [{'close': 1.0}]
            self.assertTrue(probe_pytdx_setup_cmd3('127.0.0.1', 7709, version='202610'))
        self.assertEqual(get_pytdx_setup_cmd3_version(), 'std')

    @unittest.skipUnless(SetupCmd3 is not None, "当前 pytdx 缺少 SetupCmd3")
    def test_setup_prefers_thread_local_payload(self):
        """线程局部报文的设置应优先于默认报文"""
        from hikyuu.data import common_pytdx

        apply_pytdx_setup_cmd3('std')
        common_pytdx._probe_tls.setup_cmd3_payload = PYTDX_SETUP_CMD3_VERSIONS['202610']
        try:
            cmd = SetupCmd3(None)
            cmd.setup()
            self.assertEqual(bytes(cmd.send_pkg), bytes.fromhex(PYTDX_SETUP_CMD3_VERSIONS['202610']))
        finally:
            common_pytdx._probe_tls.setup_cmd3_payload = None

    def test_detect_returns_first_working_version(self):
        """应优先尝试 202610，成功时不再尝试 std"""
        with patch('hikyuu.data.common_pytdx.probe_pytdx_setup_cmd3',
                   return_value=True) as mock_probe:
            version = detect_pytdx_setup_cmd3_version('127.0.0.1', 7709)
        self.assertEqual(version, '202610')
        tried_versions = [call.args[3] for call in mock_probe.call_args_list]
        self.assertEqual(tried_versions, ['202610'])

    def test_detect_falls_back_to_std(self):
        """202610 不可用时回退尝试 std"""
        with patch('hikyuu.data.common_pytdx.probe_pytdx_setup_cmd3',
                   side_effect=[False, True]) as mock_probe:
            version = detect_pytdx_setup_cmd3_version('127.0.0.1', 7709)
        self.assertEqual(version, 'std')
        tried_versions = [call.args[3] for call in mock_probe.call_args_list]
        self.assertEqual(tried_versions, ['202610', 'std'])

    def test_detect_returns_none_when_all_versions_fail(self):
        """所有版本都失败时应返回 None"""
        with patch('hikyuu.data.common_pytdx.probe_pytdx_setup_cmd3', return_value=False):
            self.assertIsNone(detect_pytdx_setup_cmd3_version('127.0.0.1', 7709))

    def test_detect_noop_without_setup_cmd3(self):
        """pytdx 缺少 SetupCmd3 时应直接返回 None，不影响其他功能"""
        with patch('hikyuu.data.common_pytdx.SetupCmd3', None):
            self.assertIsNone(apply_pytdx_setup_cmd3('std'))
            self.assertIsNone(detect_pytdx_setup_cmd3_version('127.0.0.1', 7709))

    def test_search_best_tdx_returns_version_per_host(self):
        """搜索结果中每个服务器应携带其探测到的报文版本"""
        mock_api = MagicMock()
        mock_api.return_value.connect.return_value = True
        mock_api.return_value.get_security_bars.return_value = [{'close': 1.0}]
        with patch('hikyuu.data.common_pytdx._reachable_hosts', return_value=[('127.0.0.1', 7709)]), \
                patch('hikyuu.data.common_pytdx.detect_pytdx_setup_cmd3_version', return_value='202610'), \
                patch('hikyuu.data.common_pytdx.TdxHq_API', mock_api):
            hosts = search_best_tdx()
        self.assertEqual(len(hosts), 1)
        self.assertEqual(hosts[0][2:], ('127.0.0.1', 7709, '202610'))

    def test_search_best_tdx_skips_hosts_without_version(self):
        """没有可用报文版本的服务器应被剔除"""
        with patch('hikyuu.data.common_pytdx._reachable_hosts', return_value=[('127.0.0.1', 7709)]), \
                patch('hikyuu.data.common_pytdx.detect_pytdx_setup_cmd3_version', return_value=None):
            self.assertEqual(search_best_tdx(), [])


class TestPytdxVolumeFix(unittest.TestCase):

    def test_small_volume_not_inflated(self):
        """按 IEEE float32 解码，小额值不再被放大"""
        self.assertAlmostEqual(_fixed_pytdx_get_volume(0x30010000), 2.0 ** -31 + 2.0 ** -38, delta=1e-20)
        self.assertLess(_fixed_pytdx_get_volume(0x21400000), 1e-10)
        values = [_fixed_pytdx_get_volume((lp << 24) | 0x400000) for lp in range(0x30, 0x46)]
        self.assertTrue(all(b > a for a, b in zip(values, values[1:])))

    def test_ieee_float32_edge_cases(self):
        """负数、NaN、subnormal 与零按 IEEE float32 语义解码"""
        self.assertEqual(_fixed_pytdx_get_volume(0x00000000), 0.0)
        self.assertEqual(_fixed_pytdx_get_volume(0xBF800000), -1.0)
        self.assertAlmostEqual(_fixed_pytdx_get_volume(0x00000001), 2.0 ** -149, delta=0)
        self.assertTrue(math.isnan(_fixed_pytdx_get_volume(0xFFFFFFFF)))

    def test_known_volume_values_unchanged(self):
        """正常量级的解码结果与 pytdx 原版一致"""
        self.assertEqual(_fixed_pytdx_get_volume(0x49a4a9a8), 1348917.0)
        self.assertEqual(_fixed_pytdx_get_volume(0x520d5210), 151741792256.0)

    def test_all_parser_modules_patched(self):
        """K 线、行情报价、证券列表等 get_volume 调用点全部生效"""
        import pytdx.helper
        import pytdx.parser.get_index_bars as get_index_bars
        import pytdx.parser.get_security_bars as get_security_bars
        import pytdx.parser.get_security_list as get_security_list
        import pytdx.parser.get_security_quotes as get_security_quotes
        import pytdx.parser.get_xdxr_info as get_xdxr_info

        for module in (pytdx.helper, get_index_bars, get_security_bars,
                       get_security_list, get_security_quotes, get_xdxr_info):
            self.assertIs(module.get_volume, _fixed_pytdx_get_volume)
        apply_pytdx_volume_fix()
        self.assertIs(pytdx.helper.get_volume, _fixed_pytdx_get_volume)

    def test_bars_parser_end_to_end(self):
        """合成日K响应包，验证 parser 层实际产出不再膨胀"""
        from pytdx.parser.get_security_bars import GetSecurityBarsCmd

        amount_raw = 0x21400000
        body = struct.pack('<HI', 1, 20261231) + b'\x00' * 8 + struct.pack('<II', amount_raw, amount_raw)
        cmd = GetSecurityBarsCmd(None)
        cmd.category = 9
        bar = cmd.parseResponse(body)[0]
        self.assertAlmostEqual(bar['amount'], _fixed_pytdx_get_volume(amount_raw), delta=1e-24)
        self.assertLess(bar['amount'], 1e-10)


def suite():
    loader = unittest.TestLoader()
    return unittest.TestSuite([
        loader.loadTestsFromTestCase(TestPytdxProtocol),
        loader.loadTestsFromTestCase(TestPytdxVolumeFix),
    ])


if __name__ == '__main__':
    unittest.TextTestRunner(verbosity=2).run(suite())
