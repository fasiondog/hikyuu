#!/usr/bin/python
# -*- coding: utf-8 -*-
# cp936
#
# The MIT License (MIT)
#
# Copyright (c) 2010-2017 fasiondog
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
# 1. 20171122, Added by fasiondog
# ===============================================================================

from hikyuu.core import KData, Indicator, SignalBase, ConditionBase, EnvironmentBase, System, TradeManager, htr
from hikyuu.util import in_ipython_frontend

import matplotlib
from matplotlib.pylab import gca as mpl_gca
from matplotlib.pylab import gcf as mpl_gcf
from .matplotlib_draw import set_mpl_params
from .matplotlib_draw import create_figure as mpl_create_figure
from .matplotlib_draw import kplot as mpl_kplot
from .matplotlib_draw import mkplot as mpl_mkplot
from .matplotlib_draw import iplot as mpl_iplot
from .matplotlib_draw import ibar as mpl_ibar
from .matplotlib_draw import sgplot as mpl_sgplot
from .matplotlib_draw import cnplot as mpl_cnplot
from .matplotlib_draw import evplot as mpl_evplot
from .matplotlib_draw import sysplot as mpl_sysplot
from .matplotlib_draw import ax_draw_macd as mpl_ax_draw_macd
from .matplotlib_draw import ax_draw_macd2 as mpl_ax_draw_macd2
from .matplotlib_draw import ax_set_locator_formatter as mpl_ax_set_locator_formatter
from .matplotlib_draw import adjust_axes_show as mpl_adjust_axes_show
from .matplotlib_draw import sys_performance as mpl_sys_performance
from .matplotlib_draw import tm_performance as mpl_tm_performance
from .matplotlib_draw import tm_heatmap as mpl_tm_heatmap
from .matplotlib_draw import tm_year_profit as mpl_tm_year_profit
from .matplotlib_draw import sys_heatmap as mpl_sys_heatmap
from .matplotlib_draw import iheatmap as mpl_iheatmap
from .matplotlib_draw import (DRAWNULL, STICKLINE, DRAWBAND, RGB, PLOYLINE,
                              DRAWLINE, DRAWTEXT, DRAWNUMBER, DRAWTEXT_FIX, DRAWNUMBER_FIX, DRAWSL,
                              DRAWIMG, DRAWICON, DRAWBMP, SHOWICONS, DRAWRECTREL)

import importlib
from functools import wraps

g_draw_engine = 'matplotlib'
g_engine_modules = {}
g_engine_requirements = {
    'bokeh': ('bokeh', 'bokeh>=3.4.0'),
    'echarts': ('pyecharts', 'pyecharts>=2.0.9'),
}


def _load_engine_module(engine):
    if engine in g_engine_modules:
        return g_engine_modules[engine]
    package, requirement = g_engine_requirements[engine]
    try:
        module = importlib.import_module(f'.{engine}_draw', __name__)
    except ModuleNotFoundError as e:
        if e.name == package or (e.name or '').startswith(f'{package}.'):
            g_engine_modules[engine] = None
            return None
        raise
    except ImportError:
        print(htr("Failed to import the '{}' draw engine, please check the installed '{}' version (requires {})")
              .format(engine, package, requirement))
        raise
    g_engine_modules[engine] = module
    return module


def _print_missing_hint(engine):
    package, requirement = g_engine_requirements[engine]
    print(htr("Draw engine '{}' requires the '{}' package, please install it: pip install '{}'")
          .format(engine, package, requirement))


def _get_engine_module(engine, retry=False):
    if retry and g_engine_modules.get(engine, True) is None:
        del g_engine_modules[engine]
        importlib.invalidate_caches()
    return _load_engine_module(engine)


def _get_bokeh_module(retry=False):
    return _get_engine_module('bokeh', retry)


def _get_echarts_module(retry=False):
    return _get_engine_module('echarts', retry)


def __getattr__(name):
    if name.startswith('bk_'):
        module = _get_bokeh_module()
        if module is not None:
            return getattr(module, name[3:])
    elif name.startswith('ec_'):
        module = _get_echarts_module()
        if module is not None:
            return getattr(module, name[3:])
    raise AttributeError(f"module {__name__!r} has no attribute {name!r}")


def get_current_draw_engine():
    global g_draw_engine
    return g_draw_engine


def _make_engine_draw_func(name, mpl_func):
    @wraps(mpl_func)
    def _func(*args, **kwargs):
        engine = get_current_draw_engine()
        if engine == 'echarts':
            module = _get_echarts_module()
        elif engine == 'bokeh':
            module = _get_bokeh_module()
        else:
            return mpl_func(*args, **kwargs)
        return getattr(module, name)(*args, **kwargs) if module is not None else None
    return _func


