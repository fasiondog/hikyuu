# -*- coding: utf-8 -*-
# cp936

"""tkinter 控件适配层：提供与原 Qt 控件一致的最小方法集，便于复用窗口逻辑。"""

import calendar
import datetime
import tkinter as tk
import webbrowser
from tkinter import ttk


class _Signal:
    def __init__(self):
        self._slots = []

    def connect(self, slot):
        self._slots.append(slot)

    def emit(self, *args):
        for slot in list(self._slots):
            slot(*args)


class _WidgetBase:
    def setEnabled(self, enabled):
        self.configure(state='normal' if enabled else 'disabled')

    def isEnabled(self):
        return str(self.cget('state')) != 'disabled'


class CheckBox(_WidgetBase, ttk.Checkbutton):
    def __init__(self, master, text='', **kw):
        self._var = tk.BooleanVar(master=master, value=False)
        super().__init__(master, text=text, variable=self._var, command=self._on_click, **kw)
        self.clicked = _Signal()

    def _on_click(self):
        self.clicked.emit()

    def isChecked(self):
        return bool(self._var.get())

    def setChecked(self, checked):
        self._var.set(bool(checked))

    def text(self):
        return self.cget('text')

    def setText(self, text):
        self.configure(text=text)


class RadioButton(_WidgetBase, ttk.Radiobutton):
    def __init__(self, master, variable, value, text='', **kw):
        super().__init__(master, text=text, variable=variable, value=value, command=self._on_click, **kw)
        self._var = variable
        self._value = value
        self.clicked = _Signal()

    def _on_click(self):
        self.clicked.emit()

    def isChecked(self):
        return str(self._var.get()) == str(self._value)

    def setChecked(self, checked):
        if checked:
            self._var.set(self._value)
        elif self.isChecked():
            self._var.set('')

    def text(self):
        return self.cget('text')

    def setText(self, text):
        self.configure(text=text)


class LineEdit(_WidgetBase, ttk.Entry):
    def text(self):
        return self.get()

    def setText(self, text):
        self.delete(0, 'end')
        self.insert(0, str(text))


class SpinBox(_WidgetBase, ttk.Spinbox):
    def __init__(self, master, minimum=0, maximum=100, value=0, **kw):
        self._var = tk.IntVar(master=master, value=value)
        kw.setdefault('width', 8)
        super().__init__(master, from_=minimum, to=maximum, textvariable=self._var, **kw)

    def value(self):
        try:
            return int(self._var.get())
        except Exception:
            return 0

    def setValue(self, value):
        self._var.set(int(value))


class ComboBox(_WidgetBase, ttk.Combobox):
    def __init__(self, master, values=None, **kw):
        values = list(values or [])
        super().__init__(master, values=values, state='readonly', **kw)
        self._data = [None] * len(values)
        self._blocked = False
        self.currentIndexChanged = _Signal()
        self.bind('<<ComboboxSelected>>', self._on_selected)

    def _on_selected(self, _event=None):
        if not self._blocked:
            self.currentIndexChanged.emit(self.current())

    def setEnabled(self, enabled):
        self.configure(state='readonly' if enabled else 'disabled')

    def setItemData(self, index, data):
        self._data[index] = data

    def itemData(self, index):
        return self._data[index] if 0 <= index < len(self._data) else None

    def currentData(self):
        return self.itemData(self.current())

    def setCurrentIndex(self, index):
        self.current(index)
        if not self._blocked:
            self.currentIndexChanged.emit(index)

    def currentIndex(self):
        return self.current()

    def currentText(self):
        return self.get()

    def blockSignals(self, blocked):
        self._blocked = bool(blocked)


class ProgressBar(ttk.Progressbar):
    def __init__(self, master, **kw):
        super().__init__(master, maximum=100, value=0, **kw)

    def setValue(self, value):
        self['value'] = value

    def value(self):
        return self['value']


class Label(_WidgetBase, ttk.Label):
    def __init__(self, master, text='', **kw):
        super().__init__(master, text=text, **kw)
        self._photo = None

    def text(self):
        return self.cget('text')

    def setText(self, text):
        self.configure(text=text)

    def setPixmap(self, photo):
        self._photo = photo
        self.configure(image=photo, text='')

    def setWordWrap(self, enabled):
        if not enabled:
            self.configure(wraplength=0)
            return
        # 保留构造时显式设置的 wraplength，缺省时才用固定宽度
        current = int(self.cget('wraplength') or 0)
        self.configure(wraplength=current if current > 0 else 420)

    def setOpenExternalLinks(self, enabled):
        pass


