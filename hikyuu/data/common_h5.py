# coding:utf-8
#
# The MIT License (MIT)
#
# Copyright (c) 2010-2019 fasiondog/hikyuu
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

import datetime
import h5py
import numpy as np

from hikyuu.util import hku_catch
from hikyuu.util.mylog import hku_error, hku_debug

HDF5_COMPRESS_LEVEL = 1
# chunk 按类型与 C++ 插件保持一致：K线/分时 240、分笔 2903、索引 160
HDF5_KDATA_CHUNK_SIZE = 240
HDF5_TRANS_CHUNK_SIZE = 2903
HDF5_INDEX_CHUNK_SIZE = 160
HDF5_WRITE_BUFFER_ROWS = 4096

# HDF5基础K线数据格式（日线、分钟线、5分钟线），对齐布局与 C++ H5Record 一致
H5Record = np.dtype([
    ('datetime', '<u8'),
    ('openPrice', '<u4'),
    ('highPrice', '<u4'),
    ('lowPrice', '<u4'),
    ('closePrice', '<u4'),
    ('transAmount', '<u8'),
    ('transCount', '<u8'),
], align=True)

# HDF5扩展K线索引格式（周线、月线、季线、半年线、年线、15分钟线等）
H5Index = np.dtype([
    ('datetime', '<u8'),
    ('start', '<u8'),
], align=True)

# 分笔数据格式
H5Transaction = np.dtype([
    ('datetime', '<u8'),
    ('price', '<u8'),
    ('vol', '<u8'),
    ('buyorsell', 'u1'),
], align=True)

# 分笔数据按天索引格式
H5TransactionIndex = np.dtype([
    ('datetime', '<u8'),
    ('start', '<u8'),
], align=True)

# 分时线格式
H5MinuteTime = np.dtype([
    ('datetime', '<u8'),
    ('price', '<u8'),
    ('vol', '<u8'),
], align=True)


class _H5RowWriter:
    """行写入器，兼容原 table.row 的字段赋值与 append() 用法"""

    def __init__(self, table):
        self._table = table
        self._row = None

    def __setitem__(self, key, value):
        if self._row is None:
            # 沿用目标数据集原 dtype，兼容追加旧版紧凑布局的表
            self._row = np.zeros(1, dtype=self._table._ds.dtype)
        self._row[key][0] = value

    def append(self):
        row = None if self._row is None else self._row[0]
        self._table._append_row(row)
        self._row = None


class H5Table:
    """h5py 复合数据集轻量封装，支持按行缓冲追加"""

    def __init__(self, group, name):
        self._group = group
        self._name = name
        self._ds = group[name]
        self._buf = None
        self._buf_n = 0
        self._removed = False

    @property
    def nrows(self):
        if self._removed:
            return 0
        return self._ds.shape[0] + self._buf_n

    @property
    def row(self):
        return _H5RowWriter(self)

    @property
    def colnames(self):
        return self._ds.dtype.names

    def _append_row(self, row=None):
        if self._removed:
            return
        if self._buf is None:
            self._buf = np.zeros(HDF5_WRITE_BUFFER_ROWS, dtype=self._ds.dtype)
        if row is not None:
            self._buf[self._buf_n] = row
        self._buf_n += 1
        if self._buf_n >= len(self._buf):
            self._flush_buffer()

    def _flush_buffer(self):
        if self._removed:
            return
        if self._buf_n > 0:
            old_size = self._ds.shape[0]
            new_size = old_size + self._buf_n
            self._ds.resize((new_size,))
            self._ds[old_size:new_size] = self._buf[:self._buf_n]
            self._buf_n = 0
        # 刷写后释放写缓冲，避免多股票顺序导入时累积占用内存
        self._buf = None

    def flush(self):
        if self._removed:
            return
        self._flush_buffer()
        self._ds.flush()

    def remove(self):
        """删除整个数据集（对应原 table.remove()）"""
        self._buf = None
        self._buf_n = 0
        if self._removed:
            return
        if self._name in self._group:
            del self._group[self._name]
        self._ds.id.close()
        self._ds = None
        self._removed = True

    def __len__(self):
        return self.nrows

    def __getitem__(self, item):
        self._flush_buffer()
        return self._ds[item]

    def __iter__(self):
        return self.iterrows()

    def iterrows(self):
        self._flush_buffer()
        if self._removed or self._ds.shape[0] == 0:
            return
        for chunk in self._ds.iter_chunks():
            for row in self._ds[chunk]:
                yield row


def _get_or_create_table(group, tablename, dtype, chunk_size):
    """打开数据集并包装返回，不存在则按统一压缩参数新建"""
    if tablename not in group:
        group.create_dataset(
            tablename, shape=(0,), maxshape=(None,), dtype=dtype,
            chunks=(chunk_size,), compression='gzip',
            compression_opts=HDF5_COMPRESS_LEVEL, shuffle=True
        )
    return H5Table(group, tablename)


