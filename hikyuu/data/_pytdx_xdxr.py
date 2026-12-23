"""Validate XDXR ownership before pytdx drops the security identifiers."""
import struct
import time
from contextlib import suppress

from pytdx.parser.get_xdxr_info import GetXdXrInfo


# One security per request. Each record repeats the market and six-byte code
# before a reserved byte, date, category and 16 bytes of category-specific data.
_HEADER = struct.Struct('<HB6sH')
_RECORD = struct.Struct('<B6s22x')


class _CheckedXdXrInfo(GetXdXrInfo):
    def setParams(self, market, code):
        if isinstance(code, str):
            code = code.encode('ascii')
        if len(code) != 6:
            raise ValueError('Invalid XDXR security code')
        self._security = (market, code)
        super().setParams(market, code)

    def parseResponse(self, body):
        if body == b'\x00\x00':
            return []
        if len(body) < _HEADER.size:
            raise ValueError('Incomplete XDXR header')
        securities, market, code, count = _HEADER.unpack_from(body)
        if securities != 1 or (market, code) != self._security:
            raise ValueError(f'Unexpected XDXR header: {securities} securities, {market}/{code!r}')
        if len(body) != _HEADER.size + count * _RECORD.size:
            raise ValueError(f'Invalid XDXR length for {count} records')
        records = memoryview(body)[_HEADER.size:]
        for index, security in enumerate(_RECORD.iter_unpack(records)):
            if security != self._security:
                raise ValueError(f'Unexpected security in XDXR record {index}: {security!r}')
        return super().parseResponse(body)


def get_xdxr_info(api, market, code):
    """Abort the import on a bad reply instead of reusing a potentially out-of-sync socket."""
    # TdxHq_API.get_xdxr_info normally converts transport errors to None.
    # Use its parser directly so a timeout cannot be mistaken for an empty reply.
    try:
        command = _CheckedXdXrInfo(api.client, lock=api.lock)
        command.setParams(market, code)
        api.last_ack_time = time.time()
        return command.call_api()
    except Exception as exc:
        api.last_transaction_failed = True
        with suppress(Exception):
            api.disconnect()
        raise RuntimeError(f'XDXR request failed for {market}/{code}: {exc}') from exc