class PushButton(_WidgetBase, ttk.Button):
    def __init__(self, master, text='', **kw):
        super().__init__(master, text=text, command=self._on_click, **kw)
        self.clicked = _Signal()

    def _on_click(self):
        self.clicked.emit()

    def text(self):
        return self.cget('text')

    def setText(self, text):
        self.configure(text=text)


class TextEdit(ttk.Frame):
    def __init__(self, master, read_only=True, height=8, **kw):
        super().__init__(master)
        self._read_only = read_only
        self._max_blocks = 0
        self._text = tk.Text(self, height=height, wrap='word', undo=False, **kw)
        self._scroll = ttk.Scrollbar(self, orient='vertical', command=self._text.yview)
        self._text.configure(yscrollcommand=self._scroll.set)
        self._text.grid(row=0, column=0, sticky='nsew')
        self._scroll.grid(row=0, column=1, sticky='ns')
        self.rowconfigure(0, weight=1)
        self.columnconfigure(0, weight=1)
        self._text.tag_configure('debug', foreground='#2e8b57')
        self._text.tag_configure('warning', foreground='#0000ff')
        self._text.tag_configure('error', foreground='#ff0000')
        self._text.tag_configure('critical', foreground='#ffffff', background='#ff0000')
        if read_only:
            self._text.configure(state='disabled')

    def _insert(self, text, tag=None):
        text = str(text)
        if not text.endswith('\n'):
            text += '\n'
        self._text.configure(state='normal')
        if tag:
            self._text.insert('end', text, (tag,))
        else:
            self._text.insert('end', text)
        if self._max_blocks > 0:
            lines = int(self._text.index('end-1c').split('.')[0])
            if lines > self._max_blocks:
                self._text.delete('1.0', '%d.0' % (lines - self._max_blocks + 1))
        self._text.see('end')
        if self._read_only:
            self._text.configure(state='disabled')

    def append(self, text, tag=None):
        self._insert(text, tag)

    def append_colored(self, text):
        tag = None
        if '[DEBUG]' in text:
            tag = 'debug'
        elif '[WARNING]' in text:
            tag = 'warning'
        elif '[ERROR]' in text:
            tag = 'error'
        elif '[CRITICAL]' in text:
            tag = 'critical'
        self._insert(text, tag)

    def clear(self):
        self._text.configure(state='normal')
        self._text.delete('1.0', 'end')
        if self._read_only:
            self._text.configure(state='disabled')

    def text(self):
        return self._text.get('1.0', 'end-1c')

    def setText(self, text):
        self.clear()
        self._insert(text)

    def setMaximumBlockCount(self, count):
        self._max_blocks = count


class RichTextLabel(ttk.Frame):
    def __init__(self, master, height=7, **kw):
        background = kw.pop('background', None)
        super().__init__(master)
        self._text = tk.Text(self, height=height, wrap='word', state='disabled', borderwidth=0,
                             highlightthickness=0, cursor='arrow', **kw)
        if background:
            self._text.configure(background=background)
        self._scroll = ttk.Scrollbar(self, orient='vertical', command=self._text.yview)
        self._text.configure(yscrollcommand=self._scroll.set)
        self._text.grid(row=0, column=0, sticky='nsew')
        self._scroll.grid(row=0, column=1, sticky='ns')
        self.rowconfigure(0, weight=1)
        self.columnconfigure(0, weight=1)
        self._link_seq = 0
        self._text.tag_configure('bold', font=self._bold_font())
        self._text.tag_configure('link', foreground='#3586ff', underline=True)

    @staticmethod
    def _bold_font():
        import tkinter.font as tkfont
        font = tkfont.nametofont('TkDefaultFont').copy()
        font.configure(weight='bold')
        return font

    def set_rich_text(self, segments):
        self._text.configure(state='normal')
        self._text.delete('1.0', 'end')
        for segment in segments:
            text = segment[0]
            style = segment[1] if len(segment) > 1 else 'normal'
            url = segment[2] if len(segment) > 2 else None
            if style == 'link' and url:
                self._link_seq += 1
                tag = 'link_%d' % self._link_seq
                self._text.tag_configure(tag, foreground='#3586ff', underline=True)
                self._text.tag_bind(tag, '<Button-1>', lambda e, u=url: webbrowser.open(u))
                self._text.tag_bind(tag, '<Enter>', lambda e: self._text.configure(cursor='hand2'))
                self._text.tag_bind(tag, '<Leave>', lambda e: self._text.configure(cursor='arrow'))
                self._text.insert('end', text, ('link', tag))
            elif style == 'bold':
                self._text.insert('end', text, ('bold',))
            else:
                self._text.insert('end', text)
        self._text.configure(state='disabled')

    def setText(self, text):
        self.set_rich_text([(text, 'normal')])

    def setHtml(self, text):
        self.set_rich_text([(text, 'normal')])

    def setOpenExternalLinks(self, enabled):
        pass

    def setEnabled(self, enabled):
        pass

    def setWordWrap(self, enabled):
        pass


