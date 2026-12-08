"""Strict CDrawEdit (kind 0x5025) payload decoder.

Field order and widths come from the decompiled write paths of the host
editor (FUN_007df590 base block, FUN_0077a5b0 scalar block, FUN_0077b220
sub-object); every primitive maps to a writer recorded by a native store
trace.  The decoder is deliberately strict: a payload must consume exactly
to its last byte, and any structural surprise raises DecodeError carrying
the offset at which decoding stopped.

Only the members needed for field-level edits are named; everything else is
still decoded (so byte extents stay exact) under its structural name.

Unverified: the semantics of ``m_baStream``'s inner dwords, of
``m_dwNameId`` (read as a variable table index), of ``sub.m_dw04`` and of
``sub.m_dw10``.  Those four are copied from a single native before/after
pair; see references/format.md.
"""
import struct

HDR = bytes.fromhex('0100ffff00000900') + b'CDrawEdit'
HDR_LEN = len(HDR)

# Inner dwords inside m_baStream that a native rebind rewrites, keyed by
# variable type code: (inner offset, preimage as i32, postimage as i32).
# Parser-internal offsets relative to the m_baStream member itself, so the
# caller never hardcodes a payload offset.  Type 1 comes from the 12-07
# sample (#41), type 2 from the 12-08 sample (#40); they differ.
STREAM_BINDING = {
    1: ((26, -1, 0), (50, 2, 0)),
    2: ((46, 1, 0), (50, 2, -1)),
}


class DecodeError(ValueError):
    pass


class Reader:
    def __init__(self, data, base=0):
        self.d = data
        self.o = 0
        self.base = base
        self.fields = []

    # ---- primitives -------------------------------------------------
    def _emit(self, name, off, n, typ, value):
        self.fields.append({'member': name,
                            'offset': off + self.base,
                            'width': n,
                            'type': typ,
                            'value': value})

    def _need(self, n, what):
        if n < 0 or self.o + n > len(self.d):
            raise DecodeError('%s overrun at %d: need %d have %d'
                              % (what, self.o, n, len(self.d) - self.o))

    def u8(self, name):
        self._need(1, name)
        o = self.o
        v = self.d[o]
        self.o += 1
        self._emit(name, o, 1, 'u8', v)
        return v

    def u16(self, name):
        self._need(2, name)
        o = self.o
        v = struct.unpack_from('<H', self.d, o)[0]
        self.o += 2
        self._emit(name, o, 2, 'u16', v)
        return v

    def u32(self, name):
        self._need(4, name)
        o = self.o
        v = struct.unpack_from('<I', self.d, o)[0]
        self.o += 4
        self._emit(name, o, 4, 'u32', v)
        return v

    def f32(self, name):
        self._need(4, name)
        o = self.o
        v = struct.unpack_from('<f', self.d, o)[0]
        self.o += 4
        self._emit(name, o, 4, 'f32', v)
        return v

    def peek_u32(self):
        if self.o + 4 > len(self.d):
            return None
        return struct.unpack_from('<I', self.d, self.o)[0]

    def blob(self, n, name, typ='blob'):
        self._need(n, name)
        o = self.o
        b = self.d[o:o + n]
        self.o += n
        self._emit(name, o, n, typ, b.hex())
        return b

    def zeros(self, n, name):
        o = self.o
        b = self.blob(n, name, 'pad')
        if any(b):
            raise DecodeError('%s not zero at %d: %s' % (name, o, b.hex()))
        return b

    # ---- MFC CString, bUnicode = TRUE --------------------------------
    def string(self, name):
        o = self.o
        self._need(3, name)
        if self.d[o] != 0xFF or self.d[o + 1] != 0xFE or self.d[o + 2] != 0xFF:
            raise DecodeError('CString marker %s != fffffe at %d'
                              % (self.d[o:o + 3].hex(), o))
        p = o + 3
        n = self.d[p]
        p += 1
        if n == 0xFF:
            n = struct.unpack_from('<H', self.d, p)[0]
            p += 2
            if n == 0xFFFF:
                n = struct.unpack_from('<I', self.d, p)[0]
                p += 4
        need = n * 2
        if p + need > len(self.d):
            raise DecodeError('CString body overrun at %d: n=%d need %d have %d'
                              % (o, n, need, len(self.d) - p))
        raw = self.d[p:p + need]
        p += need
        try:
            txt = raw.decode('utf-16le')
        except UnicodeDecodeError as exc:
            raise DecodeError('CString not decodable at %d: %s' % (o, exc))
        self.o = p
        self._emit(name, o, p - o, 'CString', txt)
        return txt

    # ---- CArchive::ReadCount / WriteCount ----------------------------
    def count(self, name):
        self._need(2, name)
        o = self.o
        n = struct.unpack_from('<H', self.d, o)[0]
        self.o += 2
        if n == 0xFFFF:
            n = struct.unpack_from('<I', self.d, self.o)[0]
            self.o += 4
        self._emit(name, o, self.o - o, 'count', n)
        return n


