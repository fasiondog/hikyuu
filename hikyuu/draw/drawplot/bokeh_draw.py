# -*- coding: utf-8 -*-
# cp936
"""
Draw the related charts in the interactive mode, such as the K-line chart and the American K-line chart
"""

import base64
from datetime import timedelta
import html
import math
import mimetypes
import os
from typing import Union

import numpy as np
import pandas as pd

from hikyuu import *
from hikyuu import htr

from bokeh.plotting import figure, ColumnDataSource
from bokeh.models import (BoxAnnotation, ColorBar, DatetimeTickFormatter, Div, FactorRange, HoverTool,
                          ImageURL, Label, LabelSet, LinearColorMapper, Range1d)
from bokeh.layouts import column
from bokeh.palettes import RdYlGn
from bokeh.io import output_notebook, output_file, show

from .common import get_draw_title, format_metric

ICON_PATH = os.path.dirname(os.path.abspath(__file__))


def trans_color(color):
    """Convert the common matplotlib color to the corresponding bokeh color; return the original value if it fails"""
    color_dict = {'r': 'red', 'g': 'green', 'k': 'black', 'b': 'blue', 'y': 'yellow', 'm': 'mediumorchid'}
    return color_dict[color] if color in color_dict else color


def ax_set_xlim(self, *args, **kwargs):
    pass


def ax_set_ylim(self, *args, **kwargs):
    pass


def ax_fill_between(self, *args, **kwargs):
    pass


g_use_in_notbook = False
g_figure = None
g_axes = None
g_use_in_notbook = False


def use_bokeh_in_notebook(in_notebook=False):
    global g_use_in_notbook
    g_use_in_notbook = in_notebook
    if g_use_in_notbook:
        output_notebook()


def gcf():
    """Get the current Axis"""
    global g_figure
    return g_figure


def gca():
    """Get the current figure"""
    global g_axes
    return g_axes


def show_gcf():
    global g_use_in_notbook
    if not g_use_in_notbook:
        output_file("{}/bokeh.html".format(StockManager.instance().tmpdir()))
    show(gcf())


def _set_current(axes, layout=None):
    """Register the current Bokeh plot/layout and return it."""
    global g_figure, g_axes
    g_axes = axes
    if layout is not None:
        g_figure = layout
    elif g_figure is None or not any(c is axes for c in getattr(g_figure, 'children', [])):
        g_figure = column(axes)
    return gcf()


def _clean(values):
    """Replace null/NaN/Inf with NaN for Bokeh ColumnDataSource."""
    result = []
    for v in values:
        x = float(v) if isinstance(v, (int, float, np.floating, np.integer)) else v
        result.append(float('nan') if x is None or (isinstance(x, float) and not math.isfinite(x)) else float(x))
    return result


def _resolve(kdata, *inds):
    """Bind unevaluated indicators to kdata when a context is supplied."""
    if kdata is None:
        return inds
    return tuple(ind(kdata) if isinstance(ind, Indicator) else ind for ind in inds)


def _indicator_x(ind, kref=None):
    """Return (x_values, is_datetime) for an indicator."""
    ref = kref if kref is not None else ind.get_context()
    if ref is not None and len(ref) > 0:
        return [d.datetime() for d in ref.get_datetime_list()], True
    return list(range(len(ind))), False


def _tdx_x(ind, kdata=None, axes=None):
    """Return (x_values, is_datetime) for TDX drawing primitives."""
    if kdata is not None:
        return [d.datetime() for d in kdata.get_datetime_list()], True
    if axes is not None and isinstance(axes.xaxis[0].formatter, DatetimeTickFormatter):
        dates = ind.get_datetime_list()
        if dates:
            return [d.datetime() for d in dates], True
    return _indicator_x(ind)


def _is_datetime_axes(axes):
    return isinstance(axes.xaxis[0].formatter, DatetimeTickFormatter)


def _ensure_axes(axes, new, x_axis_type=None):
    """Return an existing axes or create a new Bokeh figure, updating the current globals."""
    if axes is not None:
        return axes
    if new or gca() is None:
        kwargs = {'width': 800, 'height': 450}
        if x_axis_type:
            kwargs['x_axis_type'] = x_axis_type
        created = figure(**kwargs)
    else:
        created = gca()
    _set_current(created)
    return created


def _cond_true(value):
    return value is not None and math.isfinite(value) and value > 0


def _color(color):
    return trans_color(color) if color is not None else None


def _image_data_uri(path):
    """Read an image file and return a base64 data URI for self-contained HTML."""
    if path.startswith(('http://', 'https://', 'data:')):
        return path
    mime, _ = mimetypes.guess_type(path)
    with open(path, 'rb') as f:
        encoded = base64.b64encode(f.read()).decode('ascii')
    return f'data:{mime or "image/png"};base64,{encoded}'


def create_one_axes_figure(figsize=(800, 450)):
    """Generate a figure containing only 1 axes, and return its axes object

    :param figsize: (width, height)
    :return: ax
    """
    global g_figure
    global g_axes
    g_axes = figure(width=figsize[0], height=figsize[1])
    g_figure = column(g_axes)
    return g_axes


def create_two_axes_figure(figsize=(800, 450)):
    """Generate a figure containing 2 axes, and return the list of the axes

    :param figsize: (width, height)
    :return: (ax1, ax2)    
    """
    global g_figure
    global g_axes
    ax1 = figure(width=figsize[0], height=int(figsize[1] * 0.667))
    ax2 = figure(width=figsize[0], height=int(figsize[1] * 0.333))
    g_figure = column(ax1, ax2)
    g_axes = ax2
    return ax1, ax2


def create_three_axes_figure(figsize=(800, 450)):
    """Generate a figure containing 3 axes, and return the list of the axes

    :param figsize: (width, height)
    :return: (ax1, ax2)    
    """
    global g_figure
    global g_axes
    ax1 = figure(width=figsize[0], height=int(figsize[1] * 0.5))
    ax2 = figure(width=figsize[0], height=int(figsize[1] * 0.25))
    ax3 = figure(width=figsize[0], height=int(figsize[1] * 0.25))
    g_figure = column(ax1, ax2, ax3)
    g_axes = ax3
    return ax1, ax2, ax3


def create_four_axes_figure(figsize=(800, 450)):
    """Generate a figure containing 4 axes, and return the list of the axes

    :param figsize: (width, height)
    :return: (ax1, ax2, ax3, ax4)
    """
    global g_figure
    global g_axes
    heights = [int(figsize[1] * ratio) for ratio in (0.40, 0.20, 0.20, 0.20)]
    axes_list = [figure(width=figsize[0], height=h) for h in heights]
    g_figure = column(*axes_list)
    g_axes = axes_list[-1]
    return tuple(axes_list)


def create_figure(n=1, figsize=(800, 450)):
    """Generate a window containing the specified number of axes; at most 4 axes are supported.

    :param int n: the number of the axes
    :param figsize: (width, height)
    :return: (ax1, ax2, ...) depending on the specified number of the axes; None is returned
        when the number is out of [1, 4]
    """
    if n == 1:
        return create_one_axes_figure(figsize)
    elif n == 2:
        return create_two_axes_figure(figsize)
    elif n == 3:
        return create_three_axes_figure(figsize)
    elif n == 4:
        return create_four_axes_figure(figsize)
    else:
        print(htr("Max support axes number is 4!"))
        return None


def get_date_format(kdata):
    return '@datetime{%F}' if kdata.get_query().ktype \
        in (Query.DAY, Query.WEEK, Query.MONTH, Query.QUARTER, Query.HALFYEAR, Query.YEAR) \
        else '@datetime{%F %H:%M:%S}'


