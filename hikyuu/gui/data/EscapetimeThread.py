#!/usr/bin/python
# -*- coding: utf-8 -*-
# cp936

import time

from hikyuu.gui.threads import HkuThread, MessageSignal


class EscapetimeThread(HkuThread):
    def __init__(self):
        super().__init__()
        self.message = MessageSignal()
        self.working = True
        self.msg_name = 'ESCAPE_TIME'
        self.init_time = time.time()

    def run(self):
        while self.working:
            self._stop_event.wait(1)
            if not self.working:
                break
            current_time = time.time()
            self.message.emit([self.msg_name, round(current_time - self.init_time, 1)])

    def stop(self):
        self.working = False
        self._stop_event.set()
        self.wait(timeout=2)