class Decoded:
    """Decode result: ordered field list plus member-name lookup."""

    def __init__(self, reader):
        self.data = reader.d
        self.consumed = reader.o
        self.fields = reader.fields
        self.by_member = {}
        for f in self.fields:
            if f['member'] in self.by_member:
                raise DecodeError('duplicate member %r; use fields[]' % f['member'])
            self.by_member[f['member']] = f

    def field(self, member):
        try:
            return self.by_member[member]
        except KeyError:
            raise DecodeError('no member %r in this payload' % member) from None

    def at(self, member):
        f = self.field(member)
        return f['offset'], f['width'], f['value']

    def shape(self):
        """(member, width, value) in serialization order, offsets excluded."""
        return [(f['member'], f['width'], f['value']) for f in self.fields]


def decode_payload(d, base=0):
    r = Reader(d, base)

    # ================= FUN_007df590 : base block =====================
    r.f32('m_fZoom')
    r.u32('m_dwFlags')
    r.u32('m_dwMember')
    if r.u32('const0') != 0:
        raise DecodeError('const0 != 0 at %d' % (r.o - 4))
    r.u32('m_dwDC')
    r.string('m_strText')
    r.blob(16, 'm_rcBounds', 'RECT')
    r.u16('m_w68')
    r.blob(16, 'm_blk6c')
    r.u16('m_w7c')
    r.blob(12, 'm_blk90')
    r.count('m_obArray')
    r.u16('m_wB0')
    r.u16('m_w60')
    r.string('m_strCaption')
    n = r.count('m_baStream.len')
    r.blob(n, 'm_baStream')

    # ================= FUN_0077a5b0 : scalar block ===================
    nb = r.count('m_obArrayB')
    r.blob(nb, 'm_obArrayB.m_data')
    for t in ('e4', 'e8', 'ec', 'f0'):
        r.u32('m_dw%s' % t.upper())
    flags = r.u32('m_dwFlags2')
    r.u32('m_dwNameId')
    r.u32('m_dwType')
    r.string('m_strName')
    if flags & 4:
        r.string('m_strMin')
    else:
        r.f32('m_fMin')
    if flags & 2:
        r.string('m_strMax')
    else:
        r.f32('m_fMax')
    r.u32('m_dw17c')
    r.u32('m_dw180')
    r.string('m_strUnit')
    r.u32('m_dw138')
    r.u32('m_dw13c')

    # ---- cell array: vcall this+0xf4 -> FUN_009f93e0 ----------------
    r.u8('cells.m_bDirty')
    cn = r.u32('cells.m_n')
    for i in range(cn):
        r.u32('cells[%d].m_i0' % i)
        for s in range(1, 6):
            r.u32('cells[%d].m_i%d' % (i, s))
        r.blob(8, 'cells[%d].m_b8' % i)
        r.string('cells[%d].m_strFont' % i)

    r.u32('m_dw184')
    r.u32('m_dw188')
    r.u32('m_dw18c')
    r.string('m_str190')
    r.u32('m_dw198')
    r.u32('m_dw19c')

    # ================= FUN_0077b220 : sub-object =====================
    for slot in (0, 2, 5, 1, 9):
        r.u32('sub.m_dw%02x' % (slot * 4))
    r.string('sub.m_str1c')

    r.u32('sub.m_dw18')
    r.u32('sub.m_dw30')
    r.u32('sub.m_dw0c')
    r.u32('sub.m_dw10')
    r.u32('sub.m_dw28')
    r.string('sub.m_str2c')
    r.u32('sub.m_dw3c')

    # Trailing tagged union after FUN_0077b220's fixed block:
    #   0x10 -> COwnerBitmap record, 0x80 -> CString token record,
    #   absent -> CSpaceHolder directly.
    tag = r.peek_u32()
    if tag == 0x80:
        r.u32('sub.m_dwTokTag')
        r.string('sub.m_strTok')
    elif tag == 0x10:
        r.u32('pic.m_dwTag')
        r.u32('pic.m_dwWidth')
        r.u32('pic.m_dwHeight')
        fsz = r.u32('pic.m_dwTotal')
        r.blob(14, 'pic.m_bmFileHdr')
        r.blob(40, 'pic.m_bmInfoHdr')
        if r.blob(4, 'pic.m_dwMagic') != b'VECT':
            raise DecodeError('pic magic != VECT at %d' % (r.o - 4))
        inner = r.u32('pic.m_dwInnerLen')
        r.u32('pic.m_dwX')
        r.u32('pic.m_dwY')
        r.blob(inner, 'pic.m_payload')
        pad = (fsz - 0x36) - inner - 16
        if pad < 0:
            raise DecodeError('bitmap pad negative at %d: fsz=%d inner=%d'
                              % (r.o, fsz, inner))
        r.zeros(pad, 'pic.m_pad')

    # ---- CSpaceHolder (CByteArray) ----------------------------------
    n = r.count('holder.m_n')
    r.blob(n, 'holder.m_data')

    if r.o != len(d):
        raise DecodeError('%d undecoded bytes at %d' % (len(d) - r.o, r.o))
    return Decoded(r)


def decode_stream(stream, base=18):
    if not stream.startswith(HDR):
        raise DecodeError('missing CObList(1)+CDrawEdit class header')
    return decode_payload(stream[HDR_LEN:], base=base)