# ------------------------------------------------------------------------------
# K线数据
# ------------------------------------------------------------------------------


def open_h5file(dest_dir, market, ktype):
    filename = "{}/{}_{}.h5".format(dest_dir, market.lower(), ktype.lower())
    return h5py.File(filename, "a")


@hku_catch(None, trace=True)
def get_h5table(h5file, market, code):
    group = h5file.require_group("data")
    tablename = market.upper() + code
    return _get_or_create_table(group, tablename, H5Record, HDF5_KDATA_CHUNK_SIZE)


def update_hdf5_extern_data(h5file, tablename, data_type):
    """更新周线、月线、15分钟线等扩展数据索引"""
    def getWeekDate(olddate):
        y = olddate // 100000000
        m = olddate // 1000000 - y * 100
        d = olddate // 10000 - (y * 10000 + m * 100)
        tempdate = datetime.date(y, m, d)
        # python中周一是第0天，周五的第4天
        tempweekdate = tempdate + datetime.timedelta(4 - tempdate.weekday())
        newdate = tempweekdate.year * 100000000 + tempweekdate.month * 1000000 + tempweekdate.day * 10000
        return newdate

    def getMonthDate(olddate):
        y = olddate // 100000000
        m = olddate // 1000000 - y * 100
        import calendar
        _, d = calendar.monthrange(y, m)
        return (y * 100000000 + m * 1000000 + d * 10000)

    def getQuarterDate(olddate):
        quarterDict = {1: 3, 2: 3, 3: 3, 4: 6, 5: 6, 6: 6, 7: 9, 8: 9, 9: 9, 10: 12, 11: 12, 12: 12}
        d_dict = {3: 310000, 6: 300000, 9: 300000, 12: 310000}
        y = olddate // 100000000
        m = olddate // 1000000 - y * 100
        new_m = quarterDict[m]
        return (y * 100000000 + new_m * 1000000 + d_dict[new_m])

    def getHalfyearDate(olddate):
        y = olddate // 100000000
        m = olddate // 1000000 - y * 100
        return y * 100000000 + (6300000 if m < 7 else 12310000)

    def getYearDate(olddate):
        y = olddate // 100000000
        return (y * 100000000 + 12310000)

    def getMin60Date(olddate):
        mint = olddate - olddate // 10000 * 10000
        if mint <= 1030:
            newdate = olddate // 10000 * 10000 + 1030
        elif mint <= 1130:
            newdate = olddate // 10000 * 10000 + 1130
        elif mint <= 1400:
            newdate = olddate // 10000 * 10000 + 1400
        else:
            newdate = olddate // 10000 * 10000 + 1500
        return newdate

    def getHour2Date(olddate):
        mint = olddate - olddate // 10000 * 10000
        if mint <= 1130:
            newdate = olddate // 10000 * 10000 + 1130
        else:
            newdate = olddate // 10000 * 10000 + 1500

        return newdate

    def getMin15Date(olddate):
        mint = olddate - olddate // 10000 * 10000
        if mint <= 945:
            newdate = olddate // 10000 * 10000 + 945
        elif mint <= 1000:
            newdate = olddate // 10000 * 10000 + 1000
        elif mint <= 1015:
            newdate = olddate // 10000 * 10000 + 1015
        elif mint <= 1030:
            newdate = olddate // 10000 * 10000 + 1030
        elif mint <= 1045:
            newdate = olddate // 10000 * 10000 + 1045
        elif mint <= 1100:
            newdate = olddate // 10000 * 10000 + 1100
        elif mint <= 1115:
            newdate = olddate // 10000 * 10000 + 1115
        elif mint <= 1130:
            newdate = olddate // 10000 * 10000 + 1130
        elif mint <= 1315:
            newdate = olddate // 10000 * 10000 + 1315
        elif mint <= 1330:
            newdate = olddate // 10000 * 10000 + 1330
        elif mint <= 1345:
            newdate = olddate // 10000 * 10000 + 1345
        elif mint <= 1400:
            newdate = olddate // 10000 * 10000 + 1400
        elif mint <= 1415:
            newdate = olddate // 10000 * 10000 + 1415
        elif mint <= 1430:
            newdate = olddate // 10000 * 10000 + 1430
        elif mint <= 1445:
            newdate = olddate // 10000 * 10000 + 1445
        else:
            newdate = olddate // 10000 * 10000 + 1500
        return newdate

    def getMin30Date(olddate):
        mint = olddate - olddate // 10000 * 10000
        if mint <= 1000:
            newdate = olddate // 10000 * 10000 + 1000
        elif mint <= 1030:
            newdate = olddate // 10000 * 10000 + 1030
        elif mint <= 1100:
            newdate = olddate // 10000 * 10000 + 1100
        elif mint <= 1130:
            newdate = olddate // 10000 * 10000 + 1130
        elif mint <= 1330:
            newdate = olddate // 10000 * 10000 + 1330
        elif mint <= 1400:
            newdate = olddate // 10000 * 10000 + 1400
        elif mint <= 1430:
            newdate = olddate // 10000 * 10000 + 1430
        else:
            newdate = olddate // 10000 * 10000 + 1500
        return newdate

    def getNewDate(index_type, olddate):
        if index_type == 'week':
            return getWeekDate(olddate)
        elif index_type == 'month':
            return getMonthDate(olddate)
        elif index_type == 'quarter':
            return getQuarterDate(olddate)
        elif index_type == 'halfyear':
            return getHalfyearDate(olddate)
        elif index_type == 'year':
            return getYearDate(olddate)
        elif index_type == 'min15':
            return getMin15Date(olddate)
        elif index_type == 'min30':
            return getMin30Date(olddate)
        elif index_type == 'min60':
            return getMin60Date(olddate)
        elif index_type == 'hour2':
            return getHour2Date(olddate)
        else:
            return None

    if data_type == 'DAY':
        index_list = ('week', 'month', 'quarter', 'halfyear', 'year')
    else:
        index_list = ('min15', 'min30', 'min60', 'hour2')

    groupDict = {}
    for index_type in index_list:
        groupDict[index_type] = h5file.require_group(index_type)

    if 'data' not in h5file or tablename not in h5file['/data']:
        hku_error("/data/{} not found".format(tablename))
        return
    table = h5file['/data'][tablename]

    for index_type in index_list:
        hku_debug("{} update {} index".format(tablename, index_type))
        index_table = _get_or_create_table(
            groupDict[index_type], tablename, H5Index, HDF5_INDEX_CHUNK_SIZE
        )

        total = table.shape[0]
        if 0 == total:
            continue

        index_total = index_table.nrows
        index_row = index_table.row
        if index_total:
            index_last_date = int(index_table[-1]['datetime'])
            last_date = getNewDate(index_type, int(table[-1]['datetime']))
            if index_last_date == last_date:
                continue
            startix = int(index_table[-1]['start'])
            pre_index_date = int(index_table[-1]['datetime'])
        else:
            startix = 0
            date = int(table[0]['datetime'])
            pre_index_date = getNewDate(index_type, date)
            index_row['datetime'] = pre_index_date
            index_row['start'] = 0
            index_row.append()

        index = startix
        for row in table[startix:]:
            date = int(row['datetime'])
            cur_index_date = getNewDate(index_type, date)
            if cur_index_date != pre_index_date:
                index_row['datetime'] = cur_index_date
                index_row['start'] = index
                index_row.append()
                pre_index_date = cur_index_date
            index += 1
        index_table.flush()


