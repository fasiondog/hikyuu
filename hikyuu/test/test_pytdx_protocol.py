# -*- coding: utf-8 -*-
"""
测试模块: test_pytdx_protocol.py

验证 pytdx SetupCmd3 初始化报文的动态替换机制（参见 hikyuu issue #524）：
- 不修改 pytdx 安装文件，运行时替换 SetupCmd3 报文
- 版本标识的持久化与加载
- 对 TdxHq_API.setup() 的实际生效

不依赖网络，不进行真实的服务器探测。
"""
import os
import sys
import unittest
import tempfile
import shutil
from unittest.mock import patch

# 确保项目根目录在Python的模块搜索路径中, 以便正确导入hikyuu库
project_root = os.path.abspath(os.path.join(os.path.dirname(__file__), '..', '..'))
if project_root not in sys.path:
    sys.path.insert(0, project_root)

try:
    from pytdx.parser.setup_commands import SetupCmd3
except ImportError:
    SetupCmd3 = None

from hikyuu.data.common_pytdx import (
    PYTDX_SETUP_CMD3_VERSIONS,
    apply_pytdx_setup_cmd3,
    detect_pytdx_setup_cmd3_version,
    ensure_pytdx_setup_cmd3_version,
    get_pytdx_setup_cmd3_version,
    load_saved_pytdx_setup_cmd3_version,
    probe_pytdx_setup_cmd3,
    save_pytdx_setup_cmd3_version,
)


class TestPytdxProtocol(unittest.TestCase):

    def setUp(self):
        self.temp_dir = tempfile.mkdtemp(prefix="test_pytdx_protocol_")
        self.config_file = os.path.join(self.temp_dir, "pytdx_protocol")

    def tearDown(self):
        # 恢复默认版本，避免影响其他测试
        apply_pytdx_setup_cmd3('std')
        shutil.rmtree(self.temp_dir)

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

    def test_save_and_load_version(self):
        """版本标识持久化后应能正确加载"""
        with patch('hikyuu.data.common_pytdx.PYTDX_PROTOCOL_CONFIG_FILE', self.config_file):
            self.assertIsNone(load_saved_pytdx_setup_cmd3_version())
            save_pytdx_setup_cmd3_version('202610')
            self.assertEqual(load_saved_pytdx_setup_cmd3_version(), '202610')

    def test_load_invalid_version(self):
        """持久化文件中为未知版本时应返回 None"""
        with open(self.config_file, 'w') as f:
            f.write('bad_version')
        with patch('hikyuu.data.common_pytdx.PYTDX_PROTOCOL_CONFIG_FILE', self.config_file):
            self.assertIsNone(load_saved_pytdx_setup_cmd3_version())

    def test_save_invalid_version_ignored(self):
        """保存未知版本应被忽略，不创建文件"""
        with patch('hikyuu.data.common_pytdx.PYTDX_PROTOCOL_CONFIG_FILE', self.config_file):
            save_pytdx_setup_cmd3_version('bad_version')
            self.assertFalse(os.path.exists(self.config_file))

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

    def test_detect_returns_none_when_all_versions_fail(self):
        """所有可达主机上所有版本都失败时应返回 None"""
        hosts = [('127.0.0.1', 7709)]
        with patch('hikyuu.data.common_pytdx._reachable_hosts', return_value=hosts), \
                patch('hikyuu.data.common_pytdx.probe_pytdx_setup_cmd3', return_value=False):
            self.assertIsNone(detect_pytdx_setup_cmd3_version(hosts))

    def test_ensure_falls_back_to_std(self):
        """已保存版本失效且重新探测失败时，应回退 std 并返回 None"""
        hosts = [('127.0.0.1', 7709)]
        with patch('hikyuu.data.common_pytdx.load_saved_pytdx_setup_cmd3_version', return_value='202610'), \
                patch('hikyuu.data.common_pytdx._reachable_hosts', return_value=hosts), \
                patch('hikyuu.data.common_pytdx.probe_pytdx_setup_cmd3', return_value=False):
            self.assertIsNone(ensure_pytdx_setup_cmd3_version(hosts))
            self.assertEqual(get_pytdx_setup_cmd3_version(), 'std')

    def test_ensure_switches_and_persists_when_saved_version_invalid(self):
        """已保存版本失效后探测到可用版本时，应切换并持久化"""
        hosts = [('127.0.0.1', 7709)]
        with patch('hikyuu.data.common_pytdx.load_saved_pytdx_setup_cmd3_version', return_value='std'), \
                patch('hikyuu.data.common_pytdx._reachable_hosts', return_value=hosts), \
                patch('hikyuu.data.common_pytdx.probe_pytdx_setup_cmd3', return_value=False), \
                patch('hikyuu.data.common_pytdx._detect_from_reachable', return_value='202610'), \
                patch('hikyuu.data.common_pytdx.save_pytdx_setup_cmd3_version') as mock_save:
            self.assertEqual(ensure_pytdx_setup_cmd3_version(hosts), '202610')
            self.assertEqual(get_pytdx_setup_cmd3_version(), '202610')
            mock_save.assert_called_once_with('202610')

    def test_ensure_noop_without_setup_cmd3(self):
        """pytdx 缺少 SetupCmd3 时应直接返回 None，不影响其他功能"""
        with patch('hikyuu.data.common_pytdx.SetupCmd3', None):
            self.assertIsNone(apply_pytdx_setup_cmd3('std'))
            self.assertIsNone(ensure_pytdx_setup_cmd3_version([('127.0.0.1', 7709)]))


def suite():
    return unittest.TestLoader().loadTestsFromTestCase(TestPytdxProtocol)


if __name__ == '__main__':
    unittest.TextTestRunner(verbosity=2).run(suite())
