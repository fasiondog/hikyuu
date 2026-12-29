import base64
from functools import wraps
import json
import math
import mimetypes
import os
from typing import Union

import pandas as pd
from pyecharts import options as opts
from pyecharts.charts import Kline, Scatter, Line, Bar, Grid, Page, HeatMap, Custom
from pyecharts.charts.base import Base as ChartBase
from pyecharts.commons.utils import JsCode

from hikyuu.core import KData
from .common import get_draw_title, format_metric
from hikyuu import *
from hikyuu import htr

ICON_PATH = os.path.dirname(os.path.abspath(__file__))


class MultiLineTextChart(ChartBase):
    def __init__(self, init_opts: opts.InitOpts = opts.InitOpts()):
        super().__init__(init_opts=init_opts)
        self._last_x = 50  # the default start x coordinate
        self._last_y = 5  # the default start y coordinate
        self._line_height = 20  # the default line height

    def reset_position(self, x=None, y=None):
        if x is not None:
            self._last_x = x
        if y is not None:
            self._last_y = y

    def add(self, text: str, x=None, y=None, text_style=None):
        """
        Add multi-line text

        :param text: the text content to display
        :param x: the x coordinate of the upper left corner of the text area
        :param y: the y coordinate of the upper left corner of the text area
        :param text_style: the text style, such as the font size and the color
        """
        if text_style is None:
            text_style = {"fontSize": 14, "color": "#333", "fontFamily": "Arial"}

        graphic_elements = self.options.get('graphic', [])

        if x is None:
            x = self._last_x
        if y is None:
            y = self._last_y + self._line_height

        # the default left and right margins are 50 respectively
        width = int(self.width.strip('px')) - 100
        if x is not None:
            width -= x
        lines = self._split_text(text, width, text_style.get("font_size", 14))

        for i, line in enumerate(lines):
            graphic_elements.append(
                opts.GraphicText(
                    graphic_item=opts.GraphicItem(
                        position=[x, y + i * (text_style.get("font_size", 14) + 5)],
                        z=100,
                    ),
                    graphic_textstyle_opts=opts.GraphicTextStyleOpts(
                        text=line,
                        font=text_style.get("fontFamily", "sans-serif"),
                        font_size=text_style.get("font_size", 14),
                        graphic_basicstyle_opts=opts.GraphicBasicStyleOpts(
                            fill=text_style.get("color", "#000"))
                    )
                )
            )
            self._last_x = x
            self._last_y = y + i * (text_style.get("font_size", 14) + 5)

        self.options.update(graphic=graphic_elements)

    def _split_text(self, text: str, width: int, font_size: int):
        """
        Split the text into several lines according to the width and the font size

        :param text: the text to split
        :param width: the width of the text area
        :param font_size: the font size
        :return: the list of the split text lines
        """
        # Assume the width of each character is about half of the font size
        max_chars_per_line = int(width / (font_size / 2))
        lines = []
        current_line = ""
        for word in text.split():
            if len(current_line) + len(word) + 1 <= max_chars_per_line:
                current_line += " " + word if current_line else word
            else:
                if current_line:
                    lines.append(current_line)
                current_line = word
        if current_line:
            lines.append(current_line)
        return lines


# Control the position of the K-line chart and the volume chart
grid_pos = [
    opts.GridOpts(pos_left="5%", pos_right="1%", height="57%"),
    opts.GridOpts(pos_left="5%", pos_right="1%", pos_top="73%", height="10%")
]


def _get_js_data_var(kdata):
    datas = [[round(r.open, 2), round(r.close, 2), round(r.low, 2), round(r.high, 2), round(r.volume, 2)]
             for r in kdata]
    return datas