class DateEdit(ttk.Frame):
    def __init__(self, master, **kw):
        super().__init__(master)
        self._var = tk.StringVar(master=master)
        self._entry = ttk.Entry(self, textvariable=self._var, width=12)
        self._button = ttk.Button(self, text='v', width=2, command=self._open_calendar)
        self._entry.grid(row=0, column=0, sticky='ew')
        self._button.grid(row=0, column=1)
        self.columnconfigure(0, weight=1)
        self._minimum = None
        self._popup = None

    def setDate(self, date):
        self._var.set(date.strftime('%Y-%m-%d'))

    def date(self):
        try:
            return datetime.datetime.strptime(self._var.get().strip(), '%Y-%m-%d').date()
        except Exception:
            return self._minimum or datetime.date.today()

    def setMinimumDate(self, date):
        self._minimum = date
        if self.date() < date:
            self.setDate(date)

    def setEnabled(self, enabled):
        state = 'normal' if enabled else 'disabled'
        self._entry.configure(state=state)
        self._button.configure(state=state)

    def _open_calendar(self):
        if self._popup is not None and self._popup.winfo_exists():
            self._popup.lift()
            return
        self._popup = _CalendarPopup(self, self.date(), self._on_pick)

    def _on_pick(self, date):
        if self._minimum is not None and date < self._minimum:
            return
        self.setDate(date)
        if self._popup is not None:
            self._popup.destroy()
            self._popup = None


class _CalendarPopup(tk.Toplevel):
    def __init__(self, master, current, on_pick):
        super().__init__(master)
        self.overrideredirect(True)
        self._on_pick = on_pick
        self._year = current.year
        self._month = current.month
        body = ttk.Frame(self, padding=4)
        body.pack()
        header = ttk.Frame(body)
        header.pack(fill='x')
        ttk.Button(header, text='<', width=2, command=self._prev).pack(side='left')
        self._title = ttk.Label(header, anchor='center')
        self._title.pack(side='left', expand=True)
        ttk.Button(header, text='>', width=2, command=self._next).pack(side='right')
        self._grid = ttk.Frame(body)
        self._grid.pack()
        self._render()
        self.geometry('+%d+%d' % (master.winfo_rootx(), master.winfo_rooty() + master.winfo_height()))
        self.bind('<FocusOut>', self._on_focus_out)
        self.focus_set()

    def _on_focus_out(self, _event):
        self.after(1, self._destroy_if_unfocused)

    def _destroy_if_unfocused(self):
        widget = self.focus_get()
        while widget is not None:
            if widget == self:
                return
            widget = getattr(widget, 'master', None)
        self.destroy()

    def _prev(self):
        if self._month == 1:
            self._year -= 1
            self._month = 12
        else:
            self._month -= 1
        self._render()

    def _next(self):
        if self._month == 12:
            self._year += 1
            self._month = 1
        else:
            self._month += 1
        self._render()

    def _render(self):
        for widget in self._grid.winfo_children():
            widget.destroy()
        self._title.configure(text='%04d-%02d' % (self._year, self._month))
        for index, name in enumerate(('Mo', 'Tu', 'We', 'Th', 'Fr', 'Sa', 'Su')):
            ttk.Label(self._grid, text=name, width=3, anchor='center').grid(row=0, column=index)
        for row, week in enumerate(calendar.monthcalendar(self._year, self._month), start=1):
            for column, day in enumerate(week):
                if day == 0:
                    continue
                ttk.Button(self._grid, text=str(day), width=3,
                           command=lambda d=day: self._pick(d)).grid(row=row, column=column)

    def _pick(self, day):
        self._on_pick(datetime.date(self._year, self._month, day))


