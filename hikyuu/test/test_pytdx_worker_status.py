"""Exercise real task messages without quote servers or databases."""
from configparser import ConfigParser
from pathlib import Path
from queue import Queue
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import Mock, patch

from hikyuu.gui import importdata
from hikyuu.gui.data import UsePytdxImportToH5Thread as gui
from hikyuu.gui.data import ImportPytdxToH5Task as worker


def config():
    cfg = ConfigParser()
    cfg.read_dict({'quotation': {'stock': 'true', 'fund': 'false'},
                   'clickhouse': {'enable': 'true'}, 'hdf5': {'enable': 'false'}, 'mysql': {'enable': 'false'}})
    return cfg


class OfflineTask(gui.ImportPytdxToH5):
    def _import(self):
        folder = Path(self.dest_dir)
        if self.ktype == 'DAY' and self.market == 'SH':
            raise SystemExit(3)
        if self.ktype == 'DAY' and self.market == 'BJ':
            raise ValueError('rejected bar')
        if self.ktype in ('1MIN', '5MIN'):
            assert (folder/'DAY').exists() and (folder/'TIME').exists()
        (folder/self.ktype).touch()
        return 1


class OfflineTime(gui.ImportPytdxTimeToH5):
    def _import(self):
        (Path(self.dest_dir)/'TIME').touch()
        return 0


class StatusTests(unittest.TestCase):
    def test_outcome_and_progress(self):
        for cls, kind in [(gui.ImportPytdxToH5, 'DAY'), (gui.ImportPytdxTransToH5, 'TRANS'),
                          (gui.ImportPytdxTimeToH5, 'TIME')]:
            q = Queue()
            extra = ('DAY',) if kind == 'DAY' else ()
            obj = cls(None, q, config(), 'SZ', *extra, ['stock'], 'offline.invalid', 1, '', 1)
            with patch.object(obj, '_import', return_value=0):
                obj()
            self.assertEqual(q.get_nowait()[2:], [kind, None, 0])
            with patch.object(obj, '_import', side_effect=ValueError('incomplete')):
                obj()
            self.assertEqual(q.get_nowait()[2:4], [kind, 'FAILED'])
            self.assertTrue(q.empty())
        task = Mock(queue=Queue())
        progress = worker.ProgressBar(task)
        for pos in [0, 1, 2, 5]:
            progress(pos, 2)
            self.assertLess(task.queue.get_nowait()[3], 100)

    def test_setup_failure_still_reports(self):
        q = Queue()
        task = gui.ImportPytdxToH5(None, q, config(), 'SH', 'DAY', ['stock'], 'offline.invalid', 1, '', 1)
        with patch.object(worker, 'capture_multiprocess_all_logger', side_effect=OSError('log init')):
            task()
        self.assertEqual(q.get_nowait()[:4], ['IMPORT_KDATA', 'SH', 'DAY', 'FAILED'])
        self.assertTrue(q.empty())

    def test_cli_failure_is_nonzero(self):
        def fail(cmd):
            cmd.on_message_from_thread(['HDF5_IMPORT', 'THREAD', 'FAILURE', 'timeout'])
        with patch.object(importdata.HKUImportDataCMD, 'start_import_data', fail):
            self.assertEqual(importdata.main(), 1)

    def test_child_status_and_order(self):
        with TemporaryDirectory() as folder:
            thread = gui.UsePytdxImportToH5Thread(None, config())
            self.addCleanup(thread.queue.close)
            shared = (None, thread.queue, thread.config)
            args = (['stock'], 'offline.invalid', 0, folder, 1)
            notes = []
            thread.send_message = notes.append
            thread.tasks = [OfflineTask(*shared, 'SZ', kind, *args) for kind in ['1MIN', 'DAY', '5MIN']]
            thread.tasks.append(OfflineTime(*shared, 'SZ', *args))
            thread._start_tasks(True)
            self.assertTrue(all((Path(folder)/t).exists() for t in ['DAY', 'TIME', '1MIN', '5MIN']))
            self.assertEqual(sum(m[1] == 'FINISHED' for m in notes), 4)
            for market in ['BJ', 'SH']:
                notes.clear()
                thread.tasks = [OfflineTask(*shared, market, 'DAY', *args)]
                with self.assertRaises(RuntimeError):
                    thread._start_tasks(True)
                self.assertFalse(any(m[1] == 'FINISHED' for m in notes))


if __name__ == '__main__':
    unittest.main()
