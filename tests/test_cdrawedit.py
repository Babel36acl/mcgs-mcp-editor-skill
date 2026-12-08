"""Strict CDrawEdit decoder and the empty-binding edit type.

Samples are local forensic captures and are never committed: point
MCGS_5025_SAMPLES at a JSON list of {win, rec, len, hex} records, and
MCGS_5025_BINS at a directory holding mcp_base_41.bin / mcp_import_41.bin.
Tests skip when the files are absent.
"""
import json
import os
import struct
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'skills/mcgs-mcp-editor/scripts'))

import cdrawedit
from control_patch import bind_empty_payload, digest, patch_payload
from mfc_archive import ArchiveError

DEFAULT_SAMPLES = Path('C:/Users/A1165/Documents/works/MCGS/analysis/'
                       'rea-mcpio-20261207/round5/samples/samples_5025.json')
SAMPLES = Path(os.environ.get('MCGS_5025_SAMPLES', DEFAULT_SAMPLES))
BINS = Path(os.environ.get('MCGS_5025_BINS', SAMPLES.parent.parent / 'work'))
BASE_41 = BINS / 'mcp_base_41.bin'
IMPORT_41 = BINS / 'mcp_import_41.bin'

# Second native pair (type 2): host_1408 holds the unbound #40, host_1539 the
# same project after the host bound 液压B时间 (ID 245, type 2) and saved.
DEFAULT_TYPE2_DIR = Path('C:/Users/A1165/Documents/works/交接/hmi-audit-2026-12-05/'
                         'step-bind21/evidence')
TYPE2_DIR = Path(os.environ.get('MCGS_5025_TYPE2_DIR', DEFAULT_TYPE2_DIR))
TYPE2_PRE = TYPE2_DIR / 'host_1408_b86f9021.MCP'
TYPE2_POST = TYPE2_DIR / 'host_1539_fe690700.MCP'
WINDOW = 3
RECORD = 40
# The host also sets 0x0004 in the @76 flag word on any selection, so that bit
# is not part of the binding transform and the tool intentionally leaves it.
SELECTION_BIT_OFFSET = 76
SELECTION_BIT = 0x0004

# The single native binding sample: 12 = 冲刀B时间, type code 1.
NATIVE_EDIT = {'type': 'input_bind_empty', 'value_id': 12, 'value_type': 1,
               'value_name': '冲刀B时间'}


def samples():
    if not SAMPLES.exists():
        raise unittest.SkipTest('0x5025 sample corpus not present: %s' % SAMPLES)
    return json.loads(SAMPLES.read_text(encoding='utf-8'))


def profile_for(payload, edit):
    return dict(sha256=digest(payload), edits=[edit])


def record_payload(path, window_id, record_index):
    """Read one control payload out of a local .MCP capture (never committed)."""
    from access_parser import AccessParser
    from wnduser_records import parse_window
    table = AccessParser(str(path)).parse_table('WndUser')
    row = list(table['iID']).index(window_id)
    blob = bytes(table['lbObjects'][row])
    return parse_window(blob)['records'][record_index]['payload']


class StrictDecodeTests(unittest.TestCase):
    def test_every_sample_decodes_to_exactly_its_last_byte(self):
        corpus = samples()
        self.assertGreater(len(corpus), 0)
        for case in corpus:
            raw = bytes.fromhex(case['hex'])
            with self.subTest(win=case.get('win'), rec=case.get('rec')):
                self.assertEqual(len(raw), case['len'])
                decoded = cdrawedit.decode_payload(raw)
                self.assertEqual(decoded.consumed, len(raw))

    def test_trailing_byte_is_rejected_with_offset(self):
        case = samples()[0]
        raw = bytes.fromhex(case['hex'])
        with self.assertRaises(cdrawedit.DecodeError) as caught:
            cdrawedit.decode_payload(raw + b'\x00')
        self.assertIn('undecoded', str(caught.exception))

    def test_member_lookup_returns_offset_width_value(self):
        case = samples()[0]
        decoded = cdrawedit.decode_payload(bytes.fromhex(case['hex']))
        for member in ('m_dwNameId', 'm_dwType', 'm_strName', 'sub.m_dw04', 'sub.m_dw10'):
            offset, width, value = decoded.at(member)
            self.assertTrue(0 <= offset < len(decoded.data))
            self.assertGreater(width, 0)
            if width == 4 and member != 'm_strName':
                self.assertEqual(struct.unpack_from('<I', decoded.data, offset)[0],
                                 value & 0xFFFFFFFF)
        with self.assertRaises(cdrawedit.DecodeError):
            decoded.at('m_no_such_member')