class TimeEdit(ttk.Frame):
    def __init__(self, master, **kw):
        super().__init__(master)
        now = datetime.datetime.now()
        self._hour = tk.StringVar(master=master, value='%02d' % now.hour)
        self._minute = tk.StringVar(master=master, value='%02d' % now.minute)
        self._hs = ttk.Spinbox(self, from_=0, to=23, width=3, textvariable=self._hour, format='%02.0f')
        self._ms = ttk.Spinbox(self, from_=0, to=59, width=3, textvariable=self._minute, format='%02.0f')
        self._hs.grid(row=0, column=0)
        ttk.Label(self, text=':').grid(row=0, column=1)
        self._ms.grid(row=0, column=2)

    def setTime(self, time):
        self._hour.set('%02d' % time.hour)
        self._minute.set('%02d' % time.minute)

    def time(self):
        try:
            return datetime.time(int(self._hour.get()), int(self._minute.get()))
        except Exception:
            return datetime.time(0, 0)

    def toString(self):
        return self.time().strftime('%H:%M:%S')

    def setEnabled(self, enabled):
        state = 'normal' if enabled else 'disabled'
        self._hs.configure(state=state)
        self._ms.configure(state=state)


class ScrollArea(ttk.Frame):
    """竖向滚动容器：内容放入 body，超出可视高度时显示滚动条，支持鼠标滚轮。"""

    def __init__(self, master, **kw):
        super().__init__(master, **kw)
        background = ttk.Style().lookup('TFrame', 'background') or master.winfo_toplevel().cget('background')
        self._canvas = tk.Canvas(self, highlightthickness=0, borderwidth=0, background=background,
                                 yscrollincrement=20)
        self._scroll = ttk.Scrollbar(self, orient='vertical', command=self._canvas.yview)
        self._canvas.configure(yscrollcommand=self._scroll.set)
        self._canvas.grid(row=0, column=0, sticky='nsew')
        self._scroll.grid(row=0, column=1, sticky='ns')
        self.rowconfigure(0, weight=1)
        self.columnconfigure(0, weight=1)
        self.body = ttk.Frame(self._canvas)
        self._window = self._canvas.create_window((0, 0), window=self.body, anchor='nw')
        self.body.bind('<Configure>', self._sync)
        self._canvas.bind('<Configure>', self._sync)
        self._scrollbar_visible = True
        self._canvas.bind_all('<MouseWheel>', self._on_mouse_wheel, add='+')
        self._canvas.bind_all('<Button-4>', self._on_mouse_wheel, add='+')
        self._canvas.bind_all('<Button-5>', self._on_mouse_wheel, add='+')

    def _sync(self, _event=None):
        width = max(self._canvas.winfo_width(), self.body.winfo_reqwidth())
        self._canvas.itemconfigure(self._window, width=width)
        self._canvas.configure(scrollregion=self._canvas.bbox('all'))
        need = self.body.winfo_reqheight() > self._canvas.winfo_height()
        if need != self._scrollbar_visible:
            self._scrollbar_visible = need
            if need:
                self._scroll.grid()
            else:
                self._scroll.grid_remove()

    def _on_mouse_wheel(self, event):
        # 仅滚动鼠标所在的滚动区域，避免影响其他可滚动控件
        widget = self.winfo_containing(self.winfo_pointerx(), self.winfo_pointery())
        while widget is not None and widget != self:
            widget = getattr(widget, 'master', None)
        if widget is None:
            return
        if event.num == 4:
            step = -1
        elif event.num == 5:
            step = 1
        else:
            step = -3 if event.delta > 0 else 3
        self._canvas.yview_scroll(step, 'units')


class TabWidget(ttk.Notebook):
    def addTab(self, frame, title):
        self.add(frame, text=title)

    def setTabText(self, index, text):
        self.tab(index, text=text)

    def indexOf(self, frame):
        return self.index(frame)

    def setCurrentIndex(self, index):
        self.select(index)

    def currentIndex(self):
        return self.index('current')


class GroupBox(ttk.LabelFrame):
    def setTitle(self, title):
        self.configure(text=title)


class Line(ttk.Separator):
    def __init__(self, master, **kw):
        super().__init__(master, orient='horizontal', **kw)
