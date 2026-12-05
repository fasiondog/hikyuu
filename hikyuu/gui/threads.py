# -*- coding: utf-8 -*-
# cp936

"""GUI 与命令行共用的线程基础设施，替代原先的 QThread / Signal。"""

import queue
import threading


class MessageSignal:
    """替代 Qt 的 Signal。

    ``connect(receiver, threaded=True)`` 时消息进入全局队列，由 GUI 主线程
    通过 ``drain_gui_queue`` 派发；默认直接调用，供命令行导入使用。
    """

    def __init__(self):
        self._receivers = []

    def connect(self, receiver, threaded=False):
        self._receivers.append((receiver, threaded))

    def emit(self, *args):
        for receiver, threaded in list(self._receivers):
            if threaded:
                _gui_queue.put((receiver, args))
            else:
                receiver(*args)


_gui_queue = queue.Queue()


def drain_gui_queue(max_count=1000):
    """在主线程中派发跨线程消息，返回本轮派发的消息数。"""
    count = 0
    while count < max_count:
        try:
            receiver, args = _gui_queue.get_nowait()
        except queue.Empty:
            break
        receiver(*args)
        count += 1
    return count


class HkuThread(threading.Thread):
    """替代 QThread 的协作式线程：terminate 仅请求停止，由子类自行清理资源。"""

    def __init__(self):
        super().__init__(daemon=True)
        self._stop_event = threading.Event()

    def terminate(self):
        self._stop_event.set()
        self._on_terminate()

    def _on_terminate(self):
        """子类在收到停止请求时清理外部资源（子进程、套接字等）。"""

    def stop(self):
        self.terminate()

    def isRunning(self):
        return self.is_alive()

    def isFinished(self):
        return not self.is_alive()

    def wait(self, timeout=None):
        self.join(timeout)
        return not self.is_alive()

    def quit(self):
        self._stop_event.set()
