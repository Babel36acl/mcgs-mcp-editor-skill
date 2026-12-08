"""Evidence-profile edits with exact preimages and explicit nested count repair."""
import hashlib
import math
import struct
import cdrawedit
from mfc_archive import read_string, ArchiveError


def digest(data):
    return hashlib.sha256(data).hexdigest()


def unicode_string(text):
    encoded = text.encode('utf-16le')
    units = len(encoded)//2
    if units >= 65535:
        raise ArchiveError('String exceeds supported length')
    count = bytes([units]) if units < 255 else b'\xff'+struct.pack('<H',units)
    return b'\xff\xfe\xff'+count+encoded


# Native before/after pairs, one per variable type code, from two host
# rebinds of an empty 0x5025 input: type 1 from 12-07 (#41), type 2 from
# 12-08 (#40).  The unbound preimage is the same in both; the postimage
# differs.  The 0x76-class flag bytes are untouched (the host sets 0x0004
# there on any selection, not on binding).  Fields marked UNVERIFIED in
# cdrawedit.py are copied verbatim from these samples.
BIND_EMPTY_PREIMAGE = {
    'm_dwNameId': 0xFFFFFFFF,
    'm_dwType': 0,
    'm_strName': '',
    'sub.m_dw04': 0xFFFFFFFF,
    'sub.m_dw0c': 1,
    'sub.m_dw10': 2,
}
BIND_EMPTY_POSTIMAGE = {
    1: {'sub.m_dw04': 0, 'sub.m_dw0c': 1, 'sub.m_dw10': 0},
    2: {'sub.m_dw04': 0xFFFFFFFF, 'sub.m_dw0c': 0, 'sub.m_dw10': 0xFFFFFFFF},
}


def _member_values(decoded):
    return {f['member']: f['value'] for f in decoded.fields}


def bind_empty_payload(payload, edit):
    """Bind an unbound 0x5025 numeric input to an existing variable.

    The postimage depends on the variable type code: type 1 and type 2 come
    from two different native before/after pairs.  Any other type is refused,
    since no sample shows what the host writes there.

    The preimage is checked member by member; nothing is written unless every
    check passes, and the result is re-decoded and diffed against the expected
    postimage before it is returned.
    """
    value_id = edit.get('value_id')
    value_type = edit.get('value_type')
    value_name = edit.get('value_name')
    if type(value_id) is not int or not 0 < value_id < 2**31:
        raise ArchiveError('value_id must be a positive int32 variable ID')
    if type(value_type) is not int or not 0 <= value_type < 2**32:
        raise ArchiveError('value_type must be an unsigned 32-bit type code')
    if value_type not in BIND_EMPTY_POSTIMAGE:
        raise ArchiveError('value_type %d has no native binding sample; '
                           'only type 1 and type 2 are supported' % value_type)
    if not isinstance(value_name, str) or not value_name:
        raise ArchiveError('value_name must be a non-empty string')
    stream_rules = cdrawedit.STREAM_BINDING[value_type]
    try:
        before = cdrawedit.decode_payload(payload)
    except cdrawedit.DecodeError as exc:
        raise ArchiveError('0x5025 strict decode failed: %s' % exc) from exc
    vals = _member_values(before)
    for member, expected in BIND_EMPTY_PREIMAGE.items():
        if member not in vals:
            raise ArchiveError('%s is absent from this 0x5025 layout' % member)
        if vals[member] != expected:
            raise ArchiveError('%s preimage is not the unbound value' % member)
    stream_off, stream_width, _ = before.at('m_baStream')
    if stream_width < 54:
        raise ArchiveError('m_baStream too short for the unbound preimage')
    for inner, expected, _new in stream_rules:
        actual = struct.unpack_from('<i', payload, stream_off+inner)[0]
        if actual != expected:
            raise ArchiveError('m_baStream+%d preimage is not %d' % (inner, expected))
    name_off, name_width, _ = before.at('m_strName')
    tail = BIND_EMPTY_POSTIMAGE[value_type]
    postimage = {
        'm_dwNameId': value_id,
        'm_dwType': value_type,
        'm_strName': value_name,
        'sub.m_dw04': tail['sub.m_dw04'],
        'sub.m_dw0c': tail['sub.m_dw0c'],
        'sub.m_dw10': tail['sub.m_dw10'],
    }
    replacements = []
    for member in ('sub.m_dw04', 'sub.m_dw0c', 'sub.m_dw10', 'm_dwType', 'm_dwNameId'):
        off, width, _ = before.at(member)
        replacements.append((off, off+width, struct.pack('<I', postimage[member])))
    replacements.append((name_off, name_off+name_width, unicode_string(value_name)))
    for inner, _expected, new in stream_rules:
        off = stream_off+inner
        replacements.append((off, off+4, struct.pack('<i', new)))
    result = payload
    for start, stop, new in sorted(replacements, reverse=True):
        result = result[:start]+new+result[stop:]
    try:
        after = cdrawedit.decode_payload(result)
    except cdrawedit.DecodeError as exc:
        raise ArchiveError('patched 0x5025 failed strict re-decode: %s' % exc) from exc
    after_vals = _member_values(after)
    for member, expected in postimage.items():
        if after_vals.get(member) != expected:
            raise ArchiveError('postimage mismatch on %s' % member)
    for inner, _expected, new in stream_rules:
        actual = struct.unpack_from('<i', result, stream_off+inner)[0]
        if actual != new:
            raise ArchiveError('m_baStream+%d postimage is not %d' % (inner, new))
    if after.at('m_strName')[1] != len(unicode_string(value_name)):
        raise ArchiveError('m_strName width does not match the new name')
    changed = set(postimage)|{'m_baStream'}
    for f in before.fields:
        if f['member'] in changed:
            continue
        g = after.by_member.get(f['member'])
        if g is None or (g['width'], g['value']) != (f['width'], f['value']):
            raise ArchiveError('member %s changed unexpectedly' % f['member'])
    return result