def kplot(kdata, new=True, axes=None, colorup='r', colordown='g'):
    """Draw the K-line chart

    :param KData kdata: the K-line data
    :param bool new:    whether to display in a new window; it takes effect only when axes is not specified
    :param axes:        the specified axes
    :param colorup:     the color of the rectangle where close >= open
    :param colordown:   the color of the rectangle where close < open
    """
    if not kdata:
        print("kdata is None")
        return

    if not axes:
        axes = create_figure() if new or gca() is None else gca()

    k = kdata
    inc_k = [r for r in k if r.close > r.open]
    dec_k = [r for r in k if r.close <= r.open]

    inc_source = ColumnDataSource(
        dict(
            datetime=[r.datetime.datetime() for r in inc_k],
            open=[r.open for r in inc_k],
            high=[r.high for r in inc_k],
            low=[r.low for r in inc_k],
            close=[r.close for r in inc_k],
            amount=[r.amount for r in inc_k],
            volume=[r.volume for r in inc_k]
        )
    )
    dec_source = ColumnDataSource(
        dict(
            datetime=[r.datetime.datetime() for r in dec_k],
            open=[r.open for r in dec_k],
            high=[r.high for r in dec_k],
            low=[r.low for r in dec_k],
            close=[r.close for r in dec_k],
            amount=[r.amount for r in dec_k],
            volume=[r.volume for r in dec_k]
        )
    )

    w = 12 * 60 * 60 * 1000
    colorup = trans_color(colorup)
    colordown = trans_color(colordown)
    axes.segment(x0='datetime', y0='high', x1='datetime', y1='low', color=colorup, source=inc_source)
    axes.segment(x0='datetime', y0='high', x1='datetime', y1='low', color=colordown, source=dec_source)
    axes.vbar(
        x='datetime', width=w, top='close', bottom='open', fill_color="white", line_color=colorup, source=inc_source
    )
    axes.vbar(
        x='datetime', width=w, top='open', bottom='close', fill_color="green", line_color=colordown, source=dec_source
    )
    axes.add_tools(
        HoverTool(
            tooltips=[
                ("index", "$index"), (htr('Date'), get_date_format(k)), (htr('Open'), "@open{0.0000}"),
                (htr('High'), "@high{0.0000}"), (htr('Low'), "@low{0.0000}"), (htr('Close'), "@close{0.0000}"),
                (htr('Amount'), "@amount{0.0000}"), (htr('Volume'), "@volume{0.0000}")
            ],
            formatters={"@datetime": "datetime"}
        )
    )

    axes.xaxis[0].formatter = DatetimeTickFormatter()
    axes.title.text = k.get_stock().name
    axes.title.align = "center"
    axes.title.text_font_size = "16px"

    last_record = kdata[-1]
    color = colorup if last_record.close > kdata[-2].close else colordown
    text = htr('{} Open:{:.2f} High:{:.2f} Low:{:.2f} Close:{:.2f} Change:{:.2f}%').format(
        last_record.datetime, last_record.open, last_record.high, last_record.low, last_record.close,
        100 * (last_record.close - kdata[-2].close) / kdata[-2].close)

    label = Label(
        x=axes.width * 0.01,
        y=axes.height * 0.82,
        x_units='screen',
        y_units='screen',
        text=text,
        text_font_size='14px',
        text_color=color,
        background_fill_color='white',
        background_fill_alpha=0.5
    )
    axes.add_layout(label)

    return gcf()


def mkplot(kdata, new=True, axes=None, colorup='r', colordown='g', ticksize=3):
    """Draw the American K-line chart

    :param KData kdata: the K-line data
    :param bool new:    whether to display in a new window; it takes effect only when axes is not specified
    :param axes:        the specified axes
    :param colorup:     the color of the lines where close >= open
    :param colordown:   the color of the lines where close < open
    :param ticksize:    open/close tick marker in points
    """
    if not kdata:
        print("kdata is None")
        return None

    if axes is None:
        axes = create_one_axes_figure() if new or gca() is None else gca()

    xs = [r.datetime.datetime() for r in kdata]
    opens = [r.open for r in kdata]
    highs = [r.high for r in kdata]
    lows = [r.low for r in kdata]
    closes = [r.close for r in kdata]
    colorup = trans_color(colorup)
    colordown = trans_color(colordown)
    colors = [colorup if r.close >= r.open else colordown for r in kdata]

    spacing_ms = ((xs[-1] - xs[0]).total_seconds() * 1000 / (len(xs) - 1) if len(xs) > 1
                  else 12 * 60 * 60 * 1000)
    tick_ms = spacing_ms * 0.25 * ticksize / 3.0

    tick_delta = timedelta(milliseconds=tick_ms)
    source = ColumnDataSource(dict(
        datetime=xs, open_x=[x - tick_delta for x in xs], close_x=[x + tick_delta for x in xs],
        open=opens, high=highs, low=lows, close=closes, color=colors,
    ))
    axes.segment(x0='datetime', y0='low', x1='datetime', y1='high',
                 line_color='color', line_width=1, source=source)
    axes.segment(x0='open_x', y0='open', x1='datetime', y1='open',
                 line_color='color', line_width=2, source=source)
    axes.segment(x0='datetime', y0='close', x1='close_x', y1='close',
                 line_color='color', line_width=2, source=source)
    axes.add_tools(
        HoverTool(
            tooltips=[
                ("index", "$index"), (htr('Date'), get_date_format(kdata)),
                (htr('Open'), "@open{0.0000}"), (htr('High'), "@high{0.0000}"),
                (htr('Low'), "@low{0.0000}"), (htr('Close'), "@close{0.0000}"),
            ],
            formatters={"@datetime": "datetime"}
        )
    )
    axes.xaxis[0].formatter = DatetimeTickFormatter()
    axes.title.text = get_draw_title(kdata)
    axes.title.align = "center"
    axes.title.text_font_size = "16px"

    last_record = kdata[-1]
    color = colorup if last_record.close > kdata[-2].close else colordown
    text = htr('{} Open:{:.2f} High:{:.2f} Low:{:.2f} Close:{:.2f}').format(
        last_record.datetime, last_record.open, last_record.high, last_record.low, last_record.close
    )
    axes.add_layout(
        Label(
            x=axes.width * 0.01, y=axes.height * 0.82, x_units='screen', y_units='screen',
            text=text, text_font_size='14px', text_color=color,
            background_fill_color='white', background_fill_alpha=0.5
        )
    )
    return _set_current(axes)


def get_color(index):
    """Get the color specified by index; return the color of index=0 if it does not exist"""
    color_list = ['blue', 'orange', 'green', 'red', 'purple', 'darkgoldenrod', 'pink', 'darkcyan']
    return color_list[index] if index in range(len(color_list)) else color_list[0]


def iplot(
    indicator,
    new=True,
    axes=None,
    kref=None,
    legend_on=False,
    text_on=False,
    text_color='k',
    zero_on=False,
    label=None,
    linestyle='-',
    *args,
    **kwargs
):
    """Draw the indicator curve

    :param Indicator indicator: the Indicator instance
    :param axes:            the specified axes
    :param new:             whether to display in a new window; it takes effect only when axes is not specified
    :param kref:            the referenced K-line data, used to draw the date X coordinate
    :param legend_on:       whether to turn on the legend
    :param text_on:         whether to display the indicator name and its parameters in the upper left corner
    :param text_color:      the color of the indicator name text, black by default
    :param zero_on:         whether to draw a straight line on the y=0 axis
    :param str label:       the text displayed by the label; it takes effect when text_on and legend_on are True
    :param linestyle:       the line style
    :param args:            the pylab plot arguments
    :param kwargs:          the pylab plot arguments, such as marker (the marker type),
                             markerfacecolor (the marker color) and
                             markeredgecolor (the marker edge color)
    """
    if not indicator:
        print("indicator is None")
        return

    if not axes:
        axes = create_figure() if new or gca() is None else gca()

    if not label:
        label = "%s %.2f" % (indicator.long_name, indicator[-1])

    line_color = get_color(len(axes.tags)) if 'color' not in kwargs else trans_color(kwargs['color'])

    width = 1
    line_dash = {'-': 'solid', '--': 'dashed', ':': 'dotted', '-.': 'dashdot'}.get(linestyle, linestyle)
    py_indicator = [None if x == constant.null_price else x for x in indicator]
    if kref:
        x_value = [r.datetime() for r in kref.get_datetime_list()]
        source = ColumnDataSource(dict(datetime=x_value, value=py_indicator))
        if legend_on:
            axes.line(
                x='datetime', y='value', legend_label=label, line_width=width, line_color=line_color,
                line_dash=line_dash, source=source
            )
            axes.legend.location = "top_left"
        else:
            axes.line(
                x='datetime', y='value', line_width=width, line_color=line_color, line_dash=line_dash, source=source
            )
        axes.add_tools(
            HoverTool(
                tooltips=[
                    ("index", "$index"), (htr('Indicator'), indicator.name), (htr('Date'), get_date_format(kref)),
                    (htr('Value'), "@value{0.0000}")
                ],
                formatters={"@datetime": "datetime"}
            )
        )
        axes.xaxis[0].formatter = DatetimeTickFormatter()
    else:
        x_value = list(range(len(indicator)))
        source = ColumnDataSource(dict(datetime=x_value, value=py_indicator))
        if legend_on:
            axes.line(
                x='datetime', y='value', legend_label=label, line_width=width, line_color=line_color,
                line_dash=line_dash, source=source
            )
            axes.legend.location = "top_left"
        else:
            axes.line(
                x='datetime', y='value', line_width=width, line_color=line_color, line_dash=line_dash, source=source
            )
        axes.add_tools(
            HoverTool(tooltips=[("index", "$index"),
                                (htr('Indicator'), indicator.name),
                                (htr('Value'), "@value{0.0000}")]))

    if zero_on:
        axes.line(x=x_value, y=[0 for i in range(len(indicator))], line_color='black')

    if text_on:
        label = Label(
            x=int(axes.width * 0.01),
            y=int(axes.height * 0.88),
            x_units='screen',
            y_units='screen',
            text=label,
            text_font_size='14px',
            text_color=trans_color(text_color),
            background_fill_color='white',
            background_fill_alpha=0.5
        )
        axes.add_layout(label)

    axes.tags.append(line_color)
    return gcf()


