#!/usr/bin/python
# -*- coding: utf-8 -*-
# cp936

import logging

from hikyuu.gui.threads import HkuThread
from hikyuu.util import *
from hikyuu.gui.spot_server import collect, release_nng_senders


class CollectSpotThread(HkuThread):
    def __init__(self, config, hku_config_file):
        super().__init__()
        self.working = True
        self._config = config
        self.hku_config_file = hku_config_file
        self._quotation_server = config.get('collect', 'quotation_server')
        self._interval = config.getint('collect', 'interval', fallback=60 * 60)
        self._phase1_start_time = config.get('collect', 'phase1_start', fallback='09:00')
        self._phase1_end_time = config.get('collect', 'phase1_end', fallback='12:05')
        self._phase2_start_time = config.get('collect', 'phase2_start', fallback='13:00')
        self._phase2_end_time = config.get('collect', 'phase2_end', fallback='15:05')
        self._use_zhima_proxy = config.getboolean('collect', 'use_zhima_proxy', fallback=False)
        self._source = config.get('collect', 'source', fallback='qq')

    def __del__(self):
        try:
            release_nng_senders()
            hku_info("Quit CollectSpotThread")
        except Exception:
            pass

    def _on_terminate(self):
        release_nng_senders()

    @hku_catch(trace=True)
    def run(self):
        self.logger.info("current data source: {}".format(self._source))
        collect(self._quotation_server, self._use_zhima_proxy, self._source, self._interval,
                '{}-{}'.format(self._phase1_start_time,
                               self._phase1_end_time), '{}-{}'.format(self._phase2_start_time, self._phase2_end_time),
                True, stop_event=self._stop_event)


class_logger(CollectSpotThread)