class BindEmptyTests(unittest.TestCase):
    def setUp(self):
        if not (BASE_41.exists() and IMPORT_41.exists()):
            raise unittest.SkipTest('native binding pair not present: %s' % BINS)
        self.base = BASE_41.read_bytes()
        self.host = IMPORT_41.read_bytes()

    def test_native_pair_is_byte_exact(self):
        self.assertEqual(len(self.base), 375)
        result = patch_payload(self.base, profile_for(self.base, dict(NATIVE_EDIT)))
        self.assertEqual(len(result), len(self.host))
        self.assertEqual(result, self.host)
        self.assertEqual(digest(result), digest(self.host))

    def test_postimage_members_match_host_sample(self):
        result = patch_payload(self.base, profile_for(self.base, dict(NATIVE_EDIT)))
        before = cdrawedit.decode_payload(self.base)
        after = cdrawedit.decode_payload(result)
        self.assertEqual(after.at('m_dwNameId')[2], 12)
        self.assertEqual(after.at('m_dwType')[2], 1)
        self.assertEqual(after.at('m_strName')[2], '冲刀B时间')
        self.assertEqual(after.at('sub.m_dw04')[2], 0)
        self.assertEqual(after.at('sub.m_dw10')[2], 0)
        # 0x76-class flag and every other member keep their bytes.
        self.assertEqual(before.at('m_w60')[2], after.at('m_w60')[2])
        for field in before.fields:
            if field['member'] in ('m_baStream', 'm_dwNameId', 'm_dwType',
                                   'm_strName', 'sub.m_dw04', 'sub.m_dw10'):
                continue
            self.assertEqual(after.by_member[field['member']]['value'], field['value'])

    def test_wrong_name_id_preimage_is_rejected(self):
        broken = bytearray(self.base)
        offset, _, _ = cdrawedit.decode_payload(self.base).at('m_dwNameId')
        struct.pack_into('<I', broken, offset, 7)
        with self.assertRaises(ArchiveError):
            patch_payload(bytes(broken), profile_for(bytes(broken), dict(NATIVE_EDIT)))

    def test_wrong_type_preimage_is_rejected(self):
        broken = bytearray(self.base)
        offset, _, _ = cdrawedit.decode_payload(self.base).at('m_dwType')
        struct.pack_into('<I', broken, offset, 3)
        with self.assertRaises(ArchiveError):
            patch_payload(bytes(broken), profile_for(bytes(broken), dict(NATIVE_EDIT)))

    def test_already_bound_payload_is_rejected(self):
        with self.assertRaises(ArchiveError):
            patch_payload(self.host, profile_for(self.host, dict(NATIVE_EDIT)))

    def test_nonempty_name_or_stream_preimage_is_rejected(self):
        broken = bytearray(self.base)
        decoded = cdrawedit.decode_payload(self.base)
        stream_off, _, _ = decoded.at('m_baStream')
        struct.pack_into('<i', broken, stream_off + 26, 0)
        with self.assertRaises(ArchiveError):
            patch_payload(bytes(broken), profile_for(bytes(broken), dict(NATIVE_EDIT)))

    def test_profile_fields_are_validated(self):
        for bad in ({'value_id': 0}, {'value_id': 0xFFFFFFFF}, {'value_id': 1.5},
                    {'value_type': -1}, {'value_type': None}, {'value_name': ''},
                    {'value_name': None}):
            edit = dict(NATIVE_EDIT)
            edit.update(bad)
            with self.subTest(bad=bad), self.assertRaises(ArchiveError):
                patch_payload(self.base, profile_for(self.base, edit))

    def test_cannot_combine_with_other_edits(self):
        profile = profile_for(self.base, dict(NATIVE_EDIT))
        profile['edits'].append(dict(type='string', offset=0, expected='x', value='y'))
        with self.assertRaises(ArchiveError):
            patch_payload(self.base, profile)
        profile = profile_for(self.base, dict(NATIVE_EDIT))
        profile['nested_counts'] = [dict(offset=0, expected=0)]
        with self.assertRaises(ArchiveError):
            patch_payload(self.base, profile)

    def test_stale_payload_hash_is_rejected(self):
        profile = profile_for(self.base, dict(NATIVE_EDIT))
        profile['sha256'] = '0' * 64
        with self.assertRaises(ArchiveError):
            patch_payload(self.base, profile)

    def test_bind_empty_is_idempotent_only_through_the_same_preimage(self):
        once = patch_payload(self.base, profile_for(self.base, dict(NATIVE_EDIT)))
        again = patch_payload(self.base, profile_for(self.base, dict(NATIVE_EDIT)))
        self.assertEqual(once, again)
        with self.assertRaises(ArchiveError):
            bind_empty_payload(once, dict(NATIVE_EDIT))