def ibar(
    indicator,
    new=True,
    axes=None,
    kref=None,
    legend_on=False,
    text_on=False,
    text_color='k',
    label=None,
    width=0.4,
    color='r',
    edgecolor='r',
    zero_on=False,
    *args,
    **kwargs
):
    """Draw the indicator bar chart

    :param Indicator indicator: the Indicator instance
    :param axes:       the specified axes
    :param new:        whether to display in a new window; it takes effect only when axes is not specified
    :param kref:       the referenced K-line data, used to draw the date X coordinate
    :param legend_on:  whether to turn on the legend
    :param text_on:    whether to display the indicator name and its parameters in the upper left corner
    :param text_color: the color of the indicator name text, black by default
    :param str label:  the text displayed by the label; it takes effect when text_on and legend_on are True
    :param zero_on:    whether to draw a straight line on the y=0 axis
    :param width:      the width of the bar
    :param color:      the color of the bar
    :param edgecolor:  the edge color of the bar
    :param args:       the pylab plot arguments
    :param kwargs:     the pylab plot arguments
    """
    if not indicator:
        print("indicator is None")
        return

    if not axes:
        axes = create_figure() if new or gca() is None else gca()

    if not label:
        label = "%s %.2f" % (indicator.long_name, indicator[-1])

    line_color = trans_color(color)

    py_indicator = [None if x == constant.null_price else x for x in indicator]
    if kref:
        width = 12 * 60 * 60 * 1000
        x_value = [r.datetime() for r in kref.get_datetime_list()]
        source = ColumnDataSource(dict(datetime=x_value, value=py_indicator))
        if legend_on:
            axes.vbar(x='datetime', top='value', legend_label=label, width=width, color=line_color, source=source)
            axes.legend.location = "top_left"
        else:
            axes.vbar(x='datetime', top='value', width=width, color=line_color, source=source)
        axes.add_tools(
            HoverTool(
                tooltips=[
                    ("index", "$index"), (htr('Indicator'), indicator.name), (htr('Date'), get_date_format(kref)),
                    (htr('Value'), "@value{0.0000}")
                ],
                formatters={"@datetime": "datetime"}
            )
        )
        axes.xaxis[0].formatter = DatetimeTickFormatter()
    else:
        width = 0.5
        x_value = list(range(len(indicator)))
        source = ColumnDataSource(dict(datetime=x_value, value=py_indicator))
        if legend_on:
            axes.vbar(x='datetime', top='value', legend_label=label, width=width, color=line_color, source=source)
            axes.legend.location = "top_left"
        else:
            axes.vbar(x='datetime', top='value', width=width, color=line_color, source=source)
        axes.add_tools(
            HoverTool(tooltips=[("index", "$index"),
                                (htr('Indicator'), indicator.name),
                                (htr('Value'), "@value{0.0000}")]))

    if text_on:
        label = Label(
            x=int(axes.width * 0.01),
            y=int(axes.height * 0.88),
            x_units='screen',
            y_units='screen',
            text=label,
            text_font_size='14px',
            text_color=trans_color(text_color),
            background_fill_color='white',
            background_fill_alpha=0.5
        )
        axes.add_layout(label)

    axes.tags.append(line_color)
    return gcf()


def ax_draw_macd(axes, kdata, n1=12, n2=26, n3=9):
    """Draw MACD

    :param axes: the specified axes
    :param KData kdata: KData
    :param int n1: the parameter 1 of the MACD indicator
    :param int n2: the parameter 2 of the MACD indicator
    :param int n3: the parameter 3 of the MACD indicator
    """
    macd = MACD(CLOSE(kdata), n1, n2, n3)
    bmacd, fmacd, smacd = macd.get_result(0), macd.get_result(1), macd.get_result(2)

    text = 'MACD(%s,%s,%s) DIF:%.2f, DEA:%.2f, BAR:%.2f' % (n1, n2, n3, fmacd[-1], smacd[-1], bmacd[-1])
    label = Label(
        x=int(axes.width * 0.01),
        y=int(axes.height * 0.88),
        x_units='screen',
        y_units='screen',
        text=text,
        text_font_size='14px',
        background_fill_color='white',
        background_fill_alpha=0.5
    )
    axes.add_layout(label)

    bmacd.bar(axes=axes, kref=kdata, color='red')

    fmacd.plot(axes=axes, legend_on=False, text_on=False, kref=kdata)
    smacd.plot(axes=axes, legend_on=False, text_on=False, kref=kdata)

    return gcf()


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
    macd = MACD(CLOSE(kdata), n1, n2, n3)
    bmacd, fmacd, smacd = macd.get_result(0), macd.get_result(1), macd.get_result(2)

    text = 'MACD(%s,%s,%s) DIF:%.2f, DEA:%.2f, BAR:%.2f' % (n1, n2, n3, fmacd[-1], smacd[-1], bmacd[-1])
    label = Label(
        x=int(axes.width * 0.01),
        y=int(axes.height * 0.88),
        x_units='screen',
        y_units='screen',
        text=text,
        text_font_size='14px',
        background_fill_color='white',
        background_fill_alpha=0.5
    )
    axes.add_layout(label)

    pre_ref = REF(ref, 1)
    pre_bmacd = REF(bmacd, 1)
    x1 = IF((ref < pre_ref) & (bmacd < pre_bmacd), bmacd, 0)
    x2 = IF((ref > pre_ref) & (bmacd > pre_bmacd), bmacd, 0)
    x3 = IF(NOT((ref < pre_ref) & (bmacd < pre_bmacd)) & NOT((ref > pre_ref) & (bmacd > pre_bmacd)), bmacd, 0)

    x1.bar(axes=axes, kref=kdata, color='#BFBFBF')
    x2.bar(axes=axes, kref=kdata, color='red')
    x3.bar(axes=axes, kref=kdata, color='green')

    fmacd.plot(axes=axes, legend_on=False, text_on=False, kref=kdata)
    smacd.plot(axes=axes, legend_on=False, text_on=False, kref=kdata)

    return gcf()


def sgplot(sg, new=True, axes=None, style=1, kdata=None):
    """Draw the buy/sell signals

    :param SignalBase sg: the signal generator
    :param new: it takes effect only when axes is not specified; when True, a new window object is
        created and the drawing is done in it
    :param axes: the axes object in which to draw
    :param style: 1 | 2, the drawing style of the signal arrows
    :param KData kdata: the specified KData (i.e. the trading object of the signal generator);
        when it is None, the signal generator is assumed to have its trading object specified,
        otherwise this argument is used as the trading object
    """
    kdata = sg.to if kdata is None else kdata
    date_index = dict([(d, i) for i, d in enumerate(kdata.get_datetime_list())])

    if axes is None:
        if new:
            axes = create_figure()
            kplot(kdata, axes=axes)
        else:
            axes = gca()

    height = max(kdata.high) - min(kdata.low)

    buy_dates = sg.get_buy_signal()
    buy_y = []
    for d in buy_dates:
        if d not in date_index:
            continue
        pos = date_index[d]
        krecord = kdata[pos]
        x = krecord.datetime.datetime().timestamp() * 1000
        if pos > 0:
            x = x - (krecord.datetime - kdata[pos - 1].datetime).ticks * 0.001 / 2
        buy_y.append(krecord.low - height * 0.05)
        label = Label(
            x=x,
            y=krecord.low - height * 0.1,
            text='B',
            text_font_size='14px',
            text_color='red',
        )
        axes.add_layout(label)
    axes.scatter(x=[d.datetime() for d in buy_dates], y=buy_y, marker='triangle',
                 fill_color='red', line_color='red', size=10)

    sell_dates = sg.get_sell_signal()
    sell_y = []
    for d in sell_dates:
        if d not in date_index:
            continue
        pos = date_index[d]
        krecord = kdata[pos]
        x = krecord.datetime.datetime().timestamp() * 1000
        if pos > 0:
            x = x - (krecord.datetime - kdata[pos - 1].datetime).ticks * 0.001 / 2
        sell_y.append(krecord.high + height * 0.05)
        label = Label(
            x=x,
            y=krecord.high + height * 0.08,
            text='S',
            text_font_size='14px',
            text_color='blue',
        )
        axes.add_layout(label)
    axes.scatter(
        x=[d.datetime() for d in sell_dates], y=sell_y, marker='inverted_triangle',
        fill_color='blue', line_color='blue', size=10
    )

    return gcf()


def _heatmap_figure(x_labels, y_labels, values_map, annotations, title, v_limit, axes=None):
    """Build a Bokeh year-month heatmap with optional cell annotations."""
    xs, ys, rets, texts = [], [], [], []
    for yi, year in enumerate(y_labels):
        for xi, month in enumerate(x_labels):
            val = values_map.get((year, month))
            if val is None or not math.isfinite(val):
                continue
            xs.append(xi)
            ys.append(yi)
            rets.append(float(val))
            texts.append(annotations.get((year, month), f'{val:.2f}'))

    mapper = LinearColorMapper(palette=RdYlGn[11], low=-v_limit, high=v_limit, nan_color='white')
    if axes is None:
        axes = figure(
            width=800, height=450,
            x_range=FactorRange(*[str(m) for m in x_labels]),
            y_range=FactorRange(*[str(y) for y in y_labels]),
            x_axis_label=htr('Month'), y_axis_label=htr('Year'), title=title,
        )
    source = ColumnDataSource(dict(
        x=xs, y=ys,
        left=[x - 0.5 for x in xs], right=[x + 0.5 for x in xs],
        bottom=[y - 0.5 for y in ys], top=[y + 0.5 for y in ys],
        ret=rets, text=texts,
    ))
    axes.quad(
        left='left', right='right', bottom='bottom', top='top',
        fill_color={'field': 'ret', 'transform': mapper}, line_color='white', source=source
    )
    axes.add_layout(LabelSet(
        x='x', y='y', text='text', source=source, text_align='center', text_baseline='middle'
    ))
    axes.add_layout(ColorBar(
        color_mapper=mapper, title=htr('Return (%)'), orientation='horizontal'
    ), 'below')
    return _set_current(axes)