# ------------------------------------------------------------------------------
# 分笔数据
# ------------------------------------------------------------------------------


def open_trans_file(dest_dir, market):
    filename = "{}/{}_trans.h5".format(dest_dir, market.lower())
    return h5py.File(filename, "a")


@hku_catch(trace=True)
def get_trans_table(h5file, market, code):
    group = h5file.require_group("data")
    tablename = market.upper() + code
    return _get_or_create_table(group, tablename, H5Transaction, HDF5_TRANS_CHUNK_SIZE)


def update_hdf5_trans_index(h5file, tablename):
    """更新分笔数据按日索引"""
    hku_debug("{} update trans index".format(tablename))
    if 'data' not in h5file or tablename not in h5file['/data']:
        return
    table = h5file['/data'][tablename]

    total = table.shape[0]
    if 0 == total:
        return

    group = h5file.require_group('index')
    index_table = _get_or_create_table(
        group, tablename, H5Index, HDF5_INDEX_CHUNK_SIZE
    )

    index_total = index_table.nrows
    index_row = index_table.row
    if index_total:
        index_last_date = int(index_table[-1]['datetime'])
        last_date = int(table[-1]['datetime'] // 1000000 * 10000)
        if index_last_date == last_date:
            return
        startix = int(index_table[-1]['start'])
        pre_index_date = index_last_date
    else:
        startix = 0
        date = int(table[0]['datetime'] // 1000000 * 10000)
        pre_index_date = date
        index_row['datetime'] = pre_index_date
        index_row['start'] = 0
        index_row.append()

    index = startix
    for row in table[startix:]:
        date = int(row['datetime'] // 1000000 * 10000)
        cur_index_date = date
        if cur_index_date != pre_index_date:
            index_row['datetime'] = cur_index_date
            index_row['start'] = index
            index_row.append()
            pre_index_date = cur_index_date
        index += 1
    index_table.flush()


# ------------------------------------------------------------------------------
# 分时数据
# ------------------------------------------------------------------------------


def open_time_file(dest_dir, market):
    filename = "{}/{}_time.h5".format(dest_dir, market.lower())
    return h5py.File(filename, "a")


@hku_catch(None, trace=True)
def get_time_table(h5file, market, code):
    group = h5file.require_group("data")
    tablename = market.upper() + code
    return _get_or_create_table(group, tablename, H5MinuteTime, HDF5_KDATA_CHUNK_SIZE)
