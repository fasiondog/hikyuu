#!/usr/bin/python
# -*- coding: utf-8 -*-
# cp936

import logging
import threading

from hikyuu.gui.threads import HkuThread, MessageSignal
from hikyuu.util import *
from hikyuu import Datetime, TimeDelta


class SchedImportThread(HkuThread):
    def __init__(self, config):
        super().__init__()
        self.message = MessageSignal()
        self.working = True
        self._config = config
        hh_mm = config.get('sched', 'time', fallback='18:00')
        x = hh_mm.split(':')
        self.hour = int(x[0])
        self.minute = int(x[1])
        self.cond = threading.Condition()

    def _on_terminate(self):
        self.working = False
        with self.cond:
            self.cond.notify_all()

    def stop(self):
        if self.working:
            self.working = False
            with self.cond:
                self.cond.notify_all()
            self.wait(timeout=5)

    def __del__(self):
        try:
            self.stop()
        except Exception:
            pass

    def next_time_delta(self):
        now = Datetime.now()
        next_time = Datetime(now.year, now.month, now.day, self.hour, self.minute)
        if next_time < now:
            current_date = Datetime(now.year, now.month, now.day)
            if current_date.day_of_week() == 5:
                next_time = next_time + TimeDelta(3)
            else:
                next_time = next_time + TimeDelta(1)
        return (next_time, next_time - now)

    @hku_catch()
    def run(self):
        next_datetime, delta = self.next_time_delta()
        self.logger.info("下次导入时间：{}".format(next_datetime))
        while self.working:
            with self.cond:
                woken = self.cond.wait(timeout=max(delta.total_milliseconds(), 0) / 1000.0)
            if woken or not self.working:
                break
            self.message.emit()
            next_datetime, delta = self.next_time_delta()
            self.logger.info("下次导入时间：{}".format(next_datetime))


class_logger(SchedImportThread)