class BindEmptyType2Tests(unittest.TestCase):
    """The type-2 host sample (#40 液压B时间) is a different postimage."""

    TYPE2_EDIT = {'type': 'input_bind_empty', 'value_id': 245, 'value_type': 2,
                  'value_name': '液压B时间'}

    def setUp(self):
        if not (TYPE2_PRE.exists() and TYPE2_POST.exists()):
            raise unittest.SkipTest('type-2 native pair not present: %s' % TYPE2_DIR)
        try:
            import access_parser  # noqa: F401
        except ImportError:
            raise unittest.SkipTest('access-parser not installed')
        self.pre = record_payload(TYPE2_PRE, WINDOW, RECORD)
        self.host = record_payload(TYPE2_POST, WINDOW, RECORD)

    def test_unbound_preimage_and_host_postimage(self):
        self.assertEqual(len(self.pre), 375)
        self.assertEqual(len(self.host), 385)
        before = cdrawedit.decode_payload(self.pre)
        after = cdrawedit.decode_payload(self.host)
        self.assertEqual(before.at('m_dwNameId')[2], 0xFFFFFFFF)
        self.assertEqual(before.at('m_strName')[2], '')
        self.assertEqual(after.at('m_dwNameId')[2], 245)
        self.assertEqual(after.at('m_dwType')[2], 2)
        self.assertEqual(after.at('m_strName')[2], '液压B时间')

    def test_native_pair_is_byte_exact_except_selection_bit(self):
        result = patch_payload(self.pre, profile_for(self.pre, dict(self.TYPE2_EDIT)))
        self.assertEqual(len(result), len(self.host))
        differing = [i for i in range(len(result)) if result[i] != self.host[i]]
        self.assertEqual(differing, [SELECTION_BIT_OFFSET])
        pre_flag = struct.unpack_from('<H', self.pre, SELECTION_BIT_OFFSET)[0]
        host_flag = struct.unpack_from('<H', self.host, SELECTION_BIT_OFFSET)[0]
        tool_flag = struct.unpack_from('<H', result, SELECTION_BIT_OFFSET)[0]
        self.assertEqual(tool_flag, pre_flag)
        self.assertEqual(tool_flag ^ host_flag, SELECTION_BIT)

    def test_postimage_members_match_host_sample(self):
        result = patch_payload(self.pre, profile_for(self.pre, dict(self.TYPE2_EDIT)))
        after = cdrawedit.decode_payload(result)
        self.assertEqual(after.at('m_dwNameId')[2], 245)
        self.assertEqual(after.at('m_dwType')[2], 2)
        self.assertEqual(after.at('m_strName')[2], '液压B时间')
        self.assertEqual(after.at('sub.m_dw04')[2], 0xFFFFFFFF)
        self.assertEqual(after.at('sub.m_dw0c')[2], 0)
        self.assertEqual(after.at('sub.m_dw10')[2], 0xFFFFFFFF)
        host = cdrawedit.decode_payload(self.host)
        for member in ('sub.m_dw04', 'sub.m_dw0c', 'sub.m_dw10'):
            self.assertEqual(after.at(member)[2], host.at(member)[2])

    def test_type_choice_only_changes_the_postimage(self):
        # The unbound preimage does not encode the variable type, so the same
        # payload can be bound as either; only the postimage differs, and the
        # tool must follow the requested type rather than a fixed layout.
        type1 = patch_payload(self.pre, profile_for(self.pre, dict(
            self.TYPE2_EDIT, value_id=12, value_type=1, value_name='冲刀B时间')))
        type2 = patch_payload(self.pre, profile_for(self.pre, dict(self.TYPE2_EDIT)))
        after1 = cdrawedit.decode_payload(type1)
        after2 = cdrawedit.decode_payload(type2)
        self.assertEqual(after1.at('sub.m_dw0c')[2], 1)
        self.assertEqual(after1.at('sub.m_dw10')[2], 0)
        self.assertEqual(after2.at('sub.m_dw0c')[2], 0)
        self.assertEqual(after2.at('sub.m_dw10')[2], 0xFFFFFFFF)
        self.assertNotEqual(type1, type2)

    def test_unsampled_type_is_rejected(self):
        for value_type in (0, 3, 4, 0xFFFFFFFF):
            edit = dict(self.TYPE2_EDIT)
            edit['value_type'] = value_type
            with self.subTest(value_type=value_type), self.assertRaises(ArchiveError):
                patch_payload(self.pre, profile_for(self.pre, edit))


class BindEmptyKindGateTests(unittest.TestCase):
    def test_only_input_kind(self):
        from kind_registry import check_patchable
        check_patchable(0x5025, [dict(NATIVE_EDIT)])
        for kind in (0x5008, 0x5027, 0x503C):
            with self.subTest(kind=hex(kind)), self.assertRaises(ValueError):
                check_patchable(kind, [dict(NATIVE_EDIT)])


if __name__ == '__main__':
    unittest.main()