def iheatmap(ind, axes=None):
    """Draw the year-month return heatmap of the indicator

    The indicator return = (the value at the end of the current month - the value at the end of
    the last month) / the value at the end of the last month * 100

    The indicator should have been calculated (i.e. it has values) and be a time series

    :param ind: the specified indicator
    :param axes: the specified Bokeh figure; None by default, which means a new figure is created
    :return: the current Bokeh layout
    """
    if len(ind) == 0:
        hku_error(htr("The indicator length is 0; the indicator should have been calculated (i.e. it has values)"))
        return None

    dates = ind.get_datetime_list()
    if len(dates) == 0:
        hku_error(htr("Failed to get the date list! The indicator should be a time series"))
        return None

    values = ind.value_to_np()
    if values.dtype.names is not None:
        values = values[values.dtype.names[0]]
    data = pd.DataFrame({'date': dates, 'value': values})
    data = data[(data[['value']] != 0).all(axis=1)]
    data['year'] = data['date'].apply(lambda v: v.year)
    data['month'] = data['date'].apply(lambda v: v.month)

    monthly = data.groupby(['year', 'month']).last()['value'].reset_index()
    if len(monthly) < 2:
        hku_warn(htr("Insufficient monthly data!"))
        return None

    monthly['return'] = ((monthly['value'] - monthly['value'].shift(1)) / monthly['value'].shift(1)) * 100.
    pivot = monthly.pivot_table(index='year', columns='month', values='return')
    years = list(pivot.index)
    months = list(pivot.columns)
    values_map = {(year, month): pivot.loc[year, month]
                  for year in years for month in months if math.isfinite(pivot.loc[year, month])}
    annotations = {key: f'{value:.2f}' for key, value in values_map.items()}
    v_limit = max(monthly['return'].abs().max(), 5)
    return _heatmap_figure(months, years, values_map, annotations,
                           htr('Year-Month Return (%) Heatmap'), v_limit, axes)


def _validity_boxes(axes, xs, is_datetime, flags, upcolor, downcolor, alpha):
    """Build contiguous BoxAnnotation bands covering the full height of axes."""
    if len(xs) == 0:
        return []
    if is_datetime and len(xs) > 1:
        spacing_ms = (xs[-1] - xs[0]).total_seconds() * 1000 / (len(xs) - 1)
        pad = timedelta(milliseconds=spacing_ms / 2)
    elif is_datetime:
        pad = timedelta(days=0.5)
    else:
        pad = 0.5
    boxes = []
    start = 0
    for i in range(1, len(flags) + 1):
        if i == len(flags) or flags[i] != flags[start]:
            boxes.append(BoxAnnotation(
                left=xs[start] - pad, right=xs[i - 1] + pad,
                bottom=0, top=axes.height, bottom_units='canvas', top_units='canvas',
                fill_color=_color(upcolor if flags[start] else downcolor),
                fill_alpha=alpha, line_alpha=0, level='underlay',
            ))
            start = i
    return boxes


def _draw_validity(axes, dates, flags, upcolor, downcolor, alpha):
    """Add validity band annotations to axes, matching its x-axis type."""
    if _is_datetime_axes(axes):
        xs = [d.datetime() for d in dates]
        is_datetime = True
    else:
        xs = list(range(len(dates)))
        is_datetime = False
    for box in _validity_boxes(axes, xs, is_datetime, flags, upcolor, downcolor, alpha):
        axes.add_layout(box)
    return axes


def _validity_axes(kdata, new):
    """Return the axes for the validity bands and optionally draw the K-line chart above it."""
    if new:
        ax_price, ax_env = create_two_axes_figure()
        kplot(kdata, axes=ax_price)
        ax_env.x_range = ax_price.x_range
        ax_env.xaxis[0].formatter = ax_price.xaxis[0].formatter
        ax_env.y_range = Range1d(-1.2, 1.2)
        return ax_env
    if gca() is not None:
        return gca()
    ax_env = figure(width=800, height=200, x_axis_type='datetime', y_range=Range1d(-1.2, 1.2))
    _set_current(ax_env)
    return ax_env


def evplot(ev, ref_kdata, new=True, axes=None, upcolor='red', downcolor='blue', alpha=0.2):
    """Draw the market environment (the validity judgment) as bands in its own panel

    :param EnvironmentBase ev: the market environment
    :param KData ref_kdata: used as the date reference
    :param bool new: it takes effect only when axes is not specified
    :param axes: the specified Bokeh figure
    :param upcolor: the color when the environment is valid
    :param downcolor: the color when the environment is invalid
    :param alpha: the transparency
    :return: the current Bokeh layout
    """
    ref_dates = ref_kdata.get_datetime_list()
    flags = [bool(ev.is_valid(d)) for d in ref_dates]
    if axes is None:
        axes = _validity_axes(ref_kdata, new)
    _draw_validity(axes, ref_dates, flags, upcolor, downcolor, alpha)
    return _set_current(axes)


def cnplot(cn, new=True, axes=None, kdata=None, upcolor='red', downcolor='blue', alpha=0.2):
    """Draw the condition (the system valid condition) as bands in its own panel

    :param ConditionBase cn: the condition base
    :param bool new: it takes effect only when axes is not specified
    :param axes: the specified Bokeh figure
    :param KData kdata: the specified KData; when None, cn.to is used
    :param upcolor: the color when the condition is valid
    :param downcolor: the color when the condition is invalid
    :param alpha: the transparency
    :return: the current Bokeh layout
    """
    if kdata is None:
        kdata = cn.to
    else:
        cn.to = kdata

    ref_dates = kdata.get_datetime_list()
    flags = [bool(cn.is_valid(d)) for d in ref_dates]
    if axes is None:
        axes = _validity_axes(kdata, new)
    _draw_validity(axes, ref_dates, flags, upcolor, downcolor, alpha)
    return _set_current(axes)


def sysplot(sys, new=True, axes=None, style=1, only_draw_close=False):
    """Draw the actual buy/sell signals of the system

    :param SystemBase sys: the system instance
    :param bool new: it takes effect only when axes is not specified
    :param axes: the specified Bokeh figure
    :param style: 1 | 2, the drawing style of the signal arrows
    :param bool only_draw_close: do not draw the K-line, and draw the close only
    :return: the current Bokeh layout
    """
    kdata = sys.to
    if not kdata:
        print("kdata is None")
        return None

    if axes is None:
        axes = create_one_axes_figure() if new or gca() is None else gca()

    if only_draw_close:
        iplot(kdata.close, axes=axes, kref=kdata)
    else:
        kplot(kdata, axes=axes)

    date_index = {d: i for i, d in enumerate(kdata.get_datetime_list())}
    height = max(kdata.high) - min(kdata.low)
    buy_dates, sell_dates = [], []
    for t in sys.tm.get_trade_list():
        if t.business in (BUSINESS.BUY, BUSINESS.BUY_SHORT):
            buy_dates.append(t.datetime)
        elif t.business in (BUSINESS.SELL, BUSINESS.SELL_SHORT):
            sell_dates.append(t.datetime)

    buy_dates = [d for d in buy_dates if d in date_index]
    sell_dates = [d for d in sell_dates if d in date_index]
    buy_x = [d.datetime() for d in buy_dates]
    sell_x = [d.datetime() for d in sell_dates]
    buy_y = [kdata[date_index[d]].low - height * 0.05 for d in buy_dates]
    sell_y = [kdata[date_index[d]].high + height * 0.05 for d in sell_dates]

    if buy_x:
        axes.scatter(x=buy_x, y=buy_y, marker='triangle', fill_color='red', line_color='red', size=10)
        axes.add_layout(LabelSet(
            source=ColumnDataSource(dict(x=buy_x, y=[y - height * 0.02 for y in buy_y], text=['B'] * len(buy_x))),
            x='x', y='y', text='text', text_color='red', text_align='center', text_baseline='top'
        ))
    if sell_x:
        axes.scatter(x=sell_x, y=sell_y, marker='inverted_triangle', fill_color='blue', line_color='blue', size=10)
        axes.add_layout(LabelSet(
            source=ColumnDataSource(dict(x=sell_x, y=[y + height * 0.02 for y in sell_y], text=['S'] * len(sell_x))),
            x='x', y='y', text='text', text_color='blue', text_align='center', text_baseline='bottom'
        ))
    return _set_current(axes)