def patch_payload(payload, profile):
    if digest(payload) != profile['sha256'].lower():
        raise ArchiveError('Control payload differs from the inspected profile')
    edits = profile['edits']
    if any(e['type'] == 'input_bind_empty' for e in edits):
        if len(edits) != 1 or profile.get('nested_counts'):
            raise ArchiveError('input_bind_empty cannot be combined with other edits')
        return bind_empty_payload(payload, edits[0])
    replacements = []
    for edit in profile['edits']:
        offset = edit['offset']
        if type(offset) is not int or not 0 <= offset < len(payload):
            raise ArchiveError('Invalid edit offset')
        kind = edit['type']
        if kind in ('string','input_binding'):
            old = read_string(payload, offset)
            if old['text'] != edit['expected']:
                raise ArchiveError('Unexpected string preimage')
            end, new = old['end'], unicode_string(edit['value'])
            if kind == 'input_binding':
                at = edit['id_offset']
                old_id, new_id = edit['expected_id'], edit['value_id']
                if type(at) is not int or not 0 <= at <= len(payload)-4:
                    raise ArchiveError('Invalid binding ID offset')
                if any(type(n) is not int or not 0 < n < 2**31 for n in (old_id,new_id)):
                    raise ArchiveError('Binding IDs must be positive int32 values')
                if struct.unpack_from('<I',payload,at)[0] != old_id:
                    raise ArchiveError('Unexpected old binding ID')
                replacements.append((at,at+4,struct.pack('<I',new_id)))
        elif kind in ('rectangle', 'input_range'):
            fmt = '<4i' if kind == 'rectangle' else '<2f'
            end = offset+struct.calcsize(fmt)
            new = struct.pack(fmt, *edit['value'])
            if payload[offset:end] != struct.pack(fmt, *edit['expected']):
                raise ArchiveError('Unexpected numeric preimage')
            values = struct.unpack(fmt, new)
            if kind == 'rectangle' and not (values[0]<values[2] and values[1]<values[3]):
                raise ArchiveError('Rectangle must have positive width and height')
            if kind == 'input_range' and not (all(math.isfinite(x) for x in values) and values[1]<=values[0]):
                raise ArchiveError('Input range order is [maximum, minimum]')
        elif kind == 'horizontal_move':
            from shape_geometry import horizontal_coordinates
            if len(profile['edits']) != 1 or profile.get('nested_counts'):
                raise ArchiveError('Verified horizontal move cannot be combined with other edits')
            try:
                control_kind = int(str(profile['kind']), 0)
            except (KeyError, TypeError, ValueError) as exc:
                raise ArchiveError('Horizontal move requires the control kind in the profile') from exc
            end, new = offset+16, horizontal_coordinates(control_kind, payload, edit)
        elif kind == 'event':
            old = read_string(payload, offset)
            if old['text'] != edit['expected']:
                raise ArchiveError('Unexpected event source')
            if old['end']+2 > len(payload):
                raise ArchiveError('Missing compiled array')
            size = struct.unpack_from('<H',payload,old['end'])[0]
            end = old['end']+2+size
            if size == 65535 or end>len(payload):
                raise ArchiveError('Unsupported compiled array extent')
            if digest(payload[old['end']+2:end]) != edit['expected_code_sha256'].lower():
                raise ArchiveError('Unexpected old compiled array')
            # CLI resolves this from script_tool output, keeping source and code together.
            program = edit['program']
            code = bytes.fromhex(program['code_hex'])
            if not 13 <= len(code) <= 4096 or code[:12] != bytes(12) or code[-1] != 1:
                raise ArchiveError('Unsupported generated program format')
            new = unicode_string(program['source'])+struct.pack('<H',len(code))+code
        else:
            raise ArchiveError('Unsupported edit type: '+kind)
        replacements.append((offset,end,new))
    replacements.sort()
    for i,(start,end,_) in enumerate(replacements):
        if end>len(payload) or (i and start<replacements[i-1][1]):
            raise ArchiveError('Overlapping or out-of-bounds edits')
    seen = set()
    counts = []
    for field in profile.get('nested_counts',[]):
        at, count = field['offset'], field['expected']
        if type(at) is not int or at in seen or not 0 <= at <= len(payload)-2:
            raise ArchiveError('Invalid nested count position')
        seen.add(at)
        if type(count) is not int or not 0 <= count < 65535 or struct.unpack_from('<H',payload,at)[0] != count:
            raise ArchiveError('Nested u16 count differs from the inspected profile')
        end = at+2+count
        if end>len(payload):
            raise ArchiveError('Nested array extends beyond control')
        delta = 0
        for start,stop,new in replacements:
            if start<at+2 and stop>at:
                raise ArchiveError('Edit overlaps nested length field')
            if start<end and stop>at+2:
                if start<at+2 or stop>end:
                    raise ArchiveError('Edit crosses a nested boundary')
                delta += len(new)-(stop-start)
        if not 0 <= count+delta < 65535:
            raise ArchiveError('Nested array exceeds supported size')
        counts.append((at,at+2,struct.pack('<H',count+delta)))
    result = payload
    for start,end,new in sorted(replacements+counts, reverse=True):
        result = result[:start]+new+result[end:]
    return result