STICKLINE = _make_engine_draw_func('STICKLINE', STICKLINE)
DRAWBAND = _make_engine_draw_func('DRAWBAND', DRAWBAND)
PLOYLINE = _make_engine_draw_func('PLOYLINE', PLOYLINE)
DRAWLINE = _make_engine_draw_func('DRAWLINE', DRAWLINE)
DRAWTEXT = _make_engine_draw_func('DRAWTEXT', DRAWTEXT)
DRAWTEXT_FIX = _make_engine_draw_func('DRAWTEXT_FIX', DRAWTEXT_FIX)
DRAWNUMBER = _make_engine_draw_func('DRAWNUMBER', DRAWNUMBER)
DRAWNUMBER_FIX = _make_engine_draw_func('DRAWNUMBER_FIX', DRAWNUMBER_FIX)
DRAWSL = _make_engine_draw_func('DRAWSL', DRAWSL)
DRAWIMG = _make_engine_draw_func('DRAWIMG', DRAWIMG)
DRAWICON = _make_engine_draw_func('DRAWICON', DRAWICON)
DRAWBMP = _make_engine_draw_func('DRAWBMP', DRAWBMP)
SHOWICONS = _make_engine_draw_func('SHOWICONS', SHOWICONS)
DRAWRECTREL = _make_engine_draw_func('DRAWRECTREL', DRAWRECTREL)


def set_current_draw_engine(engine):
    global g_draw_engine
    g_draw_engine = engine


def use_draw_engine(engine='matplotlib'):
    """Switch the drawing engine; returns True on success, False if the engine is unknown or
    its dependency package is missing (the current engine is kept in that case)."""
    if engine == 'matplotlib':
        return use_draw_with_matplotlib()
    elif engine == 'bokeh':
        return use_draw_with_bokeh()
    elif engine == 'echarts':
        return use_draw_with_echarts()
    else:
        print(htr("Unknown engine: {}").format(engine))
        return False


def use_draw_with_bokeh():
    bk = _get_bokeh_module(retry=True)
    if bk is None:
        _print_missing_hint('bokeh')
        return False
    if in_ipython_frontend():
        bk.use_bokeh_in_notebook(True)
    set_current_draw_engine('bokeh')

    KData.plot = bk.kplot
    KData.kplot = bk.kplot
    KData.mkplot = bk.mkplot

    Indicator.plot = bk.iplot
    Indicator.bar = bk.ibar
    Indicator.heatmap = bk.iheatmap

    SignalBase.plot = bk.sgplot

    EnvironmentBase.plot = bk.evplot
    ConditionBase.plot = bk.cnplot

    TradeManager.performance = bk.tm_performance
    System.plot = bk.sysplot
    System.performance = bk.sys_performance
    TradeManager.heatmap = bk.tm_heatmap
    TradeManager.year_profit_bar = bk.tm_year_profit
    System.heatmap = bk.sys_heatmap
    return True


def use_draw_with_matplotlib():
    set_current_draw_engine('matplotlib')
    set_mpl_params()

    KData.plot = mpl_kplot
    KData.kplot = mpl_kplot
    KData.mkplot = mpl_mkplot

    Indicator.plot = mpl_iplot
    Indicator.bar = mpl_ibar
    Indicator.heatmap = mpl_iheatmap

    SignalBase.plot = mpl_sgplot

    EnvironmentBase.plot = mpl_evplot
    ConditionBase.plot = mpl_cnplot

    TradeManager.performance = mpl_tm_performance
    System.plot = mpl_sysplot
    System.performance = mpl_sys_performance
    TradeManager.heatmap = mpl_tm_heatmap
    TradeManager.year_profit_bar = mpl_tm_year_profit
    System.heatmap = mpl_sys_heatmap
    return True


def use_draw_with_echarts():
    ec = _get_echarts_module(retry=True)
    if ec is None:
        _print_missing_hint('echarts')
        return False
    set_current_draw_engine('echarts')

    KData.plot = ec.kplot
    KData.kplot = ec.kplot
    KData.mkplot = ec.mkplot

    Indicator.plot = ec.iplot
    Indicator.bar = ec.ibar
    Indicator.heatmap = ec.iheatmap

    SignalBase.plot = ec.sgplot
    EnvironmentBase.plot = ec.evplot
    ConditionBase.plot = ec.cnplot

    TradeManager.performance = ec.tm_performance
    System.plot = ec.sysplot
    System.performance = ec.sys_performance
    TradeManager.heatmap = ec.tm_heatmap
    TradeManager.year_profit_bar = ec.tm_year_profit
    System.heatmap = ec.sys_heatmap
    return True


def use_bokeh_in_notebook(in_notebook=False):
    bk = _get_bokeh_module(retry=True)
    if bk is not None:
        bk.use_bokeh_in_notebook(in_notebook)
    else:
        _print_missing_hint('bokeh')


def create_figure(n=1, figsize=None):
    """Generate a window containing the specified number of axes; at most 4 axes are supported.

    :param int n: the number of the axes
    :param figsize: (width, height)
    :return: (ax1, ax2, ...) depending on the specified number of the axes; None is returned
        when the number is out of [1, 4]
    """
    engine = get_current_draw_engine()
    if engine == 'matplotlib':
        return mpl_create_figure(n, figsize if figsize else (10, 8))
    elif engine == 'bokeh':
        module = _get_bokeh_module()
        return module.create_figure(n, figsize if figsize else (800, 800)) if module else None
    elif engine == 'echarts':
        module = _get_echarts_module()
        return module.create_figure(n, figsize if figsize else (10, 8)) if module else None
    else:
        print(htr("Unknown engine: {}").format(engine))