def _performance_layout(tm, query, ref_stk, ext=True, log=False):
    """Build the Bokeh performance layout shared by tm_performance and sys_performance."""
    sh000001_k = get_kdata('sh000001', query)
    ref_dates = sh000001_k.get_datetime_list()
    ref_k = ref_stk.get_kdata(query)

    funds_list = tm.get_funds_list(ref_dates)
    funds = VALUE([f.net_assets for f in funds_list])
    funds_return = [f.net_assets / f.total_base if f.total_base != 0.0 else constant.null_price
                    for f in funds_list]
    funds_return = VALUE(funds_return, align_dates=ref_dates)
    ref_return = ALIGN(ROCR(ref_k.close, 0), ref_dates)

    per = tm.get_performance(sh000001_k[-1].datetime, ext=ext)
    text = per.report()
    max_pullback = MDD(funds)[-1]
    mdd_current = MDD_CURRENT(funds)[-1]

    flow_by_day = {}
    for tr in tm.get_trade_list():
        day = Datetime(tr.datetime.date())
        if tr.business == BUSINESS.CHECKIN:
            flow_by_day[day] = flow_by_day.get(day, 0.0) + tr.real_price
        elif tr.business == BUSINESS.CHECKOUT:
            flow_by_day[day] = flow_by_day.get(day, 0.0) - tr.real_price

    nat_days = []
    day = Datetime(ref_dates[0].date())
    end_day = Datetime(ref_dates[-1].date())
    while day <= end_day:
        nat_days.append(day)
        day = day + Days(1)
    nat_values = [f.net_assets for f in tm.get_funds_list(DatetimeList(nat_days))]

    rets = []
    for i in range(1, len(nat_days)):
        prev = nat_values[i - 1]
        if prev <= 0.0:
            continue
        r = (nat_values[i] - flow_by_day.get(nat_days[i], 0.0) - prev) / prev
        if math.isfinite(r):
            rets.append(r)

    sharp = 0.0
    if len(rets) >= 2:
        mean_ret = sum(rets) / len(rets)
        var = sum((r - mean_ret) ** 2 for r in rets) / (len(rets) - 1)
        sigma = math.sqrt(var) * math.sqrt(365) * 100.0
        bond = ZHBOND10(ref_dates)
        rf_vals = [bond[i] for i in range(len(bond)) if math.isfinite(bond[i])]
        if rf_vals and sigma != 0.0:
            sharp = (mean_ret * 365 * 100.0 - sum(rf_vals) / len(rf_vals)) / sigma

    invest_total = per['Total Invested Principal'] + per['Total Invested Assets']
    cur_fund = per['Current Total Assets']
    t1 = htr('Total Invested Assets: {:<.2f}    Current Total Assets: {:<.2f}    Current Profit: {:<.2f}').format(
        invest_total, cur_fund, cur_fund - invest_total)
    t2 = htr(
        'Current Strategy Return: {:<.2f}%    Annualized Return: {:<.2f}%    Max Drawdown: {:<.2f}%'
        '    Current Drawdown from Peak: {:<.2f}%').format(
            funds_return[-1] * 100 - 100, per['Account Avg Annual Return %'], max_pullback, mdd_current)
    t3 = htr('Win Rate: {}    Avg Win/Avg Loss: 1 : {}    Sharpe Ratio: {}').format(
        format_metric(per['Win Rate %'], '%'), format_metric(per['Avg Win / Avg Loss Ratio']),
        format_metric(sharp))

    xs = [d.datetime() for d in ref_dates]
    ref_name = f"{ref_stk.name}({ref_stk.market_code})"
    fund_name = htr('{} Cumulative Return {:<.2f}%').format(tm.name, funds_return[-1] * 100.)
    line = figure(
        width=1000, height=450, x_axis_type='datetime',
        y_axis_type='log' if log else 'linear',
        title=htr('Account({}) Cumulative Return').format(tm.name),
    )
    ref_source = ColumnDataSource(dict(datetime=xs, value=_clean(ref_return)))
    fund_source = ColumnDataSource(dict(datetime=xs, value=_clean(funds_return)))
    line.line(x='datetime', y='value', source=ref_source, legend_label=ref_name, line_width=2)
    line.line(x='datetime', y='value', source=fund_source, legend_label=fund_name, line_width=2, color='red')
    line.legend.location = 'top_left'
    line.add_tools(HoverTool(
        tooltips=[(htr('Date'), '@datetime{%F}'), (htr('Value'), '@value{0.0000}')],
        formatters={"@datetime": "datetime"}
    ))

    summary = Div(text='<pre>' + html.escape(t1 + '\n\n' + t2 + '\n\n' + t3) + '</pre>')
    report = Div(text='<pre>' + html.escape(text) + '</pre>')
    return _set_current(line, column(line, summary, report))


def tm_performance(tm, query, ref_stk=None, ext=True, log=False):
    """Draw the account cumulative return curve and performance report

    :param TradeManager tm: the account (the TradeManager) instance
    :param Query query: the query for the date range
    :param Stock ref_stk: the reference stock, sh000300 (the CSI 300) by default
    :param bool ext: whether to calculate the extended information
    :param bool log: whether the Y axis uses logarithmic coordinates
    :return: the current Bokeh layout
    """
    if ref_stk is None:
        ref_stk = get_stock('sh000300')
    return _performance_layout(tm, query, ref_stk, ext=ext, log=log)


def sys_performance(sys, ref_stk=None, ext=True, log=False):
    """Draw the system performance, i.e. the account cumulative return curve

    :param SystemBase sys: the SYS instance
    :param Stock ref_stk: the reference stock, sh000300 (the CSI 300) by default
    :param bool ext: whether to calculate the extended information
    :param bool log: whether the Y axis uses logarithmic coordinates
    :return: the current Bokeh layout
    """
    if ref_stk is None:
        ref_stk = get_stock('sh000300')
    return tm_performance(sys.tm, sys.query, ref_stk, ext=ext, log=log)


def tm_heatmap(tm, start_date, end_date=None, axes=None, show_high_low=False):
    """Draw the year-month return heatmap of the account

    :param tm: the trade manager (the account)
    :param start_date: the start date
    :param end_date: the end date, today by default
    :param axes: the specified Bokeh figure; None by default, which means a new figure is created
    :param show_high_low: whether to display the monthly highest and lowest returns
    :return: the current Bokeh layout
    """
    if end_date is None or end_date == Datetime():
        end_date = Datetime.today() + Days(1)

    dates = get_date_range(start_date, end_date)
    if len(dates) == 0:
        hku_error(htr("No data, please check the date range! start_date={}, end_date={}"), start_date, end_date)
        return None

    funds = tm.get_funds_curve(dates)
    if len(funds) == 0:
        hku_error(
            htr("Failed to get the tm return curve, please check the tm initial date!"
                " tm.init_datetime={} start_date={}, end_date={}"), tm.init_datetime, start_date, end_date)
        return None

    data = pd.DataFrame({'date': dates, 'value': funds})
    data = data[(data[['value']] != 0).all(axis=1)]
    data['year'] = data['date'].apply(lambda v: v.year)
    data['month'] = data['date'].apply(lambda v: v.month)

    monthly = data.groupby(['year', 'month']).agg(
        last_value=('value', 'last'),
        max_value=('value', 'max'),
        min_value=('value', 'min')
    ).reset_index()
    if len(monthly) < 2:
        hku_warn(htr("Insufficient monthly data!"))
        return None

    monthly['return'] = ((monthly['last_value'] - monthly['last_value'].shift(1)) /
                         monthly['last_value'].shift(1)) * 100.
    monthly['prev_last'] = monthly['last_value'].shift(1)
    monthly['max_return'] = ((monthly['max_value'] - monthly['prev_last']) / monthly['prev_last']) * 100.
    monthly['min_return'] = ((monthly['min_value'] - monthly['prev_last']) / monthly['prev_last']) * 100.

    pivot = monthly.pivot_table(index='year', columns='month', values='return')
    years = list(pivot.index)
    months = [m for m in range(1, 13) if m in pivot.columns]
    annual_col = htr('Annual Return')
    x_labels = months + [annual_col]

    yearly_value = monthly.groupby('year').last()['last_value'].reset_index()
    yearly_first = data.groupby('year').first()['value'].reset_index()
    yearly_value['year_return'] = (
        (yearly_value['last_value'] - yearly_value['last_value'].shift(1)) /
        yearly_value['last_value'].shift(1)) * 100.
    yearly_value.loc[0, 'year_return'] = (
        (yearly_value.loc[0, 'last_value'] - yearly_first.loc[0, 'value']) / yearly_first.loc[0, 'value']) * 100.

    values_map = {}
    annotations = {}
    for year in years:
        for month in months:
            ret = pivot.loc[year, month] if (year in pivot.index and month in pivot.columns) else None
            if ret is not None and math.isfinite(ret):
                values_map[(year, month)] = ret
                if show_high_low:
                    row = monthly[(monthly['year'] == year) & (monthly['month'] == month)]
                    if len(row) > 0:
                        max_ret = row['max_return'].values[0]
                        min_ret = row['min_return'].values[0]
                        annotations[(year, month)] = f'{ret:.2f}\n↑{max_ret:.2f} ↓{min_ret:.2f}'
                    else:
                        annotations[(year, month)] = f'{ret:.2f}'
                else:
                    annotations[(year, month)] = f'{ret:.2f}'
        year_ret = yearly_value[yearly_value['year'] == year]['year_return']
        if len(year_ret) > 0 and math.isfinite(year_ret.values[0]):
            values_map[(year, annual_col)] = year_ret.values[0]
            annotations[(year, annual_col)] = f'{year_ret.values[0]:.2f}'

    v_limit = max(monthly['return'].abs().max(), 5)
    return _heatmap_figure(x_labels, years, values_map, annotations,
                           htr('{} Year-Month Return (%) Heatmap').format(tm.name), v_limit, axes)


