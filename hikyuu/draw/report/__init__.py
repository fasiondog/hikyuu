#!/usr/bin/python
# -*- coding: utf-8 -*-
# cp936
#
# The MIT License (MIT)
#
# Copyright (c) 2010-2026 fasiondog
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

# ===============================================================================
# history:
# 1. 20261221, Added by fasiondog
# ===============================================================================
"""
The factor analysis report layer: composes the results of the existing hikyuu
factor/selector/attribution/performance capabilities into static notebook charts
by reusing the hikyuu.draw plotting primitives
"""
from .ic_report import FactorICReport
from .layer_report import LayerReturnReport
from .attribution_report import AttributionReport
from .factor_analysis_report import (
    FactorAnalysisReport, ICIR_THRESHOLD, MONO_THRESHOLD, P_THRESHOLD, factor_verdict
)
from .charts import save_png

__all__ = [
    'FactorICReport',
    'LayerReturnReport',
    'AttributionReport',
    'FactorAnalysisReport',
    'factor_verdict',
    'save_png',
    'P_THRESHOLD',
    'ICIR_THRESHOLD',
    'MONO_THRESHOLD',
]