def _brush_chart(kdata, chart):
    datetimes_str = simple_datetime_list(kdata.get_datetime_list(), kdata.get_query().ktype)
    brush_range = (datetimes_str[len(datetimes_str) // 2], datetimes_str[len(datetimes_str) * 3 // 4])
    if hasattr(chart, 'add_dispatch_actions'):  # PR https://github.com/pyecharts/pyecharts/pull/2244 not yet merged
        chart.add_dispatch_actions(
            """{
        type: 'brush',
        areas: [
        {
            brushType: 'lineX',
            coordRange: ['%s', '%s'],
            xAxisIndex: 0
        }
        ]
    }""" % (brush_range)  # use Python 2 string formating to avoid double curly braces
        )


def _chart_html_wrap(func):
    @wraps(func)
    def _func(*args, **kwargs):
        chart: ChartBase = func(*args, **kwargs)
        if chart is None or hasattr(chart, '__html__'):
            return chart

        def _repr_html():
            return chart.render_notebook().__html__()

        def _html():
            return _repr_html()
        chart.__html__ = _html
        chart._repr_html_ = _repr_html
        return chart
    return _func


def get_series_name(kdata):
    stock = kdata.get_stock()
    if stock.is_null():
        return ""
    if stock.code == "":
        stitle = "Block(%s)" % (stock.id)
    else:
        stitle = stock.market + "/" + stock.code
    return stitle


def simple_datetime_list(datetimes: list, ktype: str = None):
    if ktype is None:
        return [
            sd.split(' ')[0] if sd.endswith('00:00:00') else
            sd.rsplit(':', 1)[0] if sd.endswith(':00') else
            sd
            for sd in (str(dt) for dt in datetimes)
        ]
    if ktype.startswith('MIN') or ktype.startswith('HOUR'):
        datetimes = [str(dt).rsplit(':', 1)[0] for dt in datetimes]
    else:
        datetimes = [str(dt).split(' ')[0] for dt in datetimes]
    return datetimes


_MPL_COLORS = {
    'r': '#ec0000', 'g': '#00da3c', 'b': '#3333ff', 'm': '#ff00ff',
    'c': '#00ffff', 'y': '#ffff00', 'k': '#000000', 'w': '#ffffff',
}


def _color(color):
    """Convert matplotlib short color codes to CSS colors."""
    return _MPL_COLORS.get(color, color) if isinstance(color, str) else color


def _rgba(color, alpha):
    """Return an rgba() string for the given CSS/matplotlib color and alpha."""
    color = _color(color) or '#000000'
    if color.startswith('#'):
        value = color.lstrip('#')
        if len(value) == 3:
            value = ''.join(c * 2 for c in value)
        if len(value) == 6:
            r, g, b = (int(value[i:i + 2], 16) for i in (0, 2, 4))
            return f'rgba({r},{g},{b},{alpha})'
    if color.startswith('rgb('):
        return color.replace('rgb(', 'rgba(').replace(')', f',{alpha})')
    return color


def _clean_values(values, precision=None):
    """Convert an indicator or sequence to ECharts values, mapping null/NaN/Inf to None."""
    result = []
    for x in values:
        value = float(x) if isinstance(x, (int, float)) else x
        if value is None or not math.isfinite(value) or value == constant.null_price:
            result.append(None)
        else:
            result.append(float(round(value, precision)) if precision is not None else float(value))
    return result


def _indicator_xaxis(ind, kref=None):
    """Return the x-axis categories for an indicator, using kref dates when available."""
    if kref is not None:
        return simple_datetime_list(kref.get_datetime_list(), kref.get_query().ktype)
    dates = ind.get_datetime_list()
    if dates:
        return simple_datetime_list(dates)
    return list(range(len(ind)))


def _indicator_xy(indicator, kref=None):
    """Return (x_axis, values) for an indicator, aligned to kref when given."""
    if kref is not None:
        values = ALIGN(indicator, kref)
        xaxis = simple_datetime_list(kref.get_datetime_list(), kref.get_query().ktype)
    else:
        values = indicator
        xaxis = simple_datetime_list(indicator.get_datetime_list())
        if not xaxis:
            context = indicator.get_context()
            if context is not None and len(context) > 0:
                xaxis = simple_datetime_list(context.get_datetime_list(), context.get_query().ktype)
    cleaned = _clean_values(values, 2)
    if len(xaxis) != len(cleaned):
        xaxis = list(range(len(cleaned)))
    return xaxis, cleaned


def _resolve_indicators(kdata, *inds):
    """Bind unevaluated indicators to kdata when a context is supplied."""
    if kdata is None:
        return inds
    return tuple(ind(kdata) if isinstance(ind, Indicator) else ind for ind in inds)


def _ensure_chart(axes, new, xaxis=None):
    """Return an existing chart or create a new Line chart with the given x-axis."""
    if axes is not None:
        if isinstance(axes, Grid) and not _grid_has_charts(axes):
            base = Line()
            if xaxis is not None:
                base.add_xaxis(xaxis_data=list(xaxis))
            _grid_add(axes, base)
        return axes, False
    chart = Line()
    if xaxis is not None:
        chart.add_xaxis(xaxis_data=list(xaxis))
    return chart, True


def _grid_has_charts(axes):
    """Return True when a Grid container already holds at least one chart."""
    return axes.options is not None and bool(axes.options.get('grid'))


def _grid_capacity(axes):
    """Return the configured number of chart areas of a Grid container."""
    return len(getattr(axes, '_grid_opts_list', []))


def _grid_has_room(axes):
    """Return True when a Grid container still has an unused chart area."""
    if not isinstance(axes, Grid):
        return False
    count = len(axes.options.get('grid', [])) if axes.options else 0
    return count < _grid_capacity(axes)


def _merge_chart_options(target, source, axis_index=0):
    """Merge the series of source into target options for the specified grid area."""
    source_opts = source.options if hasattr(source, 'options') else source
    if not source_opts:
        return
    series = source_opts.get('series') or []
    for s in series:
        s['xAxisIndex'] = axis_index
        s['yAxisIndex'] = axis_index
    if target.get('series') is None:
        target['series'] = []
    target['series'].extend(series)

    src_legend = source_opts.get('legend')
    if src_legend:
        tgt_legend = target.get('legend')
        if not tgt_legend:
            target['legend'] = src_legend
        else:
            data = tgt_legend[0].setdefault('data', [])
            for name in src_legend[0].get('data', []):
                if name not in data:
                    data.append(name)

    src_color = source_opts.get('color')
    if src_color:
        if target.get('color') is None:
            target['color'] = list(src_color)
        else:
            target['color'].extend(src_color)


def _grid_add(axes, chart):
    """Add a chart to a Grid container, registering it as the root chart when empty."""
    has_root = getattr(axes, 'g1rootchart', None) is not None
    count = len(axes.options.get('grid', [])) if axes.options else 0
    if isinstance(axes, MultiAxesGrid):
        axes.add(chart)
    else:
        axes.add(chart, grid_opts=grid_pos[min(count, len(grid_pos) - 1)])
    if not has_root and count == 0:
        axes.g1rootchart = chart
    return axes


def _attach_new_chart(axes, chart):
    """Attach a newly built chart to axes, adding it as a new panel for a Grid."""
    if axes is None:
        return chart
    if isinstance(axes, Grid):
        if _grid_has_room(axes):
            return _grid_add(axes, chart)
        return _overlap_chart(axes, chart)
    _overlap_chart(axes, chart)
    return axes


def _overlap_chart(axes, overlay):
    """Overlap an overlay chart onto axes (or onto the main chart of a Grid)."""
    if isinstance(axes, Grid):
        if not _grid_has_charts(axes):
            return _grid_add(axes, overlay)
        _merge_chart_options(axes.options, overlay, 0)
        return axes
    if hasattr(axes, 'overlap'):
        axes.overlap(overlay)
    else:
        _merge_chart_options(axes.options, overlay, 0)
    return axes


def _append_graphic(chart, item):
    """Append a graphic element, normalizing pyecharts' single-object graphic option to a list."""
    if getattr(chart, 'options', None) is None:
        chart.options = {}
    graphics = chart.options.get('graphic')
    if graphics is None:
        chart.options['graphic'] = [item]
    elif isinstance(graphics, list):
        graphics.append(item)
    else:
        chart.options['graphic'] = [graphics, item]
    return chart


def _add_graphic_text(chart, text, left='2%', top='2%', color='#333', font_size=14, z=100):
    """Attach a text graphic to the chart."""
    return _append_graphic(
        chart,
        opts.GraphicText(
            graphic_item=opts.GraphicItem(left=left, top=top, z=z),
            graphic_textstyle_opts=opts.GraphicTextStyleOpts(
                text=text,
                font_size=font_size,
                graphic_basicstyle_opts=opts.GraphicBasicStyleOpts(fill=_color(color)),
            )
        ),
    )


def _standalone_opts(chart, title=None, n=0, zoom_threshold=200):
    """Apply common ECharts options for a standalone chart."""
    chart.set_global_opts(
        title_opts=opts.TitleOpts(title=title or ''),
        yaxis_opts=opts.AxisOpts(
            is_scale=True,
            splitarea_opts=opts.SplitAreaOpts(is_show=True, areastyle_opts=opts.AreaStyleOpts(opacity=1))
        ),
        tooltip_opts=opts.TooltipOpts(
            trigger='axis',
            axis_pointer_type='cross',
            background_color='rgba(245, 245, 245, 0.8)',
            border_width=1,
            border_color='#ccc',
            textstyle_opts=opts.TextStyleOpts(color='#000'),
        ),
        datazoom_opts=[
            opts.DataZoomOpts(
                is_show=n > zoom_threshold,
                xaxis_index=0,
                type_='slider',
                pos_top='92%',
                range_start=(100 - zoom_threshold * 100 / n) if n > zoom_threshold else 0,
                range_end=100,
            )
        ],
    )
    return chart


def _markline_from_segments(segments, color='m', width=1, line_type='solid'):
    """Return MarkLineOpts built from (x1, y1, x2, y2) or ((x1, y1), (x2, y2)) segments."""
    data = []
    for seg in segments:
        if len(seg) == 4:
            x1, y1, x2, y2 = seg
        else:
            (x1, y1), (x2, y2) = seg
        data.append([{'xAxis': x1, 'yAxis': y1}, {'xAxis': x2, 'yAxis': y2}])
    return opts.MarkLineOpts(
        symbol=['none', 'none'],
        label_opts=opts.LabelOpts(is_show=False),
        linestyle_opts=opts.LineStyleOpts(color=_color(color), width=width, type_=line_type),
        data=data,
    )


def _attach_markline(chart, markline_opts):
    """Attach markLine options to the target series of a chart or Grid."""
    if isinstance(chart, Grid):
        series = chart.options.get('series', []) if chart.options else []
        series = series[-1:] if series else []
    else:
        series = chart.options.get('series', [])
    if not series:
        return chart
    series[0]['markLine'] = markline_opts
    return chart


def _markpoints_from_labels(items):
    """Return MarkPointOpts for (x, y, text, color) label items."""
    return opts.MarkPointOpts(
        symbol='circle',
        label_opts=opts.LabelOpts(is_show=True),
        data=[
            opts.MarkPointItem(
                coord=[x, y],
                symbol_size=0,
                label_opts=opts.LabelOpts(is_show=True, formatter=text, color=_color(color), position='bottom'),
            )
            for x, y, text, color in items
        ],
    )


def _attach_markpoint(chart, markpoint_opts):
    """Attach markPoint options to the target series of a chart or Grid."""
    if isinstance(chart, Grid):
        series = chart.options.get('series', []) if chart.options else []
        series = series[-1:] if series else []
    else:
        series = chart.options.get('series', [])
    if not series:
        return chart
    series[0]['markPoint'] = markpoint_opts
    return chart


def _image_data_uri(path):
    """Read an image file and return a base64 data URI for self-contained HTML."""
    if path.startswith(('http://', 'https://', 'data:')):
        return path
    mime, _ = mimetypes.guess_type(path)
    with open(path, 'rb') as f:
        encoded = base64.b64encode(f.read()).decode('ascii')
    return f'data:{mime or "image/png"};base64,{encoded}'


def _custom_chart(xaxis_data=None):
    """Create a Custom chart with initialized category/value axes (missing in pyecharts 2.x)."""
    chart = Custom()
    chart.options['xAxis'] = [{'type': 'category', 'data': list(xaxis_data or [])}]
    chart.options['yAxis'] = [{'type': 'value'}]
    return chart


class MultiAxesGrid(Grid):
    """A Grid preconfigured with one layout slot per chart area."""

    def __init__(self, grid_opts_list):
        super().__init__()
        self._grid_opts_list = list(grid_opts_list)

    def add(self, chart, grid_opts=None, *, grid_index=None, is_control_axis_index=False):
        if grid_opts is None:
            index = len(self.options.get('grid', [])) if self.options else 0
            grid_opts = self._grid_opts_list[min(index, len(self._grid_opts_list) - 1)]
        return super().add(chart, grid_opts=grid_opts, grid_index=grid_index,
                           is_control_axis_index=is_control_axis_index)


def create_one_axes_figure(figsize=(10, 6)):
    """Create an ECharts Grid container for a single chart area."""
    return MultiAxesGrid([opts.GridOpts(pos_left='5%', pos_right='5%', pos_top='10%', pos_bottom='10%')])


def create_two_axes_figure(figsize=(10, 8)):
    """Create an ECharts Grid container for two stacked chart areas."""
    return MultiAxesGrid([
        opts.GridOpts(pos_left='5%', pos_right='1%', pos_top='8%', height='52%'),
        opts.GridOpts(pos_left='5%', pos_right='1%', pos_top='66%', height='22%'),
    ])


def create_three_axes_figure(figsize=(10, 8)):
    """Create an ECharts Grid container for three stacked chart areas."""
    return MultiAxesGrid([
        opts.GridOpts(pos_left='5%', pos_right='1%', height='45%'),
        opts.GridOpts(pos_left='5%', pos_right='1%', pos_top='55%', height='18%'),
        opts.GridOpts(pos_left='5%', pos_right='1%', pos_top='78%', height='18%'),
    ])


def create_four_axes_figure(figsize=(10, 8)):
    """Create an ECharts Grid container for four stacked chart areas."""
    return MultiAxesGrid([
        opts.GridOpts(pos_left='5%', pos_right='1%', height='40%'),
        opts.GridOpts(pos_left='5%', pos_right='1%', pos_top='47%', height='14%'),
        opts.GridOpts(pos_left='5%', pos_right='1%', pos_top='66%', height='14%'),
        opts.GridOpts(pos_left='5%', pos_right='1%', pos_top='85%', height='12%'),
    ])


@_chart_html_wrap
def create_figure(n=1, figsize=(10, 8)):
    """Create an ECharts Grid container with the specified number of chart areas (1 to 4)."""
    if n == 1:
        return create_one_axes_figure(figsize)
    if n == 2:
        return create_two_axes_figure(figsize)
    if n == 3:
        return create_three_axes_figure(figsize)
    if n == 4:
        return create_four_axes_figure(figsize)
    print(htr("Max support axes number is 4!"))
    return None


def kplot_line(kdata: KData, colorup='r', colordown='g'):
    datetimes = simple_datetime_list(kdata.get_datetime_list(), kdata.get_query().ktype)
    # order in OCLH
    kdata_points = [(round(r.open, 2), round(r.close, 2), round(r.low, 2), round(r.high, 2)) for r in kdata]
    up_color = _color(colorup)
    down_color = _color(colordown)
    title = get_draw_title(kdata)
    last_record = kdata[-1]
    text = htr('{} Open:{:.2f} High:{:.2f} Low:{:.2f} Close:{:.2f} Change:{:.2f}%').format(
        last_record.datetime.number / 10000, last_record.open, last_record.high, last_record.low, last_record.close,
        100 * (last_record.close - kdata[-2].close) / kdata[-2].close)

    kline = (
        Kline()
        .add_xaxis(xaxis_data=datetimes)
        .add_yaxis(
            series_name=get_series_name(kdata),
            y_axis=kdata_points,
            itemstyle_opts=opts.ItemStyleOpts(color=up_color, color0=down_color, border_color=None, border_color0=None),
        )
        .set_global_opts(
            legend_opts=opts.LegendOpts(
                is_show=True, pos_bottom=10, pos_left="center", border_width=0,
            ),
            datazoom_opts=[
                opts.DataZoomOpts(
                    is_show=len(datetimes) > 200,
                    xaxis_index=[0, 1],  # zoom the x axis of both the K-line chart and the volume chart
                    type_="slider",
                    pos_top="85%",
                    range_start=(100 - 200 * 100 / len(datetimes)) if len(datetimes) > 200 else 0,
                    range_end=100,
                ),
            ],
            xaxis_opts=opts.AxisOpts(
                splitline_opts=opts.SplitLineOpts(is_show=False)
            ),
            yaxis_opts=opts.AxisOpts(
                is_scale=True,
                splitarea_opts=opts.SplitAreaOpts(
                    is_show=True, areastyle_opts=opts.AreaStyleOpts(opacity=1)
                ),
            ),
            tooltip_opts=opts.TooltipOpts(
                trigger="axis",
                axis_pointer_type="cross",
                background_color="rgba(245, 245, 245, 0.8)",
                border_width=1,
                border_color="#ccc",
                textstyle_opts=opts.TextStyleOpts(color="#000"),
                padding=10,
            ),
            visualmap_opts=opts.VisualMapOpts(
                is_show=False,
                dimension=2,
                series_index=5,
                is_piecewise=True,
                pieces=[
                    {"value": 1, "color": "#00da3c"},
                    {"value": -1, "color": "#ec0000"},
                ],
            ),
            axispointer_opts=opts.AxisPointerOpts(
                is_show=True,
                link=[{"xAxisIndex": "all"}],
                label=opts.LabelOpts(background_color="#777"),
            ),
            brush_opts=opts.BrushOpts(
                x_axis_index="all",
                brush_link="all",
                out_of_brush={"colorAlpha": 0.1},  # the candles out of the brush are drawn in a light color
            ),
            toolbox_opts=opts.ToolboxOpts(
                feature=opts.ToolBoxFeatureOpts(
                    save_as_image=opts.ToolBoxFeatureSaveAsImageOpts(is_show=True),  # save as an image
                    data_view=opts.ToolBoxFeatureDataViewOpts(is_show=False),  # the data view
                    magic_type=opts.ToolBoxFeatureMagicTypeOpts(is_show=False),  # switch the chart type
                    data_zoom=opts.ToolBoxFeatureDataZoomOpts(yaxis_index=False),  # zoom the area
                    brush=opts.ToolBoxFeatureBrushOpts(type_=["lineX"]),  # the brush component; type_ has no effect yet
                )
            ),
            title_opts=opts.TitleOpts(title=title),
            graphic_opts=opts.GraphicText(
                graphic_item=opts.GraphicItem(
                    right="10%",
                    top="22%"
                ),
                graphic_textstyle_opts=opts.GraphicTextStyleOpts(
                    text=text
                )
            )
        )
    )
    return kline


def volume_barplot(kdata: KData, colorup='r', colordown='g'):
    datetimes = simple_datetime_list(kdata.get_datetime_list(), kdata.get_query().ktype)
    volumes = [r.volume for r in kdata]
    up_color = _color(colorup)
    down_color = _color(colordown)
    bar_vol = (
        Bar()
        .add_xaxis(xaxis_data=datetimes)
        .add_yaxis(
            series_name="Volume",
            y_axis=volumes,
            xaxis_index=1,
            yaxis_index=1,
            label_opts=opts.LabelOpts(is_show=False),
            itemstyle_opts=opts.ItemStyleOpts(
                # the color of the volume bar: red when it rises, and green when it falls
                color=JsCode(
                    """
                function(params) {
                    var colorList;
                    if (barData[params.dataIndex][1] > barData[params.dataIndex][0]) {
                        colorList = '%s';
                    } else {
                        colorList = '%s';
                    }
                    return colorList;
                }
                """
                    % (up_color, down_color)
                )
            ),
        )
        .set_global_opts(
            xaxis_opts=opts.AxisOpts(
                type_="category",
                grid_index=1,
                axislabel_opts=opts.LabelOpts(is_show=False),
                axistick_opts=opts.AxisTickOpts(is_show=False),
                splitline_opts=opts.SplitLineOpts(is_show=False),
            ),
            yaxis_opts=opts.AxisOpts(
                axislabel_opts=opts.LabelOpts(is_show=False),
                axisline_opts=opts.AxisLineOpts(is_show=False),
                splitline_opts=opts.SplitLineOpts(is_show=False)
            ),
            legend_opts=opts.LegendOpts(is_show=False)
        )
    )
    return bar_vol


@_chart_html_wrap
def iplot(indicator, new=True, axes=None, kref=None, legend_on=False, text_on=False, text_color='k',
          zero_on=False, label=None, linestyle='-', *args, **kwargs):
    """Draw the indicator curve

    :param Indicator indicator: the Indicator instance
    :param new:          whether to create a new chart; takes effect only when axes is not specified
    :param axes:         the specified chart or Grid container
    :param kref:         the referenced K-line data, used to draw the date X coordinate
    :param legend_on:    whether to turn on the legend
    :param text_on:      whether to display the indicator name in the upper left corner
    :param text_color:   the color of the indicator name text
    :param zero_on:      whether to draw a straight line on the y=0 axis
    :param str label:    the text displayed by the label
    :param linestyle:    the line style
    :return: the chart containing the indicator
    """
    if not indicator:
        print("indicator is None")
        return None

    ilongname = kwargs.pop('ilongname', False)
    legacy_chart = kwargs.pop('chart', None)
    if legacy_chart is not None and axes is None:
        axes = legacy_chart
    if not isinstance(new, bool):
        legacy_kref, legacy_chart = new, axes
        legacy_ilongname = kref if isinstance(kref, bool) else False
        new, axes, kref = True, legacy_chart, legacy_kref
        ilongname = ilongname or legacy_ilongname

    datetimes, py_indicator = _indicator_xy(indicator, kref)
    series_name = label or indicator.name
    style_opts = {'width': 2}
    if kwargs.get('color') is not None:
        style_opts['color'] = _color(kwargs['color'])
    if linestyle and linestyle != '-':
        style_opts['type_'] = _line_type(linestyle)

    line = (
        Line()
        .add_xaxis(xaxis_data=datetimes)
        .add_yaxis(
            series_name=series_name,
            y_axis=py_indicator,
            label_opts=opts.LabelOpts(is_show=False),
            is_symbol_show=False,
            linestyle_opts=opts.LineStyleOpts(**style_opts),
        )
    )
    if zero_on:
        _attach_markline(
            line,
            opts.MarkLineOpts(
                symbol=['none', 'none'],
                label_opts=opts.LabelOpts(is_show=False),
                linestyle_opts=opts.LineStyleOpts(color='#000000', type_='dashed'),
                data=[opts.MarkLineItem(y=0)],
            ),
        )
    display_name = indicator.long_name if ilongname else indicator.name
    title = label or "%s %.2f" % (display_name, indicator[-1])

    if axes is not None:
        result = _overlap_chart(axes, line)
    else:
        line.set_global_opts(
            title_opts=opts.TitleOpts(title=title),
            legend_opts=opts.LegendOpts(is_show=legend_on),
            yaxis_opts=opts.AxisOpts(
                is_scale=True,
                splitarea_opts=opts.SplitAreaOpts(
                    is_show=True, areastyle_opts=opts.AreaStyleOpts(opacity=1)
                ),
            ),
            tooltip_opts=opts.TooltipOpts(
                trigger="axis",
                axis_pointer_type="cross",
                background_color="rgba(245, 245, 245, 0.8)",
                border_width=1,
                border_color="#ccc",
                textstyle_opts=opts.TextStyleOpts(color="#000"),
            ),
            datazoom_opts=[
                opts.DataZoomOpts(
                    is_show=len(datetimes) > 200,
                    xaxis_index=0,
                    type_="slider",
                    pos_top="92%",
                    range_start=(100 - 200 * 100 / len(datetimes)) if len(datetimes) > 200 else 0,
                    range_end=100,
                )
            ],
        )
        result = line
    if text_on:
        _add_graphic_text(result, title, color=text_color)
    return result


@_chart_html_wrap
def ibar(indicator, new=True, axes=None, kref=None, legend_on=False, text_on=False, text_color='k',
         label=None, width=0.4, color='r', edgecolor='r', zero_on=False, *args, **kwargs):
    """Draw the indicator bar chart

    :param Indicator indicator: the Indicator instance
    :param new:          whether to create a new chart; takes effect only when axes is not specified
    :param axes:         the specified chart or Grid container
    :param kref:         the referenced K-line data, used to draw the date X coordinate
    :param legend_on:    whether to turn on the legend
    :param text_on:      whether to display the indicator name in the upper left corner
    :param text_color:   the color of the indicator name text
    :param str label:    the text displayed by the label
    :param width:        the width of the bar
    :param color:        the color of the bar
    :param edgecolor:    the edge color of the bar
    :param zero_on:      whether to draw a straight line on the y=0 axis
    :return: the chart containing the indicator
    """
    if not indicator:
        print("indicator is None")
        return None

    legacy_chart = kwargs.pop('chart', None)
    if legacy_chart is not None and axes is None:
        axes = legacy_chart
    if not isinstance(new, bool):
        legacy_kref, legacy_chart = new, axes
        new, axes, kref = True, legacy_chart, legacy_kref

    datetimes, py_indicator = _indicator_xy(indicator, kref)
    series_name = label or "%s %.2f" % (indicator.long_name, indicator[-1])
    bar_width = f'{min(100.0, max(1.0, width * 100)):.0f}%'
    bar = (
        Bar()
        .add_xaxis(xaxis_data=datetimes)
        .add_yaxis(
            series_name=series_name,
            y_axis=py_indicator,
            color=_color(color),
            bar_width=bar_width,
            itemstyle_opts=opts.ItemStyleOpts(color=_color(color), border_color=_color(edgecolor)),
            label_opts=opts.LabelOpts(is_show=False)
        )
    )
    if zero_on:
        _attach_markline(
            bar,
            opts.MarkLineOpts(
                symbol=['none', 'none'],
                label_opts=opts.LabelOpts(is_show=False),
                linestyle_opts=opts.LineStyleOpts(color='#000000', type_='dashed'),
                data=[opts.MarkLineItem(y=0)],
            ),
        )
    if axes is not None:
        result = _overlap_chart(axes, bar)
    else:
        bar.set_global_opts(
            legend_opts=opts.LegendOpts(is_show=legend_on),
            yaxis_opts=opts.AxisOpts(
                is_scale=True,
                splitarea_opts=opts.SplitAreaOpts(
                    is_show=True, areastyle_opts=opts.AreaStyleOpts(opacity=1)
                ),
            ),
        )
        result = bar
    if text_on:
        _add_graphic_text(result, series_name, color=text_color)
    return result


@_chart_html_wrap
def kplot(kdata: KData, new=True, axes=None, colorup='r', colordown='g', ind_main=None, ind_sub=None):
    """Draw the K-line chart

    :param KData kdata: the K-line data
    :param bool new:    whether to display in a new window; it takes effect only when axes is not specified
    :param axes:        the specified chart or Grid container
    :param colorup:     the color of the rectangle where close >= open
    :param colordown:   the color of the rectangle where close < open
    :param ind_main:    the indicators drawn on the K-line chart
    :param ind_sub:     the indicators drawn on the volume chart
    """
    if not kdata:
        print("kdata is None")
        return None

    if not isinstance(new, bool):
        ind_main, ind_sub = new, axes
        new, axes = True, None

    kline = kplot_line(kdata, colorup=colorup, colordown=colordown)
    if ind_main is not None:
        if isinstance(ind_main, Indicator):
            ind_main = [ind_main]
        for ind in ind_main:
            kline = iplot(ind, kref=kdata, axes=kline)

    vol_bar = volume_barplot(kdata, colorup=colorup, colordown=colordown)
    if ind_sub is not None:
        if isinstance(ind_sub, Indicator):
            ind_sub = [ind_sub]
        for ind in ind_sub:
            vol_bar = iplot(ind, kref=kdata, axes=vol_bar)

    if axes is not None:
        if isinstance(axes, Grid):
            if _grid_has_room(axes):
                _grid_add(axes, kline)
                if _grid_has_room(axes):
                    _grid_add(axes, vol_bar)
                    axes.add_js_funcs("var barData = {}".format(_get_js_data_var(kdata)))
            else:
                _overlap_chart(axes, kline)
            return axes
        return _overlap_chart(axes, kline)

    grid_chart = MultiAxesGrid(grid_pos[:2])
    grid_chart.add_js_funcs("var barData = {}".format(_get_js_data_var(kdata)))
    _grid_add(grid_chart, kline)
    _grid_add(grid_chart, vol_bar)
    grid_chart.g2rootchart = vol_bar
    _brush_chart(kdata, grid_chart)
    return grid_chart


@_chart_html_wrap
def mkplot(kdata: KData, new=True, axes=None, colorup='r', colordown='g', ticksize=3):
    """Draw the American K-line (OHLC) chart

    :param KData kdata: the K-line data
    :param bool new:    kept for signature compatibility; takes effect only when axes is not specified
    :param axes:        the specified chart
    :param colorup:     the color of the lines where close >= open
    :param colordown:   the color of the lines where close < open
    :param ticksize:    open/close tick marker in pixels
    """
    if not kdata:
        print("kdata is None")
        return None

    datetimes = simple_datetime_list(kdata.get_datetime_list(), kdata.get_query().ktype)
    values = [
        [datetimes[i], round(r.open, 2), round(r.close, 2), round(r.low, 2), round(r.high, 2)]
        for i, r in enumerate(kdata)
    ]
    up_color = _color(colorup)
    down_color = _color(colordown)
    render_item = JsCode("""
    function(params, api) {
        var open = api.value(1), close = api.value(2), low = api.value(3), high = api.value(4);
        var color = close >= open ? '%s' : '%s';
        var x = api.coord([api.value(0), 0])[0];
        var yHigh = api.coord([api.value(0), high])[1];
        var yLow = api.coord([api.value(0), low])[1];
        var yOpen = api.coord([api.value(0), open])[1];
        var yClose = api.coord([api.value(0), close])[1];
        var tick = %s;
        var style = {stroke: color, fill: color, lineWidth: 1};
        return {
            type: 'group',
            children: [
                {type: 'line', shape: {x1: x, y1: yHigh, x2: x, y2: yLow}, style: style},
                {type: 'line', shape: {x1: x - tick, y1: yOpen, x2: x, y2: yOpen}, style: style},
                {type: 'line', shape: {x1: x, y1: yClose, x2: x + tick, y2: yClose}, style: style}
            ]
        };
    }
    """ % (up_color, down_color, ticksize))

    chart = _custom_chart(datetimes)
    chart.add(
        series_name=get_series_name(kdata),
        render_item=render_item,
        data=values,
        encode={'x': 0, 'y': [1, 2, 3, 4]},
    )
    if axes is not None:
        return _overlap_chart(axes, chart)

    title = get_draw_title(kdata)
    last_record = kdata[-1]
    text = htr('{} Open:{:.2f} High:{:.2f} Low:{:.2f} Close:{:.2f}').format(
        last_record.datetime.number / 10000, last_record.open, last_record.high, last_record.low, last_record.close
    )
    chart.set_global_opts(
        title_opts=opts.TitleOpts(title=title),
        xaxis_opts=opts.AxisOpts(splitline_opts=opts.SplitLineOpts(is_show=False)),
        yaxis_opts=opts.AxisOpts(
            is_scale=True,
            splitarea_opts=opts.SplitAreaOpts(is_show=True, areastyle_opts=opts.AreaStyleOpts(opacity=1))
        ),
        tooltip_opts=opts.TooltipOpts(trigger='axis', axis_pointer_type='cross'),
        datazoom_opts=[
            opts.DataZoomOpts(
                is_show=len(datetimes) > 200,
                type_='slider',
                pos_top='92%',
                range_start=(100 - 200 * 100 / len(datetimes)) if len(datetimes) > 200 else 0,
                range_end=100,
            )
        ],
        graphic_opts=opts.GraphicText(
            graphic_item=opts.GraphicItem(right='10%', top='10%'),
            graphic_textstyle_opts=opts.GraphicTextStyleOpts(text=text)
        )
    )
    return chart


@_chart_html_wrap
def sysplot(sys, new=True, axes=None, style=1, only_draw_close=False):
    """Draw the actual buy/sell signals of the system

    :param SystemBase sys: the system instance
    :param bool new: it takes effect only when axes is not specified
    :param axes: the specified chart or Grid container
    :param style: 1 | 2, the drawing style of the signal arrows
    :param bool only_draw_close: do not draw the K-line, and draw the close only
    :return: the chart with the buy/sell signals
    """
    kdata = sys.to
    if not kdata:
        print("kdata is None")
        return None

    ktype = kdata.get_query().ktype
    datetimes = simple_datetime_list(kdata.get_datetime_list(), ktype)
    date_index = dict([(d, i) for i, d in enumerate(datetimes)])

    tds = sys.tm.get_trade_list()
    buy_dates = []
    sell_dates = []
    for t in tds:
        if t.business in (BUSINESS.BUY, BUSINESS.BUY_SHORT):
            buy_dates.append(t.datetime)
        elif t.business in (BUSINESS.SELL, BUSINESS.SELL_SHORT):
            sell_dates.append(t.datetime)
    buy_dates = [d for d in simple_datetime_list(buy_dates, ktype) if d in date_index]
    sell_dates = [d for d in simple_datetime_list(sell_dates, ktype) if d in date_index]

    closep = [round(d.close, 2) for d in kdata]
    candle_gap = (max(closep) - min(closep)) * 0.05 if closep else 0.0
    buy_pos = [round(kdata[date_index[d]].low - candle_gap, 2) for d in buy_dates]
    sell_pos = [round(kdata[date_index[d]].high + candle_gap, 2) for d in sell_dates]

    base = iplot(kdata.close, kref=kdata) if only_draw_close else kplot_line(kdata)
    buy_scatter, sell_scatter = _buy_sell_scatter(buy_dates, buy_pos, sell_dates, sell_pos)
    if buy_dates:
        _overlap_chart(base, buy_scatter)
    if sell_dates:
        _overlap_chart(base, sell_scatter)

    if axes is not None:
        if isinstance(axes, Grid):
            if _grid_has_room(axes):
                _grid_add(axes, base)
                if not only_draw_close and _grid_has_room(axes):
                    _grid_add(axes, volume_barplot(kdata))
                    axes.add_js_funcs("var barData = {}".format(_get_js_data_var(kdata)))
            else:
                _overlap_chart(axes, base)
            return axes
        return _overlap_chart(axes, base)

    if only_draw_close:
        return base

    vol_bar = volume_barplot(kdata)
    grid_chart = MultiAxesGrid(grid_pos[:2])
    grid_chart.add_js_funcs("var barData = {}".format(_get_js_data_var(kdata)))
    _grid_add(grid_chart, base)
    _grid_add(grid_chart, vol_bar)
    grid_chart.g2rootchart = vol_bar
    _brush_chart(kdata, grid_chart)
    return grid_chart


def _performance_page(tm, query, ref_stk, ext=True, log=False):
    """Build the ECharts performance page shared by tm_performance and sys_performance."""
    sh000001_k = get_kdata('sh000001', query)
    ref_dates = sh000001_k.get_datetime_list()
    ref_k = ref_stk.get_kdata(query)

    funds_list = tm.get_funds_list(ref_dates)
    funds = VALUE([f.net_assets for f in funds_list])
    funds_return = [f.net_assets / f.total_base if f.total_base != 0.0 else constant.null_price
                    for f in funds_list]
    funds_return = VALUE(funds_return, align_dates=ref_dates)
    funds_return.name = htr('{} Cumulative Return {:<.2f}%').format(tm.name, funds_return[-1] * 100.)
    ref_return = ALIGN(ROCR(ref_k.close, 0), ref_dates)
    ref_return.name = f"{ref_stk.name}({ref_stk.market_code})"

    per = tm.get_performance(sh000001_k[-1].datetime, ext=ext)
    text = per.report()

    max_pullback = MDD(funds)[-1]
    mdd_current = MDD_CURRENT(funds)[-1]

    # Sharpe ratio: the arithmetic annualized return over the sample standard deviation, both on
    # the natural-day series with the external cash flows removed (same basis as the plugin)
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
        flow = flow_by_day.get(nat_days[i], 0.0)
        r = (nat_values[i] - flow - prev) / prev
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

    line = iplot(ref_return)
    line = iplot(funds_return, axes=line)
    line.set_global_opts(
        yaxis_opts=opts.AxisOpts(type_='log') if log else opts.AxisOpts(
            is_scale=True,
            splitarea_opts=opts.SplitAreaOpts(is_show=True, areastyle_opts=opts.AreaStyleOpts(opacity=1))
        ),
        datazoom_opts=[
            opts.DataZoomOpts(
                is_show=len(ref_dates) > 500,
                xaxis_index=0,
                type_='slider',
                pos_top='92%',
                range_start=(100 - 500 * 100 / len(ref_dates)) if len(ref_dates) > 500 else 0,
                range_end=100,
            )
        ],
    )

    page = Page()
    page.add(line)

    tchart = MultiLineTextChart(opts.InitOpts(height='65px'))
    tchart.add(t1, y=5)
    tchart.add(t2)
    tchart.add(t3)
    page.add(tchart)

    txchart = MultiLineTextChart(opts.InitOpts(height='550px'))
    tlines = text.splitlines()
    tlcount = len(tlines)
    for i in range(tlcount // 2):
        txchart.add(tlines[i])
    txchart.reset_position(y=5)
    for i in range(tlcount // 2, tlcount):
        txchart.add(tlines[i], x=400)
    page.add(txchart)
    return page


@_chart_html_wrap
def tm_performance(tm: TradeManager, query: Query, ref_stk: Stock = None, ext: bool = True, log: bool = False):
    """Draw the account cumulative return curve and performance report

    :param TradeManager tm: the account (the TradeManager) instance
    :param Query query: the query for the date range
    :param Stock ref_stk: the reference stock, sh000300 (the CSI 300) by default
    :param bool ext: whether to calculate the extended information
    :param bool log: whether the Y axis uses logarithmic coordinates
    :return: a Page containing the return curve and the statistics
    """
    if ref_stk is None:
        ref_stk = get_stock('sh000300')
    return _performance_page(tm, query, ref_stk, ext=ext, log=log)


@_chart_html_wrap
def sys_performance(sys, ref_stk=None, ext=True, log=False):
    """Draw the system performance, i.e. the account cumulative return curve

    :param SystemBase sys: the SYS instance
    :param Stock ref_stk: the reference stock, sh000300 (the CSI 300) by default
    :param bool ext: whether to calculate the extended information
    :param bool log: whether the Y axis uses logarithmic coordinates
    :return: a Page containing the return curve and the statistics
    """
    if ref_stk is None:
        ref_stk = get_stock('sh000300')
    return tm_performance(sys.tm, sys.query, ref_stk, ext=ext, log=log)


def _heatmap_chart(months, years, values, annotations, title, v_limit, axes=None):
    """Build a year-month heatmap with optional cell annotations.

    values and annotations are keyed by (year, month).
    """
    x_labels = [str(m) for m in months]
    y_labels = [str(y) for y in years]
    data = []
    annot_map = {}
    for yi, year in enumerate(years):
        for xi, month in enumerate(months):
            ret = values.get((year, month))
            if ret is not None and math.isfinite(ret):
                data.append([xi, yi, float(round(ret, 2))])
            text = annotations.get((year, month), '')
            if text:
                annot_map[f'{xi}_{yi}'] = text

    if axes is None:
        chart, target = HeatMap(), None
    elif isinstance(axes, HeatMap):
        chart, target = axes, None
    else:
        chart, target = HeatMap(), axes
    chart.add_xaxis(xaxis_data=x_labels)
    chart.add_yaxis(
        series_name='',
        yaxis_data=y_labels,
        value=data,
        label_opts=opts.LabelOpts(
            is_show=bool(annot_map),
            position='inside',
            formatter=JsCode("function(p){return annotMap[p.value[0] + '_' + p.value[1]] || '';}"),
        ),
    )
    annot_js = f'var annotMap = {json.dumps(annot_map, ensure_ascii=False)};'
    chart.add_js_funcs(annot_js)
    chart.set_global_opts(
        title_opts=opts.TitleOpts(title=title),
        xaxis_opts=opts.AxisOpts(name=htr('Month'), type_='category'),
        yaxis_opts=opts.AxisOpts(name=htr('Year'), type_='category'),
        visualmap_opts=opts.VisualMapOpts(
            min_=-v_limit, max_=v_limit, is_show=True, orient='vertical',
            pos_right='2%', pos_top='middle', item_width=15, item_height=120,
            range_color=['#00da3c', '#ffffff', '#ec0000'],
        ),
        tooltip_opts=opts.TooltipOpts(
            formatter=JsCode("function(p){return annotMap[p.value[0] + '_' + p.value[1]] || p.value[2];}")
        ),
    )
    if target is not None:
        result = _attach_new_chart(target, chart)
        if result is not chart and hasattr(result, 'add_js_funcs'):
            # Grid.add does not carry the js functions of the added chart
            result.add_js_funcs(annot_js)
        return result
    return chart


@_chart_html_wrap
def iheatmap(ind, axes=None):
    """Draw the year-month return heatmap of the indicator

    The indicator return = (the value at the end of the current month - the value at the end of
    the last month) / the value at the end of the last month * 100

    The indicator should have been calculated (i.e. it has values) and be a time series

    :param ind: the specified indicator
    :param axes: the HeatMap chart to draw in; None by default, which means a new chart is created
    :return: the HeatMap chart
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
    return _heatmap_chart(months, years, values_map, annotations, htr('Year-Month Return (%) Heatmap'),
                          v_limit, axes)


def _macd_chart(axes, kdata, n1, n2, n3, bar_colors=None):
    """Draw the MACD bars and DIF/DEA lines onto an ECharts chart."""
    dates = simple_datetime_list(kdata.get_datetime_list(), kdata.get_query().ktype)
    macd = MACD(CLOSE(kdata), n1, n2, n3)
    bmacd, fmacd, smacd = macd.get_result(0), macd.get_result(1), macd.get_result(2)

    text = 'MACD(%s,%s,%s) DIF:%.2f, DEA:%.2f, BAR:%.2f' % (n1, n2, n3, fmacd[-1], smacd[-1], bmacd[-1])
    if bar_colors is None:
        bar_colors = ['#ec0000' if v > 0 else '#00da3c' for v in bmacd]
    bar_data = [
        opts.BarItem(name=d, value=round(v, 4), itemstyle_opts=opts.ItemStyleOpts(color=_color(bar_colors[i])))
        for i, (d, v) in enumerate(zip(dates, bmacd))
    ]
    bar = (
        Bar()
        .add_xaxis(xaxis_data=dates)
        .add_yaxis(series_name='MACD', y_axis=bar_data, bar_width='40%',
                   label_opts=opts.LabelOpts(is_show=False))
    )
    line = Line().add_xaxis(xaxis_data=dates)
    line.add_yaxis(
        series_name='DIF', y_axis=_clean_values(fmacd, 4), is_symbol_show=False,
        linestyle_opts=opts.LineStyleOpts(color='#3333ff', width=1.5, type_='dashed'),
        label_opts=opts.LabelOpts(is_show=False),
    )
    line.add_yaxis(
        series_name='DEA', y_axis=_clean_values(smacd, 4), is_symbol_show=False,
        linestyle_opts=opts.LineStyleOpts(color='#ffff00', width=1.5),
        label_opts=opts.LabelOpts(is_show=False),
    )
    bar.overlap(line)
    if axes is None:
        return _add_graphic_text(bar, text)
    if isinstance(axes, Grid):
        if _grid_has_room(axes):
            _grid_add(axes, bar)
        else:
            _merge_chart_options(axes.options, bar, 0)
        return _add_graphic_text(axes, text)
    _overlap_chart(axes, bar)
    return _add_graphic_text(axes, text)


@_chart_html_wrap
def ax_draw_macd(axes, kdata, n1=12, n2=26, n3=9):
    """Draw MACD onto the specified ECharts chart (or a new chart when axes is None)

    :param axes: the specified chart
    :param KData kdata: KData
    :param int n1: the parameter 1 of the MACD indicator
    :param int n2: the parameter 2 of the MACD indicator
    :param int n3: the parameter 3 of the MACD indicator
    :return: the chart containing the MACD
    """
    return _macd_chart(axes, kdata, n1, n2, n3)


@_chart_html_wrap
def ax_draw_macd2(axes, ref, kdata, n1=12, n2=26, n3=9):
    """Draw MACD in gray when the BAR change disagrees with ref, red when both rise,
    and green when both fall.

    :param axes: the specified chart
    :param ref: the reference sequence, EMA
    :param KData kdata: KData
    :param int n1: the parameter 1 of the MACD indicator
    :param int n2: the parameter 2 of the MACD indicator
    :param int n3: the parameter 3 of the MACD indicator
    :return: the chart containing the MACD
    """
    bmacd = MACD(CLOSE(kdata), n1, n2, n3).get_result(0)
    colors = []
    for i in range(len(bmacd)):
        if i > 0 and ref[i] - ref[i - 1] > 0 and bmacd[i] - bmacd[i - 1] > 0:
            colors.append('#ec0000')
        elif i > 0 and ref[i] - ref[i - 1] < 0 and bmacd[i] - bmacd[i - 1] < 0:
            colors.append('#00da3c')
        else:
            colors.append('#BFBFBF')
    return _macd_chart(axes, kdata, n1, n2, n3, bar_colors=colors)


def _buy_sell_scatter(buy_dates, buy_pos, sell_dates, sell_pos):
    """Create the buy/sell arrow scatter series used by sysplot and sgplot."""
    buy_scatter = (
        Scatter()
        .add_xaxis(buy_dates)
        .add_yaxis(
            series_name='buys',
            y_axis=buy_pos,
            label_opts=opts.LabelOpts(is_show=True, formatter='B', distance=5, position='bottom', color='#ec0000'),
            symbol='arrow',
            symbol_size=[5, 10],
            symbol_rotate=0,
            itemstyle_opts=opts.ItemStyleOpts(color='#ec0000'),
        )
    )
    sell_scatter = (
        Scatter()
        .add_xaxis(sell_dates)
        .add_yaxis(
            series_name='sells',
            y_axis=sell_pos,
            label_opts=opts.LabelOpts(is_show=True, formatter='S', distance=5, position='top', color='#0000ff'),
            symbol='arrow',
            symbol_size=[5, 10],
            symbol_rotate=180,
            itemstyle_opts=opts.ItemStyleOpts(color='#0000ff'),
        )
    )
    return buy_scatter, sell_scatter


@_chart_html_wrap
def sgplot(sg, new=True, axes=None, style=1, kdata=None):
    """Draw the buy/sell signals of a signal generator

    :param SignalBase sg: the signal generator
    :param bool new: it takes effect only when axes is not specified
    :param axes: the chart object in which to draw
    :param style: 1 | 2, the drawing style of the signal arrows
    :param KData kdata: the specified KData; when None, sg.to is used
    :return: the chart with the signal arrows
    """
    kdata = sg.to if kdata is None else kdata
    if not kdata:
        print("kdata is None")
        return None

    datetimes = simple_datetime_list(kdata.get_datetime_list(), kdata.get_query().ktype)
    date_index = {d: i for i, d in enumerate(datetimes)}
    closep = [round(r.close, 2) for r in kdata]
    candle_gap = (max(closep) - min(closep)) * 0.05 if closep else 0.0

    buy_dates = [d for d in simple_datetime_list(sg.get_buy_signal(), kdata.get_query().ktype) if d in date_index]
    sell_dates = [d for d in simple_datetime_list(sg.get_sell_signal(), kdata.get_query().ktype) if d in date_index]
    buy_pos = [round(kdata[date_index[d]].low - candle_gap, 2) for d in buy_dates]
    sell_pos = [round(kdata[date_index[d]].high + candle_gap, 2) for d in sell_dates]

    buy_scatter, sell_scatter = _buy_sell_scatter(buy_dates, buy_pos, sell_dates, sell_pos)
    if axes is None:
        axes = kplot_line(kdata) if new else Line().add_xaxis(xaxis_data=datetimes)
    _overlap_chart(axes, buy_scatter)
    _overlap_chart(axes, sell_scatter)
    return axes


def _validity_markarea(dates, flags, upcolor, downcolor, alpha, y=('min', 'max')):
    """Build contiguous markArea items for a validity series.

    The vertical range is given by the coordinate pair y, using the ECharts 'min'/'max'
    keywords or explicit values (the dedicated -1/1 panel).
    """
    items = []
    start = 0
    for i in range(1, len(flags) + 1):
        if i == len(flags) or flags[i] != flags[start]:
            color = _color(upcolor if flags[start] else downcolor)
            items.append([
                {'coord': [dates[start], y[0]], 'itemStyle': {'color': color, 'opacity': alpha}},
                {'coord': [dates[i - 1], y[1]]},
            ])
            start = i
    return opts.MarkAreaOpts(data=items, label_opts=opts.LabelOpts(is_show=False))


def _validity_line(dates, flags, upcolor, downcolor, alpha, series_name, panel=False):
    """Build the validity band chart; panel=True creates a dedicated -1/1 panel."""
    line = Line().add_xaxis(xaxis_data=dates)
    if panel:
        line.add_yaxis(
            series_name=series_name,
            y_axis=[1.0 if f else -1.0 for f in flags],
            is_symbol_show=False,
            is_smooth=False,
            linestyle_opts=opts.LineStyleOpts(width=0, opacity=0),
            itemstyle_opts=opts.ItemStyleOpts(opacity=0),
            label_opts=opts.LabelOpts(is_show=False),
            markarea_opts=_validity_markarea(dates, flags, upcolor, downcolor, alpha, y=(-1, 1)),
        )
        line.set_global_opts(
            title_opts=opts.TitleOpts(title=''),
            yaxis_opts=opts.AxisOpts(
                min_=-1.2,
                max_=1.2,
                axislabel_opts=opts.LabelOpts(is_show=False),
                splitline_opts=opts.SplitLineOpts(is_show=False),
                axisline_opts=opts.AxisLineOpts(is_show=False),
                axistick_opts=opts.AxisTickOpts(is_show=False),
            ),
            legend_opts=opts.LegendOpts(is_show=False),
            tooltip_opts=opts.TooltipOpts(trigger='axis', axis_pointer_type='cross'),
        )
    else:
        line.add_yaxis(
            series_name=series_name,
            y_axis=[None] * len(dates),
            is_symbol_show=False,
            label_opts=opts.LabelOpts(is_show=False),
            markarea_opts=_validity_markarea(dates, flags, upcolor, downcolor, alpha, y=('min', 'max')),
        )
    return line


def _validity_plot(kdata, dates, flags, new, axes, upcolor, downcolor, alpha, series_name):
    """Attach validity bands to axes or build the two-panel K-line/validity layout."""
    if axes is None:
        if new:
            grid = create_two_axes_figure()
            _grid_add(grid, kplot_line(kdata))
            _grid_add(grid, _validity_line(dates, flags, upcolor, downcolor, alpha, series_name, panel=True))
            return grid
        return _validity_line(dates, flags, upcolor, downcolor, alpha, series_name, panel=True)

    if isinstance(axes, Grid):
        if not _grid_has_charts(axes):
            if _grid_capacity(axes) >= 2:
                _grid_add(axes, kplot_line(kdata))
                _grid_add(axes, _validity_line(dates, flags, upcolor, downcolor, alpha, series_name, panel=True))
            else:
                kline = kplot_line(kdata)
                _overlap_chart(kline, _validity_line(dates, flags, upcolor, downcolor, alpha, series_name))
                _grid_add(axes, kline)
            return axes
        if _grid_has_room(axes):
            _grid_add(axes, _validity_line(dates, flags, upcolor, downcolor, alpha, series_name, panel=True))
        else:
            _overlap_chart(axes, _validity_line(dates, flags, upcolor, downcolor, alpha, series_name))
        return axes

    return _overlap_chart(axes, _validity_line(dates, flags, upcolor, downcolor, alpha, series_name))


@_chart_html_wrap
def evplot(ev, ref_kdata, new=True, axes=None, upcolor='red', downcolor='blue', alpha=0.2):
    """Draw the market environment (the validity judgment) as bands in its own panel

    :param EnvironmentBase ev: the market environment
    :param KData ref_kdata: used as the date reference
    :param bool new: it takes effect only when axes is not specified
    :param axes: the chart or Grid container in which to draw
    :param upcolor: the color when the environment is valid
    :param downcolor: the color when the environment is invalid
    :param alpha: the transparency
    :return: the chart with the validity bands
    """
    ref_dates = ref_kdata.get_datetime_list()
    dates = simple_datetime_list(ref_dates, ref_kdata.get_query().ktype)
    flags = [bool(ev.is_valid(d)) for d in ref_dates]
    return _validity_plot(ref_kdata, dates, flags, new, axes, upcolor, downcolor, alpha, htr('Environment'))


@_chart_html_wrap
def cnplot(cn, new=True, axes=None, kdata=None, upcolor='red', downcolor='blue', alpha=0.2):
    """Draw the condition (the system valid condition) as bands in its own panel

    :param ConditionBase cn: the condition base
    :param bool new: it takes effect only when axes is not specified
    :param axes: the chart or Grid container in which to draw
    :param KData kdata: the specified KData; when None, cn.to is used
    :param upcolor: the color when the condition is valid
    :param downcolor: the color when the condition is invalid
    :param alpha: the transparency
    :return: the chart with the validity bands
    """
    if kdata is None:
        kdata = cn.to
    else:
        cn.to = kdata

    ref_dates = kdata.get_datetime_list()
    dates = simple_datetime_list(ref_dates, kdata.get_query().ktype)
    flags = [bool(cn.is_valid(d)) for d in ref_dates]
    return _validity_plot(kdata, dates, flags, new, axes, upcolor, downcolor, alpha, htr('Condition'))


@_chart_html_wrap
def tm_heatmap(tm, start_date, end_date=None, axes=None, show_high_low=False):
    """Draw the year-month return heatmap of the account

    :param tm: the trade manager (the account)
    :param start_date: the start date
    :param end_date: the end date, today by default
    :param axes: the HeatMap chart to draw in; None by default, which means a new chart is created
    :param show_high_low: whether to display the monthly highest and lowest returns
    :return: the HeatMap chart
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
    return _heatmap_chart(x_labels, years, values_map, annotations,
                          htr('{} Year-Month Return (%) Heatmap').format(tm.name), v_limit, axes)


@_chart_html_wrap
def tm_year_profit(tm, start_date, end_date=None, axes=None, show_high_low=True):
    """Draw the annual return bar chart of the account

    :param tm: the trade manager (the account)
    :param start_date: the start date
    :param end_date: the end date, today by default
    :param axes: the Bar chart to draw in; None by default, which means a new chart is created
    :param show_high_low: whether to display the yearly highest and lowest returns
    :return: the Bar chart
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
    bars = []
    whisker_data = []
    for i, (ret, max_ret, min_ret) in enumerate(
            yearly[['return', 'max_return', 'min_return']].itertuples(index=False, name=None)):
        label_text = f'{ret:.2f}%'
        if show_high_low:
            label_text += f'\n↑{max_ret:.2f} ↓{min_ret:.2f}'
            whisker_data.append([i, float(min_ret), float(max_ret)])
        bars.append(
            opts.BarItem(
                name=years[i],
                value=float(round(ret, 2)),
                itemstyle_opts=opts.ItemStyleOpts(color='#ec0000' if ret >= 0 else '#00da3c', opacity=0.9),
                label_opts=opts.LabelOpts(
                    is_show=True,
                    position='top' if ret >= 0 else 'bottom',
                    formatter=label_text,
                    font_size=9,
                ),
            )
        )

    if axes is None:
        chart, target = Bar(), None
    elif isinstance(axes, Bar):
        chart, target = axes, None
    else:
        chart, target = Bar(), axes
    chart.add_xaxis(xaxis_data=years)
    chart.add_yaxis(
        series_name=htr('Return (%)'),
        y_axis=bars,
        bar_width='60%',
        label_opts=opts.LabelOpts(is_show=True),
    )
    if show_high_low and whisker_data:
        whisker = (
            _custom_chart(years)
            .add(
                series_name=htr('Highest/Lowest Return Range'),
                render_item=JsCode("""
                function(params, api) {
                    var x = api.coord([api.value(0), 0])[0];
                    var yLow = api.coord([api.value(0), api.value(1)])[1];
                    var yHigh = api.coord([api.value(0), api.value(2)])[1];
                    return {
                        type: 'line',
                        shape: {x1: x, y1: yLow, x2: x, y2: yHigh},
                        style: {stroke: '#666', lineWidth: 1.5}
                    };
                }
                """),
                data=whisker_data,
                encode={'x': 0, 'y': [1, 2]},
            )
        )
        _overlap_chart(chart, whisker)
    chart.set_global_opts(
        title_opts=opts.TitleOpts(title=htr('{} Annual Return (%) Bar Chart').format(tm.name)),
        xaxis_opts=opts.AxisOpts(name=htr('Year'), type_='category'),
        yaxis_opts=opts.AxisOpts(name=htr('Return (%)'), splitline_opts=opts.SplitLineOpts(
            is_show=True, linestyle_opts=opts.LineStyleOpts(type_='dashed', opacity=0.7))),
        legend_opts=opts.LegendOpts(is_show=show_high_low),
        tooltip_opts=opts.TooltipOpts(trigger='axis', axis_pointer_type='shadow'),
    )
    if target is not None:
        return _attach_new_chart(target, chart)
    return chart


@_chart_html_wrap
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


def _cond_true(value):
    """A condition value is established only when it is finite and positive."""
    return value is not None and math.isfinite(value) and value > 0


def _tdx_xaxis(cond, kdata=None):
    xaxis = _indicator_xaxis(cond, kdata)
    if len(xaxis) != len(cond):
        xaxis = list(range(len(cond)))
    return xaxis


def _finish_tdx(axes, chart, xaxis):
    """Attach the chart to axes or return it as a standalone chart."""
    if axes is not None:
        return _overlap_chart(axes, chart)
    if not chart.options.get('xAxis') or not chart.options['xAxis'][0].get('data'):
        chart.add_xaxis(xaxis_data=list(xaxis))
    return _standalone_opts(chart, n=len(xaxis))


def _line_type(linestyle):
    return {'--': 'dashed', ':': 'dotted', '-.': 'dashed'}.get(linestyle, 'solid')


@_chart_html_wrap
def STICKLINE(cond: Indicator, price1: Indicator, price2: Indicator, width: float = 2.0,
              empty: bool = False, color='m', alpha=1.0, kdata=None, new=False, axes=None):
    """Draw a bar between price1 and price2 when cond is satisfied.

    Note: cond, price1 and price2 should contain data; otherwise, specify kdata as the context of
    the indicator calculation

    :param cond (Indicator): the condition expression, used to determine whether to draw the bar
    :param price1 (Indicator): the first price
    :param price2 (Indicator): the second price
    :param width (float, optional): the width of the bar. Defaults to 2.0.
    :param empty (bool, optional): hollow. Defaults to False.
    :param color (str, optional): the color. Defaults to 'm'.
    :param alpha (float, optional): the transparency. Defaults to 1.0.
    :param kdata: the specified context K-line. Defaults to None.
    :param new (bool, optional): kept for signature compatibility. Defaults to False.
    :param axes: the specified chart. Defaults to None.
    :return: the chart with the bars
    """
    hku_check(cond is not None and price1 is not None and price2 is not None, "cond, price1, price2 cannot be None")
    cond, price1, price2 = _resolve_indicators(kdata, cond, price1, price2)
    hku_check(len(cond) == len(price1) == len(price2), "cond, price1, price2 length not match")
    hku_warn_if(len(cond) <= 0, "cond, price1, price2 length <=0")

    xaxis = _tdx_xaxis(cond, kdata)
    bar_width = f'{min(100.0, max(1.0, 0.3 * width * 100)):.0f}%'
    lower, height = [], []
    for i in range(len(cond)):
        if _cond_true(cond[i]) and math.isfinite(price1[i]) and math.isfinite(price2[i]):
            lower.append(round(min(price1[i], price2[i]), 4))
            height.append(round(abs(price1[i] - price2[i]), 4))
        else:
            lower.append(None)
            height.append(0)

    chart = Bar().add_xaxis(xaxis_data=xaxis)
    chart.add_yaxis(
        series_name='_stickline_base',
        y_axis=lower,
        stack='stickline',
        bar_width=bar_width,
        category_gap='0%',
        itemstyle_opts=opts.ItemStyleOpts(opacity=0),
        label_opts=opts.LabelOpts(is_show=False),
    )
    chart.add_yaxis(
        series_name='STICKLINE',
        y_axis=height,
        stack='stickline',
        bar_width=bar_width,
        category_gap='0%',
        itemstyle_opts=opts.ItemStyleOpts(
            color='transparent' if empty else _color(color),
            border_color=_color(color),
            border_width=1 if empty else 0,
            opacity=alpha,
        ),
        label_opts=opts.LabelOpts(is_show=False),
    )
    return _finish_tdx(axes, chart, xaxis)


@_chart_html_wrap
def DRAWBAND(val1: Indicator, color1='m', val2: Indicator = None, color2='b',
             kdata=None, alpha=0.2, new=False, axes=None, linestyle='-'):
    """Draw the band between val1 and val2: color1 when val1 > val2, color2 otherwise.

    :param val1 (Indicator): the indicator 1
    :param color1 (str, optional): the color 1. Defaults to 'm'.
    :param val2 (Indicator, optional): the indicator 2. Defaults to None.
    :param color2 (str, optional): the color 2. Defaults to 'b'.
    :param kdata: the indicator context. Defaults to None.
    :param alpha (float, optional): the transparency. Defaults to 0.2.
    :param new (bool, optional): kept for signature compatibility. Defaults to False.
    :param axes: the specified chart. Defaults to None.
    :param linestyle (str, optional): kept for signature compatibility. Defaults to '-'.
    :return: the chart with the band
    """
    hku_check(val1 is not None, "val1 cannot be None")
    val1, val2 = _resolve_indicators(kdata, val1, val2)
    if val2 is None:
        val2 = CVAL(val1, 0.)
    hku_check(len(val1) == len(val2), "val1, val2 length not match")
    hku_warn_if(len(val1) <= 0, "val1, val2 length <=0")

    xaxis = _tdx_xaxis(val1, kdata)
    base, height1, height2 = [], [], []
    for v1, v2 in zip(val1, val2):
        if math.isfinite(v1) and math.isfinite(v2):
            base.append(round(min(v1, v2), 4))
            height1.append(round(abs(v1 - v2), 4) if v1 > v2 else 0)
            height2.append(round(abs(v1 - v2), 4) if v1 <= v2 else 0)
        else:
            base.append(None)
            height1.append(0)
            height2.append(0)

    chart = Bar().add_xaxis(xaxis_data=xaxis)
    for series_name, values, color in (
        ('_drawband_base', base, None),
        ('DRAWBAND_1', height1, color1),
        ('DRAWBAND_2', height2, color2),
    ):
        chart.add_yaxis(
            series_name=series_name,
            y_axis=values,
            stack='drawband',
            bar_width='100%',
            category_gap='0%',
            itemstyle_opts=opts.ItemStyleOpts(color=_color(color), opacity=0 if color is None else alpha),
            label_opts=opts.LabelOpts(is_show=False),
        )
    return _finish_tdx(axes, chart, xaxis)


@_chart_html_wrap
def PLOYLINE(cond: Indicator, price: Indicator, kdata: KData = None, color: str = 'm',
             linewidth=1.0, new=False, axes=None, *args, **kwargs):
    """Draw a polyline with the PRICE vertices where COND is satisfied.

    :param cond (Indicator): the specified condition
    :param price (Indicator): the position
    :param kdata (KData, optional): the specified context. Defaults to None.
    :param color (str, optional): the color. Defaults to 'm'.
    :param linewidth (float, optional): the width. Defaults to 1.0.
    :param new (bool, optional): kept for signature compatibility. Defaults to False.
    :param axes: the specified chart. Defaults to None.
    :return: the chart with the polyline
    """
    hku_check(cond is not None and price is not None, "cond, price cannot be None")
    cond, price = _resolve_indicators(kdata, cond, price)
    ind = IF(cond, price, constant.null_price)
    if kdata is not None and isinstance(price, Indicator) and ind.get_context() is None:
        ind = ind(kdata)
    hku_check(len(ind) == len(price), "cond, price length not match!")
    hku_warn_if(len(ind) <= 0, "cond length <=0")

    xaxis = _tdx_xaxis(ind, kdata)
    chart = Line().add_xaxis(xaxis_data=xaxis)
    chart.add_yaxis(
        series_name='PLOYLINE',
        y_axis=_clean_values(ind, 2),
        is_connect_nones=False,
        is_symbol_show=False,
        linestyle_opts=opts.LineStyleOpts(color=_color(color), width=linewidth),
        label_opts=opts.LabelOpts(is_show=False),
    )
    return _finish_tdx(axes, chart, xaxis)


@_chart_html_wrap
def DRAWLINE(cond1: Indicator, price1: Indicator, cond2: Indicator, price2: Indicator,
             expand: int = 0, kdata: KData = None, color: str = 'm', new=False, axes=None, *args, **kwargs):
    """Draw straight lines between the points satisfying cond1 and cond2.

    :param cond1 (Indicator): the condition 1
    :param price1 (Indicator): the position 1
    :param cond2 (Indicator): the condition 2
    :param price2 (Indicator): the position 2
    :param expand (int, optional): 0: no extension | 1: extend to the right | 10: extend to the left
        | 11: extend to both directions. Defaults to 0.
    :param kdata (KData, optional): the specified context. Defaults to None.
    :param color (str, optional): the specified color. Defaults to 'm'.
    :param new (bool, optional): kept for signature compatibility. Defaults to False.
    :param axes: the specified chart. Defaults to None.
    :return: the chart with the lines
    """
    hku_check(cond1 is not None and cond2 is not None and price1 is not None and price2 is not None,
              "cond1, cond2, price1, price2 cannot be None")
    hku_check(expand in (0, 1, 10, 11), "expand must be 0, 1, 10 or 11")
    cond1, price1, cond2, price2 = _resolve_indicators(kdata, cond1, price1, cond2, price2)
    hku_check(len(cond1) == len(cond2) == len(price1) == len(price2), "cond1, cond2, price1, price2 length not match")
    hku_warn_if(len(cond1) <= 0, "cond1, cond2, price1, price2 length <=0")

    length = len(cond1)
    xaxis = _tdx_xaxis(cond1, kdata)
    x1, y1 = None, None
    segments = []
    for i in range(length):
        if _cond_true(cond1[i]) and math.isfinite(price1[i]):
            if x1 is None:
                x1, y1 = xaxis[i], price1[i]
            else:
                x1, y1 = None, None
        if _cond_true(cond2[i]) and math.isfinite(price2[i]) and x1 is not None:
            val = price2[i]
            if expand == 0:
                points = [(x1, y1), (xaxis[i], val)]
            elif expand == 1:
                points = [(x1, y1)] + [(xaxis[n], val) for n in range(i, length)]
            else:
                end = i + 1 if expand == 10 else length
                points = [(xaxis[n], val) for n in range(0, end)]
            segments.extend(zip(points, points[1:]))
            x1, y1 = None, None

    chart = Line().add_xaxis(xaxis_data=xaxis).add_yaxis(
        series_name='DRAWLINE',
        y_axis=[None] * length,
        is_symbol_show=False,
        label_opts=opts.LabelOpts(is_show=False),
    )
    if segments:
        _attach_markline(
            chart,
            _markline_from_segments(
                segments, color, width=kwargs.get('linewidth', 2), line_type=_line_type(kwargs.get('linestyle', '-'))
            ),
        )
    return _finish_tdx(axes, chart, xaxis)


@_chart_html_wrap
def DRAWTEXT(cond: Indicator, price: Indicator, text: str, kdata: KData = None,
             color: str = 'm', new=False, axes=None, *args, **kwargs):
    """Display text at the price position when cond is satisfied.

    :param cond (Indicator): the condition
    :param price (Indicator): the display position
    :param text (str): the text to display
    :param kdata (KData, optional): the specified context. Defaults to None.
    :param color (str, optional): the specified color. Defaults to 'm'.
    :param new (bool, optional): kept for signature compatibility. Defaults to False.
    :param axes: the specified chart. Defaults to None.
    :return: the chart with the text
    """
    hku_check(cond is not None and price is not None, "cond, price cannot be None")
    cond, price = _resolve_indicators(kdata, cond, price)
    hku_check(len(cond) == len(price), "cond, price length not match")
    hku_warn_if(len(cond) <= 0, "cond length <=0")

    xaxis = _tdx_xaxis(cond, kdata)
    items = [
        (xaxis[i], round(price[i], 2), text, color)
        for i in range(getattr(cond, 'discard', 0), len(cond))
        if _cond_true(cond[i]) and math.isfinite(price[i])
    ]
    chart = Line().add_xaxis(xaxis_data=xaxis).add_yaxis(
        series_name='DRAWTEXT',
        y_axis=[None] * len(cond),
        is_symbol_show=False,
        label_opts=opts.LabelOpts(is_show=False),
    )
    if items:
        _attach_markpoint(chart, _markpoints_from_labels(items))
    return _finish_tdx(axes, chart, xaxis)


@_chart_html_wrap
def DRAWTEXT_FIX(cond: Indicator, x: float, y: float, type: int, text: str,
                 kdata: KData = None, color: str = 'm', new=False, axes=None, *args, **kwargs):
    """Display the text at a fixed position (x, y) relative to the upper left corner.

    :param cond (Indicator): the condition
    :param x (float): the x coordinate in [0, 1]
    :param y (float): the y coordinate in [0, 1]
    :param type (int): 0 left aligned | 1 right aligned
    :param text (str): the text to display
    :param kdata (KData, optional): the specified context. Defaults to None.
    :param color (str, optional): the specified color. Defaults to 'm'.
    :param new (bool, optional): kept for signature compatibility. Defaults to False.
    :param axes: the specified chart. Defaults to None.
    :return: the chart with the fixed text
    """
    hku_check(cond is not None, "cond cannot be None")
    cond, = _resolve_indicators(kdata, cond)
    hku_warn_if(len(cond) <= 0, "cond length <=0")

    chart, _ = _ensure_chart(axes, new)
    if any(_cond_true(cond[i]) for i in range(getattr(cond, 'discard', 0), len(cond))):
        graphic = opts.GraphicText(
            graphic_item=opts.GraphicItem(left=f'{x * 100}%', top=f'{y * 100}%', z=100),
            graphic_textstyle_opts=opts.GraphicTextStyleOpts(
                text=text,
                text_align='left' if type == 0 else 'right',
                graphic_basicstyle_opts=opts.GraphicBasicStyleOpts(fill=_color(color)),
            )
        )
        _append_graphic(chart, graphic)
    return chart


@_chart_html_wrap
def DRAWNUMBER(cond: Indicator, price: Indicator, number, kdata: KData = None,
               color: str = 'm', new=False, axes=None, *args, **kwargs):
    """Draw the number at the price position when cond is satisfied.

    :param cond (Indicator): the condition
    :param price (Indicator): the drawing position
    :param number: the number to draw (Indicator or scalar)
    :param kdata (KData, optional): the specified context. Defaults to None.
    :param color (str, optional): the specified color. Defaults to 'm'.
    :param new (bool, optional): kept for signature compatibility. Defaults to False.
    :param axes: the specified chart. Defaults to None.
    :return: the chart with the numbers
    """
    hku_check(cond is not None and price is not None, "cond, price cannot be None")
    cond, price, number = _resolve_indicators(kdata, cond, price, number)
    hku_check(len(cond) == len(price), "cond, price, number length not match")
    hku_warn_if(len(cond) <= 0, "cond length <=0")

    xaxis = _tdx_xaxis(cond, kdata)
    items = []
    for i in range(getattr(cond, 'discard', 0), len(cond)):
        if _cond_true(cond[i]) and math.isfinite(price[i]):
            val = number[i] if hasattr(number, '__getitem__') else number
            items.append((xaxis[i], round(price[i], 2), str(val), color))
    chart = Line().add_xaxis(xaxis_data=xaxis).add_yaxis(
        series_name='DRAWNUMBER',
        y_axis=[None] * len(cond),
        is_symbol_show=False,
        label_opts=opts.LabelOpts(is_show=False),
    )
    if items:
        _attach_markpoint(chart, _markpoints_from_labels(items))
    return _finish_tdx(axes, chart, xaxis)


@_chart_html_wrap
def DRAWNUMBER_FIX(cond: Indicator, x: float, y: float, type: int, number,
                   kdata: KData = None, color: str = 'm', new=False, axes=None, *args, **kwargs):
    """Display the number at a fixed position (x, y) relative to the upper left corner."""
    return DRAWTEXT_FIX(cond, x, y, type, str(number), kdata, color, new, axes, *args, **kwargs)


@_chart_html_wrap
def DRAWSL(cond: Indicator, price: Indicator, slope: Union[Indicator, float, int],
           length: Union[Indicator, float, int], direct: int, kdata: KData = None,
           color: str = 'm', new=False, axes=None, *args, **kwargs):
    """Draw slanted lines at the price position when cond is satisfied.

    :param cond (Indicator): the condition indicator
    :param price (Indicator): the price
    :param slope (int|float|Indicator): the slope
    :param length (int|float|Indicator): the length
    :param direct (int): 0 right | 1 left | 2 both directions
    :param kdata (KData, optional): the specified context. Defaults to None.
    :param color (str, optional): the color. Defaults to 'm'.
    :param new (bool, optional): kept for signature compatibility. Defaults to False.
    :param axes: the specified chart. Defaults to None.
    :return: the chart with the slanted lines
    """
    hku_check(cond is not None and price is not None, "cond, price cannot be None")
    hku_check(direct in (0, 1, 2), "direct must be 0,1,2")
    cond, price, slope, length = _resolve_indicators(kdata, cond, price, slope, length)
    hku_check(len(cond) == len(price), "cond, price length not match")
    hku_warn_if(len(cond) <= 0, "cond length <=0")

    n = len(cond)
    slopes = slope if hasattr(slope, '__getitem__') else [slope] * n
    lengths = length if hasattr(length, '__getitem__') else [length] * n
    xaxis = _tdx_xaxis(cond, kdata)
    segments = []
    for i in range(getattr(cond, 'discard', 0), n):
        val = price[i]
        if (not _cond_true(cond[i]) or not math.isfinite(val)
                or not math.isfinite(slopes[i]) or not math.isfinite(lengths[i])):
            continue
        s, ln = slopes[i], lengths[i]
        if s < 10000:
            dx = ln / math.sqrt(1 + s * s)
            dy = dx * s
            if direct == 0:
                segments.append((i, val, i + dx, val + dy))
            elif direct == 1:
                segments.append((i - dx, val - dy, i, val))
            else:
                segments.append((i - dx * 0.5, val - dy * 0.5, i, val))
                segments.append((i, val, i + dx * 0.5, val + dy * 0.5))
        else:
            if direct == 0:
                segments.append((i, val, i, val + ln))
            elif direct == 1:
                segments.append((i, val - ln, i, val))
            else:
                segments.append((i, val - ln * 0.5, i, val + ln * 0.5))

    chart = Line().add_xaxis(xaxis_data=xaxis).add_yaxis(
        series_name='DRAWSL',
        y_axis=[None] * n,
        is_symbol_show=False,
        label_opts=opts.LabelOpts(is_show=False),
    )
    if segments:
        _attach_markline(
            chart,
            _markline_from_segments(
                segments, color, width=kwargs.get('linewidth', 2), line_type=_line_type(kwargs.get('linestyle', '-'))
            ),
        )
    if axes is None:
        chart.add_xaxis(xaxis_data=list(range(n)))
        chart.set_global_opts(
            xaxis_opts=opts.AxisOpts(
                type_='value',
                axislabel_opts=opts.LabelOpts(formatter=JsCode('function(v){return tdxDates[v] || v;}')),
            ),
            yaxis_opts=opts.AxisOpts(is_scale=True),
        )
        chart.add_js_funcs(f'var tdxDates = {json.dumps(xaxis, ensure_ascii=False)};')
        return chart
    return _overlap_chart(axes, chart)


@_chart_html_wrap
def DRAWIMG(cond: Indicator, price: Indicator, img: str, kdata: KData = None,
            new=False, axes=None, *args, **kwargs):
    """Draw the image at the price position when cond is satisfied.

    :param cond (Indicator): the specified condition
    :param price (Indicator): the specified price
    :param img (str): the image file name
    :param kdata (KData, optional): the context. Defaults to None.
    :param new (bool, optional): kept for signature compatibility. Defaults to False.
    :param axes: the specified chart. Defaults to None.
    :return: the chart with the images
    """
    hku_check(cond is not None and price is not None, "cond, price cannot be None")
    cond, price = _resolve_indicators(kdata, cond, price)
    hku_check(len(cond) == len(price), "cond, price length not match")
    hku_warn_if(len(cond) <= 0, "cond length <=0")

    xaxis = _tdx_xaxis(cond, kdata)
    points = [
        [xaxis[i], round(price[i], 2)]
        for i in range(getattr(cond, 'discard', 0), len(cond))
        if _cond_true(cond[i]) and math.isfinite(price[i])
    ]
    uri = _image_data_uri(img)
    render_item = JsCode("""
    function(params, api) {
        var coord = api.coord([api.value(0), api.value(1)]);
        return {
            type: 'image',
            style: {image: %s, x: coord[0] - 10, y: coord[1] - 10, width: 20, height: 20}
        };
    }
    """ % json.dumps(uri))
    chart = _custom_chart(xaxis)
    chart.add(series_name='DRAWIMG', render_item=render_item, data=points, encode={'x': 0, 'y': 1})
    return _finish_tdx(axes, chart, xaxis)


DRAWBMP = DRAWIMG


@_chart_html_wrap
def DRAWICON(cond: Indicator, price: Indicator, type: int, kdata: KData = None,
             new=False, axes=None, *args, **kwargs):
    """Draw the built-in icon at the price position when cond is satisfied.

    SHOWICONS() can be used to display all the built-in icons.
    """
    return DRAWIMG(cond, price, f'{ICON_PATH}/icon/{type}.png', kdata, new, axes, *args, **kwargs)


@_chart_html_wrap
def SHOWICONS():
    """Display all the built-in icons"""
    chart = ChartBase()
    row, col = 5, 10
    pixel = 100
    for i in range(row):
        for j in range(col):
            n = i * col + j + 1
            name = f'{ICON_PATH}/icon/{n}.png'
            if os.path.exists(name):
                _append_graphic(
                    chart,
                    opts.GraphicImage(
                        graphic_item=opts.GraphicItem(position=[j * pixel, i * pixel], z=n),
                        graphic_imagestyle_opts=opts.GraphicImageStyleOpts(
                            image=_image_data_uri(name), width=pixel, height=pixel
                        ),
                    ),
                )
    return chart


@_chart_html_wrap
def DRAWRECTREL(left: int, top: int, right: int, bottom: int, color='m',
                frame=True, fill=True, alpha=0.1, new=False, axes=None, *args, **kwargs):
    """Draw a rectangle at the relative position, with origin (0, 0) at the upper left corner
    of the chart window and coordinates in 1/1000 of the window size.

    :param left (int): the x of the upper left corner
    :param top (int): the y of the upper left corner
    :param right (int): the x of the lower right corner
    :param bottom (int): the y of the lower right corner
    :param color (str, optional): the specified color. Defaults to 'm'.
    :param frame (bool, optional): add the border. Defaults to True.
    :param fill (bool, optional): fill the color. Defaults to True.
    :param alpha (float, optional): the transparency. Defaults to 0.1.
    :param new (bool, optional): kept for signature compatibility. Defaults to False.
    :param axes: the specified chart. Defaults to None.
    :return: the chart with the rectangle
    """
    chart, _ = _ensure_chart(axes, new)
    rect = opts.GraphicRect(
        graphic_item=opts.GraphicItem(left=f'{left / 10}%', top=f'{top / 10}%', z=100),
        graphic_shape_opts=opts.GraphicShapeOpts(
            width=f'{(right - left) / 10}%', height=f'{(bottom - top) / 10}%'
        ),
        graphic_basicstyle_opts=opts.GraphicBasicStyleOpts(
            fill=_rgba(color, alpha) if fill else 'transparent',
            stroke=_color(color) if frame else None,
            line_width=1 if frame else 0,
        ),
    )
    _append_graphic(chart, rect)
    return chart