def tm_year_profit(tm, start_date, end_date=None, axes=None, show_high_low=True):
    """Draw the annual return bar chart of the account

    :param tm: the trade manager (the account)
    :param start_date: the start date
    :param end_date: the end date, today by default
    :param axes: the specified Bokeh figure; None by default, which means a new figure is created
    :param show_high_low: whether to display the yearly highest and lowest returns
    :return: the current Bokeh layout
    """
    if end_date is None or end_date == Datetime():
        end_date = Datetime.today() + Days(1)

    dates = get_date_range(start_date, end_date)
    if len(dates) == 0:
        hku_error(htr("No data, please check the date range! start_date={}, end_date={}"), start_date, end_date)
        return None

    funds = tm.get_funds_curve(dates)
    if len(funds) == 0:
        hku_error(
            htr("Failed to get the tm return curve, please check the tm initial date!"
                " tm.init_datetime={} start_date={}, end_date={}"), tm.init_datetime, start_date, end_date)
        return None

    data = pd.DataFrame({'date': dates, 'value': funds})
    data = data[(data[['value']] != 0).all(axis=1)]
    data['year'] = data['date'].apply(lambda v: v.year)

    yearly = data.groupby('year').agg(
        last_value=('value', 'last'),
        max_value=('value', 'max'),
        min_value=('value', 'min')
    ).reset_index()
    yearly_first = data.groupby('year').first()['value'].reset_index()
    if len(yearly) < 1:
        hku_warn(htr("Insufficient yearly data!"))
        return None

    yearly['return'] = ((yearly['last_value'] - yearly['last_value'].shift(1)) /
                        yearly['last_value'].shift(1)) * 100.
    yearly.loc[0, 'return'] = ((yearly.loc[0, 'last_value'] - yearly_first.loc[0, 'value']) /
                               yearly_first.loc[0, 'value']) * 100.
    yearly['prev_last'] = yearly['last_value'].shift(1)
    yearly['max_return'] = ((yearly['max_value'] - yearly['prev_last']) / yearly['prev_last']) * 100.
    yearly['min_return'] = ((yearly['min_value'] - yearly['prev_last']) / yearly['prev_last']) * 100.
    yearly.loc[0, 'max_return'] = ((yearly.loc[0, 'max_value'] - yearly_first.loc[0, 'value']) /
                                   yearly_first.loc[0, 'value']) * 100.
    yearly.loc[0, 'min_return'] = ((yearly.loc[0, 'min_value'] - yearly_first.loc[0, 'value']) /
                                   yearly_first.loc[0, 'value']) * 100.

    years = yearly['year'].astype(str).tolist()
    xs = list(range(len(years)))
    rets, max_rets, min_rets, texts = [], [], [], []
    for ret, max_ret, min_ret in yearly[['return', 'max_return', 'min_return']].itertuples(index=False, name=None):
        rets.append(float(ret))
        max_rets.append(float(max_ret))
        min_rets.append(float(min_ret))
        label = f'{ret:.2f}%'
        if show_high_low:
            label += f'\n↑{max_ret:.2f} ↓{min_ret:.2f}'
        texts.append(label)

    if axes is None:
        axes = figure(
            width=800, height=450, x_range=FactorRange(*years),
            x_axis_label=htr('Year'), y_axis_label=htr('Return (%)'),
            title=htr('{} Annual Return (%) Bar Chart').format(tm.name),
        )
    source = ColumnDataSource(dict(
        x=xs, ret=rets, max_ret=max_rets, min_ret=min_rets, text=texts,
        color=['#ec0000' if r >= 0 else '#00da3c' for r in rets],
    ))
    axes.vbar(x='x', top='ret', bottom=0, width=0.7, fill_color='color', line_color='color', source=source)
    if show_high_low:
        axes.segment(x0='x', y0='min_ret', x1='x', y1='max_ret', line_color='#666', line_width=1.5, source=source)
    axes.add_layout(LabelSet(
        x='x', y='ret', text='text', source=source,
        text_align='center', text_baseline='bottom', y_offset=4, text_font_size='9px'
    ))
    return _set_current(axes)


def sys_heatmap(sys, axes=None):
    """Draw the year-month return heatmap of the system"""
    hku_check(sys.tm is not None, htr("The system has no trade manager initialized"))
    query = sys.query
    k = get_kdata('sh000001', query)
    return tm_heatmap(sys.tm, k[0].datetime, k[-1].datetime, axes)


# ============================================================================
# The TDX drawing functions
# ============================================================================
DRAWNULL = constant.null_price


def RGB(r: int, g: int, b: int):
    hku_check(0 <= r <= 255 and 0 <= g <= 255 and 0 <= b <= 255, "r,g,b must in [0,255]!")
    return f"#{r:02x}{g:02x}{b:02x}"


def _tdx_axes(cond, kdata, axes, new=False, *refs):
    """Return (axes, x_values, is_datetime) for a TDX drawing primitive."""
    dates = None
    for source in (kdata, cond) + refs:
        if source is not None and hasattr(source, 'get_datetime_list'):
            candidate = source.get_datetime_list()
            if candidate is not None and len(candidate) == len(cond):
                dates = candidate
                break
    if axes is None:
        axes = _ensure_axes(None, new, 'datetime' if dates is not None else None)
    if _is_datetime_axes(axes) and dates is not None:
        return axes, [d.datetime() for d in dates], True
    return axes, list(range(len(cond))), False


def _x_spacing(xs, is_datetime):
    """Return the average spacing between adjacent x positions (ms for datetime axes)."""
    if not is_datetime or len(xs) < 2:
        return 1.0
    return (xs[-1] - xs[0]).total_seconds() * 1000 / (len(xs) - 1)


def _x_at(xs, pos, spacing, is_datetime):
    """Map an index position (possibly fractional) to a coordinate of the active x axis."""
    if not xs or not is_datetime:
        return float(pos)
    n = len(xs)
    if n == 1:
        return xs[0]
    if pos <= 0:
        step = xs[1] - xs[0]
        return xs[0] + timedelta(milliseconds=step.total_seconds() * 1000 * pos)
    if pos >= n - 1:
        step = xs[-1] - xs[-2]
        return xs[-1] + timedelta(milliseconds=step.total_seconds() * 1000 * (pos - (n - 1)))
    lo = int(math.floor(pos))
    frac = pos - lo
    step = xs[lo + 1] - xs[lo]
    return xs[lo] + timedelta(milliseconds=step.total_seconds() * 1000 * frac)


def _tdx_line(axes, x_points, y_points, color, line_width=1.5, linestyle='-'):
    """Draw a polyline using the Bokeh line glyph."""
    dash = {'--': 'dashed', ':': 'dotted', '-.': 'dashdot'}.get(linestyle, 'solid')
    axes.line(x=x_points, y=y_points, line_color=_color(color), line_width=line_width, line_dash=dash)


def _add_text_labels(axes, x_points, y_points, texts, color, font_size='12px'):
    """Add a single LabelSet for many text annotations at data positions."""
    source = ColumnDataSource(dict(x=x_points, y=y_points, text=texts))
    axes.add_layout(LabelSet(
        x='x', y='y', text='text', source=source,
        text_color=_color(color), text_font_size=font_size,
    ))


def STICKLINE(cond: Indicator, price1: Indicator, price2: Indicator, width: float = 2.0,
              empty: bool = False, color='m', alpha=1.0, kdata=None, new=False, axes=None):
    """Draw a bar between price1 and price2 when cond is satisfied.

    Note: cond, price1 and price2 should contain data; otherwise, specify kdata as the context of
    the indicator calculation.

    :param cond (Indicator): the condition expression, used to determine whether to draw the bar
    :param price1 (Indicator): the first price
    :param price2 (Indicator): the second price
    :param width (float, optional): the width of the bar. Defaults to 2.0.
    :param empty (bool, optional): hollow. Defaults to False.
    :param color (str, optional): the color. Defaults to 'm'.
    :param alpha (float, optional): the transparency. Defaults to 1.0.
    :param kdata: the specified context K-line. Defaults to None.
    :param new (bool, optional): draw in a new window. Defaults to False.
    :param axes: the specified Bokeh figure. Defaults to None.
    :return: the current Bokeh layout
    """
    hku_check(cond is not None and price1 is not None and price2 is not None, "cond, price1, price2 cannot be None")
    cond, price1, price2 = _resolve(kdata, cond, price1, price2)
    hku_check(len(cond) == len(price1) == len(price2), "cond, price1, price2 length not match")
    hku_warn_if(len(cond) <= 0, "cond, price1, price2 length <=0")

    axes, xs, is_datetime = _tdx_axes(cond, kdata, axes, new, price1, price2)
    spacing = _x_spacing(xs, is_datetime)
    centers, bottoms, tops = [], [], []
    for i in range(getattr(cond, 'discard', 0), len(cond)):
        if _cond_true(cond[i]) and math.isfinite(price1[i]) and math.isfinite(price2[i]):
            centers.append(_x_at(xs, i, spacing, is_datetime))
            bottoms.append(min(price1[i], price2[i]))
            tops.append(max(price1[i], price2[i]))
    if centers:
        axes.vbar(
            x=centers, bottom=bottoms, top=tops, width=0.3 * width * spacing,
            fill_color=None if empty else _color(color), fill_alpha=alpha,
            line_color=_color(color) if empty else None, line_alpha=alpha,
        )
    return _set_current(axes)


