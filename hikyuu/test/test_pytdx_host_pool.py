# -*- coding: utf-8 -*-
"""
测试模块: test_pytdx_host_pool.py

验证 TdxHqApiPool 按 host 列表轮换连接、传输失败自动切换 host 重连并重试当前请求。
不依赖网络。
"""
import os
import struct
import sys
import unittest
from unittest.mock import MagicMock, patch

# 确保项目根目录在Python的模块搜索路径中, 以便正确导入hikyuu库
project_root = os.path.abspath(os.path.join(os.path.dirname(__file__), '..', '..'))
if project_root not in sys.path:
    sys.path.insert(0, project_root)

from hikyuu.data.common_pytdx import TdxHqApiPool


def make_api(connect_result=True, ip='1.1.1.1', port=7709):
    api = MagicMock()
    api.connect.return_value = connect_result
    api.ip = ip
    api.port = port
    api.last_transaction_failed = False
    return api


class TestTdxHqApiPool(unittest.TestCase):

    def test_normalize_host_formats(self):
        hosts = [('127.0.0.1', 7709), ('127.0.0.2', 7709, '202610'), (True, 0.1, '127.0.0.3', 7709, 'std')]
        pool = TdxHqApiPool(hosts)
        self.assertEqual(
            pool.hosts,
            [('127.0.0.1', 7709, None), ('127.0.0.2', 7709, '202610'), ('127.0.0.3', 7709, 'std')]
        )
        self.assertEqual(pool.host_count, 3)

    def test_empty_hosts_raises(self):
        with self.assertRaises(ValueError):
            TdxHqApiPool([])

    @patch('hikyuu.data.common_pytdx.apply_pytdx_setup_cmd3')
    @patch('hikyuu.data.common_pytdx.TdxHq_API')
    def test_connect_rotates_until_success(self, mock_api_cls, mock_apply):
        fail = make_api(connect_result=False)
        ok = make_api(ip='127.0.0.2')
        mock_api_cls.side_effect = [fail, ok]
        pool = TdxHqApiPool([('127.0.0.1', 7709, 'std'), ('127.0.0.2', 7709, '202610')])
        self.assertTrue(pool.connect())
        self.assertTrue(pool.connected)
        self.assertEqual(pool.ip, '127.0.0.2')
        mock_apply.assert_called_with('202610')

    @patch('hikyuu.data.common_pytdx.detect_pytdx_setup_cmd3_version', return_value='202610')
    @patch('hikyuu.data.common_pytdx.apply_pytdx_setup_cmd3')
    @patch('hikyuu.data.common_pytdx.TdxHq_API')
    def test_versionless_host_detects_setup_cmd3_version(self, mock_api_cls, mock_apply, mock_detect):
        first = make_api(connect_result=False)
        second = make_api(ip='127.0.0.2')
        mock_api_cls.side_effect = [first, second]
        pool = TdxHqApiPool([('127.0.0.1', 7709), ('127.0.0.2', 7709, 'std')])
        self.assertTrue(pool.connect())
        # 无版本信息的 host 先探测可用版本并缓存，再用该版本连接
        mock_detect.assert_called_once_with('127.0.0.1', 7709)
        self.assertEqual(pool.hosts[0], ('127.0.0.1', 7709, '202610'))
        mock_apply.assert_any_call('202610')
        mock_apply.assert_called_with('std')

    @patch('hikyuu.data.common_pytdx.detect_pytdx_setup_cmd3_version', return_value=None)
    @patch('hikyuu.data.common_pytdx.apply_pytdx_setup_cmd3')
    @patch('hikyuu.data.common_pytdx.TdxHq_API')
    def test_versionless_host_fallback_to_default_when_detect_fails(self, mock_api_cls, mock_apply, mock_detect):
        ok = make_api()
        mock_api_cls.side_effect = [ok]
        pool = TdxHqApiPool([('127.0.0.1', 7709)])
        self.assertTrue(pool.connect())
        mock_detect.assert_called_once_with('127.0.0.1', 7709)
        self.assertEqual(pool.hosts[0], ('127.0.0.1', 7709, None))
        mock_apply.assert_called_with('202610')

    @patch('hikyuu.data.common_pytdx.apply_pytdx_setup_cmd3')
    @patch('hikyuu.data.common_pytdx.TdxHq_API')
    def test_connect_all_failed(self, mock_api_cls, mock_apply):
        mock_api_cls.side_effect = [make_api(connect_result=False), make_api(connect_result=False)]
        pool = TdxHqApiPool([('127.0.0.1', 7709, 'std'), ('127.0.0.2', 7709, 'std')])
        self.assertFalse(pool.connect())
        self.assertFalse(pool.connected)
        self.assertIsNone(pool.ip)

    @patch('hikyuu.data.common_pytdx.apply_pytdx_setup_cmd3')
    @patch('hikyuu.data.common_pytdx.TdxHq_API')
    def test_request_rotates_on_exception(self, mock_api_cls, mock_apply):
        first = make_api()
        first.get_security_bars.side_effect = Exception('timeout')
        second = make_api(ip='127.0.0.2')
        second.get_security_bars.return_value = [{'open': 1.0}]
        mock_api_cls.side_effect = [first, second]
        pool = TdxHqApiPool([('127.0.0.1', 7709, 'std'), ('127.0.0.2', 7709, 'std')])
        ret = pool.get_security_bars(9, 0, '000001', 0, 800)
        self.assertEqual(ret, [{'open': 1.0}])
        first.get_security_bars.assert_called_once()
        second.get_security_bars.assert_called_once_with(9, 0, '000001', 0, 800)
        self.assertEqual(pool.ip, '127.0.0.2')

    @patch('hikyuu.data.common_pytdx.apply_pytdx_setup_cmd3')
    @patch('hikyuu.data.common_pytdx.TdxHq_API')
    def test_request_rotates_on_transaction_failed(self, mock_api_cls, mock_apply):
        first = make_api()

        def failed_call(*args):
            first.last_transaction_failed = True
            return None

        first.get_index_bars.side_effect = failed_call
        second = make_api(ip='127.0.0.2')
        second.get_index_bars.return_value = [{'open': 2.0}]
        mock_api_cls.side_effect = [first, second]
        pool = TdxHqApiPool([('127.0.0.1', 7709, 'std'), ('127.0.0.2', 7709, 'std')])
        ret = pool.get_index_bars(9, 1, '000001', 0, 800)
        self.assertEqual(ret, [{'open': 2.0}])
        self.assertEqual(pool.ip, '127.0.0.2')

    @patch('hikyuu.data.common_pytdx.apply_pytdx_setup_cmd3')
    @patch('hikyuu.data.common_pytdx.TdxHq_API')
    def test_request_param_error_keeps_connection(self, mock_api_cls, mock_apply):
        first = make_api(ip='127.0.0.1')
        first.client.send_pkg_num = 3

        class FakeCallError(Exception):
            def __init__(self, orig):
                super().__init__(str(orig))
                self.original_exception = orig

        first.get_security_bars.side_effect = FakeCallError(
            struct.error("'H' format requires 0 <= number <= 65535"))
        second = make_api(ip='127.0.0.2')
        mock_api_cls.side_effect = [first, second]
        pool = TdxHqApiPool([('127.0.0.1', 7709, 'std'), ('127.0.0.2', 7709, 'std')])
        self.assertIsNone(pool.get_security_bars(7, 1, '512280', 79200, 800))
        # 本地参数打包失败未发送请求，不应视为服务器故障而切换 host
        self.assertTrue(pool.connected)
        self.assertEqual(pool.ip, '127.0.0.1')
        first.disconnect.assert_not_called()
        self.assertFalse(first.last_transaction_failed)

    @patch('hikyuu.data.common_pytdx.apply_pytdx_setup_cmd3')
    @patch('hikyuu.data.common_pytdx.TdxHq_API')
    def test_empty_response_keeps_connection(self, mock_api_cls, mock_apply):
        first = make_api()
        first.get_security_bars.return_value = None
        mock_api_cls.side_effect = [first]
        pool = TdxHqApiPool([('127.0.0.1', 7709, 'std'), ('127.0.0.2', 7709, 'std')])
        self.assertIsNone(pool.get_security_bars(9, 0, '999999', 0, 800))
        mock_api_cls.assert_called_once()
        self.assertTrue(pool.connected)

    @patch('hikyuu.data.common_pytdx.apply_pytdx_setup_cmd3')
    @patch('hikyuu.data.common_pytdx.TdxHq_API')
    def test_all_hosts_failed_returns_none_and_disconnects(self, mock_api_cls, mock_apply):
        first = make_api()
        first.get_security_bars.side_effect = Exception('timeout')
        second = make_api()
        second.get_security_bars.side_effect = Exception('timeout')
        mock_api_cls.side_effect = [first, second]
        pool = TdxHqApiPool([('127.0.0.1', 7709, 'std'), ('127.0.0.2', 7709, 'std')])
        self.assertIsNone(pool.get_security_bars(9, 0, '000001', 0, 800))
        first.get_security_bars.assert_called_once()
        second.get_security_bars.assert_called_once()
        self.assertFalse(pool.connected)

    @patch('hikyuu.data.common_pytdx.apply_pytdx_setup_cmd3')
    @patch('hikyuu.data.common_pytdx.TdxHq_API')
    def test_rotate_moves_to_next_host(self, mock_api_cls, mock_apply):
        first = make_api(ip='127.0.0.1')
        second = make_api(ip='127.0.0.2')
        mock_api_cls.side_effect = [first, second]
        pool = TdxHqApiPool([('127.0.0.1', 7709, 'std'), ('127.0.0.2', 7709, 'std')])
        self.assertTrue(pool.connect())
        self.assertEqual(pool.ip, '127.0.0.1')
        self.assertTrue(pool.rotate())
        self.assertEqual(pool.ip, '127.0.0.2')
        first.disconnect.assert_called_once()

    @patch('hikyuu.data.common_pytdx.apply_pytdx_setup_cmd3')
    @patch('hikyuu.data.common_pytdx.TdxHq_API')
    def test_close_is_disconnect(self, mock_api_cls, mock_apply):
        first = make_api()
        mock_api_cls.side_effect = [first]
        pool = TdxHqApiPool([('127.0.0.1', 7709, 'std')])
        self.assertTrue(pool.connect())
        pool.close()
        self.assertFalse(pool.connected)
        first.disconnect.assert_called_once()


def suite():
    return unittest.TestLoader().loadTestsFromTestCase(TestTdxHqApiPool)


if __name__ == '__main__':
    unittest.TextTestRunner(verbosity=2).run(suite())