def gcf():
    engine = get_current_draw_engine()
    if engine == 'matplotlib':
        return mpl_gcf()
    elif engine == 'bokeh':
        module = _get_bokeh_module()
        return module.gcf() if module else None
    elif engine == 'echarts':
        return None
    else:
        print(htr("Unknown engine: {}").format(engine))


def gca():
    engine = get_current_draw_engine()
    if engine == 'matplotlib':
        return mpl_gca()
    elif engine == 'bokeh':
        module = _get_bokeh_module()
        return module.gca() if module else None
    elif engine == 'echarts':
        return None
    else:
        print(htr("Unknown engine: {}").format(engine))


def show_gcf():
    engine = get_current_draw_engine()
    if engine == 'matplotlib':
        pass
    elif engine == 'bokeh':
        module = _get_bokeh_module()
        if module:
            module.show_gcf()
    elif engine == 'echarts':
        pass
    else:
        print(htr("Unknown engine: {}").format(engine))


def ax_draw_macd(axes, kdata, n1=12, n2=26, n3=9):
    """Draw MACD

    :param axes: the specified axes
    :param KData kdata: KData
    :param int n1: the parameter 1 of the MACD indicator
    :param int n2: the parameter 2 of the MACD indicator
    :param int n3: the parameter 3 of the MACD indicator
    """
    engine = get_current_draw_engine()
    if engine == 'matplotlib':
        return mpl_ax_draw_macd(axes, kdata, n1, n2, n3)
    elif engine == 'bokeh':
        module = _get_bokeh_module()
        return module.ax_draw_macd(axes, kdata, n1, n2, n3) if module else None
    elif engine == 'echarts':
        module = _get_echarts_module()
        return module.ax_draw_macd(axes, kdata, n1, n2, n3) if module else None
    else:
        print(htr("Unknown engine: {}").format(engine))


def ax_draw_macd2(axes, ref, kdata, n1=12, n2=26, n3=9):
    """Draw MACD.
    It is drawn in gray when the change of the BAR value is inconsistent with that of the
    reference sequence ref, in red when both BAR and the reference sequence ref rise, and in
    green when both of them fall.

    :param axes: the specified axes
    :param ref: the reference sequence, EMA
    :param KData kdata: KData
    :param int n1: the parameter 1 of the MACD indicator
    :param int n2: the parameter 2 of the MACD indicator
    :param int n3: the parameter 3 of the MACD indicator
    """
    engine = get_current_draw_engine()
    if engine == 'matplotlib':
        return mpl_ax_draw_macd2(axes, ref, kdata, n1, n2, n3)
    elif engine == 'bokeh':
        module = _get_bokeh_module()
        return module.ax_draw_macd2(axes, ref, kdata, n1, n2, n3) if module else None
    elif engine == 'echarts':
        module = _get_echarts_module()
        return module.ax_draw_macd2(axes, ref, kdata, n1, n2, n3) if module else None
    else:
        print(htr("Unknown engine: {}").format(engine))


def adjust_axes_show(axeslist):
    """Adjust the display of the axes that are closely connected up and down, so that the
    minimum tick of the upper axis does not overlap the maximum tick of the lower one.

    :param axeslist: the list of the axes connected up and down (ax1, ax2, ...)
    """
    engine = get_current_draw_engine()
    if engine == 'matplotlib':
        mpl_adjust_axes_show(axeslist)
    elif engine in ('bokeh', 'echarts'):
        pass
    else:
        print(htr("Unknown engine: {}").format(engine))


def ax_set_locator_formatter(axes, dates, typ):
    """Set the date display of the specified axes, and optimize the X-axis display
    according to the specified K-line type

    :param axes: the specified axes
    :param dates: an iterable sequence of Datetime
    :param Query.KType typ: the K-line type
    """
    engine = get_current_draw_engine()
    if engine == 'matplotlib':
        mpl_ax_set_locator_formatter(axes, dates, typ)
    elif engine in ('bokeh', 'echarts'):
        pass
    else:
        print(htr("Unknown engine: {}").format(engine))


# Set the default engine
use_draw_engine('matplotlib')

__all__ = [
    'use_draw_engine',
    'get_current_draw_engine',
    'create_figure',
    'gcf',
    'show_gcf',
    'gca',
    'ax_draw_macd',
    'ax_draw_macd2',
    'use_bokeh_in_notebook',
    'use_draw_with_echarts',
    'DRAWNULL', 'STICKLINE', 'DRAWBAND', 'RGB', 'PLOYLINE', 'DRAWLINE', 'DRAWTEXT', 'DRAWNUMBER',
    'DRAWTEXT_FIX', 'DRAWNUMBER_FIX', 'DRAWSL', 'DRAWIMG', 'DRAWICON', 'DRAWBMP', 'SHOWICONS',
    'DRAWRECTREL'
]