def DRAWBAND(val1: Indicator, color1='m', val2: Indicator = None, color2='b',
             kdata=None, alpha=0.2, new=False, axes=None, linestyle='-'):
    """Draw the band between val1 and val2: color1 when val1 <= val2, color2 otherwise.

    :param val1 (Indicator): the indicator 1
    :param color1 (str, optional): the color 1. Defaults to 'm'.
    :param val2 (Indicator, optional): the indicator 2. Defaults to None.
    :param color2 (str, optional): the color 2. Defaults to 'b'.
    :param kdata: the indicator context. Defaults to None.
    :param alpha (float, optional): the transparency. Defaults to 0.2.
    :param new (bool, optional): draw in a new window. Defaults to False.
    :param axes: the specified Bokeh figure. Defaults to None.
    :param linestyle (str, optional): kept for signature compatibility. Defaults to '-'.
    :return: the current Bokeh layout
    """
    hku_check(val1 is not None, "val1 cannot be None")
    val1, val2 = _resolve(kdata, val1, val2)
    if val2 is None:
        val2 = CVAL(val1, 0.)
    hku_check(len(val1) == len(val2), "val1, val2 length not match")
    hku_warn_if(len(val1) <= 0, "val1, val2 length <=0")

    axes, xs, _ = _tdx_axes(val1, kdata, axes, new, val2)
    start = getattr(val1, 'discard', 0)
    y1, base1, base2 = [], [], []
    for v1, v2 in zip(val1[start:], val2[start:]):
        f1 = float(v1) if math.isfinite(v1) else float('nan')
        f2 = float(v2) if math.isfinite(v2) else float('nan')
        y1.append(f1)
        base1.append(min(f1, f2) if f1 <= f2 else float('nan'))
        base2.append(min(f1, f2) if f1 > f2 else float('nan'))
    x_plot = xs[start:]
    axes.varea(x=x_plot, y1=y1, y2=base1, fill_color=_color(color1), fill_alpha=alpha)
    axes.varea(x=x_plot, y1=y1, y2=base2, fill_color=_color(color2), fill_alpha=alpha)
    return _set_current(axes)


def PLOYLINE(cond: Indicator, price: Indicator, kdata: KData = None, color: str = 'm',
             linewidth=1.0, new=False, axes=None, *args, **kwargs):
    """Draw a polyline through the price positions where cond is satisfied.

    :param cond (Indicator): the specified condition
    :param price (Indicator): the position
    :param kdata (KData, optional): the specified context. Defaults to None.
    :param color (str, optional): the color. Defaults to 'm'.
    :param linewidth (float, optional): the width. Defaults to 1.0.
    :param new (bool, optional): draw in a new window. Defaults to False.
    :param axes: the specified Bokeh figure. Defaults to None.
    :return: the current Bokeh layout
    """
    hku_check(cond is not None and price is not None, "cond, price cannot be None")
    ind = IF(cond, price, constant.null_price)
    ind, price = _resolve(kdata, ind, price)
    hku_check(len(ind) == len(price), "cond, price length not match!")
    hku_warn_if(len(ind) <= 0, "cond length <=0")

    axes, xs, is_datetime = _tdx_axes(ind, kdata, axes, new, price)
    spacing = _x_spacing(xs, is_datetime)
    x_points, y_points = [], []
    for i in range(getattr(ind, 'discard', 0), len(ind)):
        val = ind[i]
        if math.isfinite(val):
            x_points.append(_x_at(xs, i, spacing, is_datetime))
            y_points.append(float(val))
    if x_points:
        _tdx_line(axes, x_points, y_points, color, kwargs.get('linewidth', linewidth),
                  kwargs.get('linestyle', '-'))
    return _set_current(axes)


def DRAWLINE(cond1: Indicator, price1: Indicator, cond2: Indicator, price2: Indicator,
             expand: int = 0, kdata: KData = None, color: str = 'm', new=False, axes=None, *args, **kwargs):
    """Draw straight lines between the points where cond1 and cond2 are satisfied.

    :param expand (int, optional): 0 no extension | 1 right | 10 left | 11 both. Defaults to 0.
    :param kdata (KData, optional): the specified context. Defaults to None.
    :param color (str, optional): the color. Defaults to 'm'.
    :param new (bool, optional): draw in a new window. Defaults to False.
    :param axes: the specified Bokeh figure. Defaults to None.
    :return: the current Bokeh layout
    """
    hku_check(cond1 is not None and cond2 is not None and price1 is not None and price2 is not None,
              "cond1, cond2, price1, price2 cannot be None")
    hku_check(expand in (0, 1, 10, 11), "expand must be 0, 1, 10 or 11")
    cond1, price1, cond2, price2 = _resolve(kdata, cond1, price1, cond2, price2)
    length = len(cond1)
    hku_check(length == len(cond2) == len(price1) == len(price2),
              "cond1, cond2, price1, price2 length not match")
    hku_warn_if(length <= 0, "cond1, cond2, price1, price2 length <=0")

    axes, xs, is_datetime = _tdx_axes(cond1, kdata, axes, new, price1, cond2, price2)
    spacing = _x_spacing(xs, is_datetime)
    start = getattr(cond1, 'discard', 0)
    x1, y1 = None, None
    for i in range(start, length):
        if _cond_true(cond1[i]):
            x1, y1 = (i, price1[i]) if x1 is None else (None, None)
        if _cond_true(cond2[i]) and x1 is not None:
            val = price2[i]
            if expand == 0:
                indices = [x1, i]
                values = [y1, val]
            elif expand == 1:
                indices = [x1] + list(range(i, length))
                values = [y1] + [val] * (length - i)
            elif expand == 10:
                indices = list(range(0, i + 1))
                values = [val] * (i + 1)
            else:
                indices = list(range(0, length))
                values = [val] * length
            _tdx_line(axes, [_x_at(xs, p, spacing, is_datetime) for p in indices],
                      [float(v) for v in values], color,
                      kwargs.get('linewidth', 1.5), kwargs.get('linestyle', '-'))
            x1, y1 = None, None
    return _set_current(axes)


def DRAWTEXT(cond: Indicator, price: Indicator, text: str, kdata: KData = None,
             color: str = 'm', new=False, axes=None, *args, **kwargs):
    """Display text at the price position when cond is satisfied.

    :param cond (Indicator): the condition
    :param price (Indicator): the display position
    :param text (str): the text to display
    :param kdata (KData, optional): the specified context. Defaults to None.
    :param color (str, optional): the color. Defaults to 'm'.
    :param new (bool, optional): draw in a new window. Defaults to False.
    :param axes: the specified Bokeh figure. Defaults to None.
    :return: the current Bokeh layout
    """
    hku_check(cond is not None and price is not None, "cond, price cannot be None")
    cond, price = _resolve(kdata, cond, price)
    hku_check(len(cond) == len(price), "cond, price length not match")
    hku_warn_if(len(cond) <= 0, "cond length <=0")

    axes, xs, is_datetime = _tdx_axes(cond, kdata, axes, new, price)
    spacing = _x_spacing(xs, is_datetime)
    x_points, y_points, texts = [], [], []
    for i in range(getattr(cond, 'discard', 0), len(cond)):
        if _cond_true(cond[i]) and math.isfinite(price[i]):
            x_points.append(_x_at(xs, i, spacing, is_datetime))
            y_points.append(float(price[i]))
            texts.append(text)
    if x_points:
        _add_text_labels(axes, x_points, y_points, texts, color, kwargs.get('text_font_size', '12px'))
    return _set_current(axes)


def DRAWTEXT_FIX(cond: Indicator, x: float, y: float, type: int, text: str,
                 kdata: KData = None, color: str = 'm', new=False, axes=None, *args, **kwargs):
    """Display text at a fixed position relative to the upper left corner of the chart.

    :param x (float): the x coordinate as a fraction of the chart width
    :param y (float): the y coordinate as a fraction of the chart height, from the top
    :param type (int): 0 left aligned | 1 right aligned
    :param text (str): the text to display
    :param kdata (KData, optional): the specified context. Defaults to None.
    :param color (str, optional): the color. Defaults to 'm'.
    :param new (bool, optional): draw in a new window. Defaults to False.
    :param axes: the specified Bokeh figure. Defaults to None.
    :return: the current Bokeh layout
    """
    hku_check(cond is not None, "cond cannot be None")
    cond, = _resolve(kdata, cond)
    hku_warn_if(len(cond) <= 0, "cond length <=0")

    axes = _ensure_axes(axes, new)
    for i in range(getattr(cond, 'discard', 0), len(cond)):
        if _cond_true(cond[i]):
            axes.add_layout(Label(
                x=axes.width * x, y=axes.height * (1 - y),
                x_units='canvas', y_units='canvas', text=text,
                text_align='left' if type == 0 else 'right', text_baseline='top',
                text_color=_color(color), text_font_size=kwargs.get('text_font_size', '12px'),
            ))
    return _set_current(axes)


def DRAWNUMBER(cond: Indicator, price: Indicator, number: Indicator, kdata: KData = None,
               color: str = 'm', new=False, axes=None, *args, **kwargs):
    """Display the value of number at the price position when cond is satisfied.

    :param cond (Indicator): the condition
    :param price (Indicator): the drawing position
    :param number (Indicator): the number to draw
    :param kdata (KData, optional): the specified context. Defaults to None.
    :param color (str, optional): the color. Defaults to 'm'.
    :param new (bool, optional): draw in a new window. Defaults to False.
    :param axes: the specified Bokeh figure. Defaults to None.
    :return: the current Bokeh layout
    """
    hku_check(cond is not None and price is not None, "cond, price cannot be None")
    cond, price, number = _resolve(kdata, cond, price, number)
    hku_check(len(cond) == len(price), "cond, price, number length not match")
    hku_warn_if(len(cond) <= 0, "cond length <=0")
    numbers = _tdx_series(number, len(cond))

    axes, xs, is_datetime = _tdx_axes(cond, kdata, axes, new, price, number)
    spacing = _x_spacing(xs, is_datetime)
    x_points, y_points, texts = [], [], []
    for i in range(getattr(cond, 'discard', 0), len(cond)):
        if _cond_true(cond[i]) and math.isfinite(price[i]):
            x_points.append(_x_at(xs, i, spacing, is_datetime))
            y_points.append(float(price[i]))
            texts.append(str(numbers[i]))
    if x_points:
        _add_text_labels(axes, x_points, y_points, texts, color, kwargs.get('text_font_size', '12px'))
    return _set_current(axes)


def DRAWNUMBER_FIX(cond: Indicator, x: float, y: float, type: int, number,
                   kdata: KData = None, color: str = 'm', new=False, axes=None, *args, **kwargs):
    """Display the number at a fixed position relative to the upper left corner of the chart."""
    return DRAWTEXT_FIX(cond, x, y, type, str(number), kdata, color, new, axes, *args, **kwargs)


def _tdx_series(value, length):
    """Normalize a scalar, Indicator or sequence into a sequence of the specified length."""
    if isinstance(value, Indicator) or hasattr(value, '__getitem__'):
        return value
    return [value] * length


def DRAWSL(cond: Indicator, price: Indicator, slope: Union[Indicator, float, int],
           length: Union[Indicator, float, int], direct: int, kdata: KData = None,
           color: str = 'm', new=False, axes=None, *args, **kwargs):
    """Draw slanted lines at the price position when cond is satisfied.

    :param slope (int|float|Indicator): the slope, 10000 for a vertical line
    :param length (int|float|Indicator): the line length
    :param direct (int): 0 right | 1 left | 2 both directions
    :param kdata (KData, optional): the specified context. Defaults to None.
    :param color (str, optional): the color. Defaults to 'm'.
    :param new (bool, optional): draw in a new window. Defaults to False.
    :param axes: the specified Bokeh figure. Defaults to None.
    :return: the current Bokeh layout
    """
    hku_check(cond is not None and price is not None, "cond, price cannot be None")
    hku_check(direct in (0, 1, 2), "direct must be 0,1,2")
    cond, price, slope, length = _resolve(kdata, cond, price, slope, length)
    hku_check(len(cond) == len(price), "cond, price length not match")
    hku_warn_if(len(cond) <= 0, "cond length <=0")

    n = len(cond)
    slopes = _tdx_series(slope, n)
    lengths = _tdx_series(length, n)
    axes, xs, is_datetime = _tdx_axes(cond, kdata, axes, new, price)
    spacing = _x_spacing(xs, is_datetime)
    line_width = kwargs.get('linewidth', 1.5)
    linestyle = kwargs.get('linestyle', '-')
    for i in range(getattr(cond, 'discard', 0), n):
        val = price[i]
        if not _cond_true(cond[i]) or not math.isfinite(val):
            continue
        s, ln = slopes[i], lengths[i]
        if not (math.isfinite(s) and math.isfinite(ln)):
            continue
        if s < 10000:
            dx = ln / math.sqrt(1 + s * s)
            dy = dx * s
            if direct == 0:
                segments = [(i, val, i + dx, val + dy)]
            elif direct == 1:
                segments = [(i - dx, val - dy, i, val)]
            else:
                segments = [(i - dx * 0.5, val - dy * 0.5, i, val),
                            (i, val, i + dx * 0.5, val + dy * 0.5)]
        else:
            if direct == 0:
                segments = [(i, val, i, val + ln)]
            elif direct == 1:
                segments = [(i, val - ln, i, val)]
            else:
                segments = [(i, val - ln * 0.5, i, val + ln * 0.5)]
        for x0, y0, x1, y1 in segments:
            _tdx_line(axes, [_x_at(xs, x0, spacing, is_datetime), _x_at(xs, x1, spacing, is_datetime)],
                      [float(y0), float(y1)], color, line_width, linestyle)
    return _set_current(axes)


def DRAWIMG(cond: Indicator, price: Indicator, img: str, kdata: KData = None,
            new=False, axes=None, *args, **kwargs):
    """Draw the image at the price position when cond is satisfied.

    :param cond (Indicator): the specified condition
    :param price (Indicator): the specified price
    :param img (str): the image file name or URL
    :param kdata (KData, optional): the context. Defaults to None.
    :param new (bool, optional): draw in a new window. Defaults to False.
    :param axes: the specified Bokeh figure. Defaults to None.
    :return: the current Bokeh layout
    """
    hku_check(cond is not None and price is not None, "cond, price cannot be None")
    cond, price = _resolve(kdata, cond, price)
    hku_check(len(cond) == len(price), "cond, price length not match")
    hku_warn_if(len(cond) <= 0, "cond length <=0")

    axes, xs, is_datetime = _tdx_axes(cond, kdata, axes, new, price)
    spacing = _x_spacing(xs, is_datetime)
    x_points, y_points = [], []
    for i in range(getattr(cond, 'discard', 0), len(cond)):
        if _cond_true(cond[i]) and math.isfinite(price[i]):
            x_points.append(_x_at(xs, i, spacing, is_datetime))
            y_points.append(float(price[i]))
    if x_points:
        uri = _image_data_uri(img)
        source = ColumnDataSource(dict(x=x_points, y=y_points, url=[uri] * len(x_points)))
        axes.add_glyph(source, ImageURL(x='x', y='y', url='url', w=20, h=20, anchor='center'))
    return _set_current(axes)


DRAWBMP = DRAWIMG


def DRAWICON(cond: Indicator, price: Indicator, type: int, kdata: KData = None,
             new=False, axes=None, *args, **kwargs):
    """Draw the built-in icon at the price position when cond is satisfied.

    SHOWICONS() can be used to display all the built-in icons.
    """
    return DRAWIMG(cond, price, f'{ICON_PATH}/icon/{type}.png', kdata, new, axes, *args, **kwargs)


def SHOWICONS():
    """Display all the built-in icons"""
    axes = figure(width=1000, height=600, x_range=(-50, 1050), y_range=(-50, 650),
                  title=htr('Built-in Icons'))
    xs, ys, urls = [], [], []
    row, col, pixel = 5, 10, 100
    for i in range(row):
        for j in range(col):
            n = i * col + j + 1
            name = f'{ICON_PATH}/icon/{n}.png'
            if os.path.exists(name):
                xs.append(j * pixel)
                ys.append((row - 1 - i) * pixel)
                urls.append(_image_data_uri(name))
    if xs:
        source = ColumnDataSource(dict(x=xs, y=ys, url=urls))
        axes.add_glyph(source, ImageURL(x='x', y='y', url='url', w=pixel, h=pixel, anchor='bottom_left'))
    return _set_current(axes)


def DRAWRECTREL(left: int, top: int, right: int, bottom: int, color='m',
                frame=True, fill=True, alpha=0.1, new=False, axes=None, *args, **kwargs):
    """Draw a rectangle at a relative position, with origin (0, 0) at the upper left corner
    of the chart window and coordinates in 1/1000 of the window size.

    :param left (int): the x of the upper left corner
    :param top (int): the y of the upper left corner
    :param right (int): the x of the lower right corner
    :param bottom (int): the y of the lower right corner
    :param color (str, optional): the specified color. Defaults to 'm'.
    :param frame (bool, optional): add the border. Defaults to True.
    :param fill (bool, optional): fill the color. Defaults to True.
    :param alpha (float, optional): the transparency. Defaults to 0.1.
    :param new (bool, optional): draw in a new window. Defaults to False.
    :param axes: the specified Bokeh figure. Defaults to None.
    :return: the current Bokeh layout
    """
    axes = _ensure_axes(axes, new)
    limit = 1000
    box = BoxAnnotation(
        left=axes.width * left / limit, right=axes.width * right / limit,
        bottom=axes.height * (limit - bottom) / limit, top=axes.height * (limit - top) / limit,
        left_units='canvas', right_units='canvas', bottom_units='canvas', top_units='canvas',
        fill_color=_color(color) if fill else None, fill_alpha=alpha if fill else 0,
        line_color=_color(color) if frame else None, line_alpha=alpha if frame else 0,
        line_width=1 if frame else 0,
    )
    axes.add_layout(box)
    return _set_current(axes)
