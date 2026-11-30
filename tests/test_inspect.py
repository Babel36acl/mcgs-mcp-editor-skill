"""Inspection reports must retain rejected windows, devices, and variable summaries."""
import contextlib
import io
import json
from pathlib import Path
import struct
import sys
import tempfile
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'skills/mcgs-mcp-editor/scripts'))
import mcp_tool
from control_patch import unicode_string
from wnduser_records import pack_record


def window(records):
    header = bytes(12) + unicode_string('MCGS-SET DOCUMENT;VERSION 01.00')
    return header + struct.pack('<I', len(records)) + b''.join(
        pack_record(kind, payload) for kind, payload in records
    ) + bytes(10)


class InspectTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.source = Path(self.temp.name) / 'synthetic.mcp'
        self.source.write_bytes(b'synthetic database fixture')

    def inspect_windows(self, blobs):
        tables = {'WndUser': {'iID': list(range(1, len(blobs) + 1)), 'lbObjects': blobs}}
        with patch.object(mcp_tool, 'snapshot', return_value=tables):
            return mcp_tool.inspect(self.source)

    def test_complete_empty_window_and_unknown_kind_are_readable(self):
        report = self.inspect_windows([window([(0x5008, b'label'), (0x5FFF, b'unknown')]), window([])])
        self.assertTrue(report['complete'])
        self.assertEqual(report['summary'], dict(
            windows_total=2, windows_parsed=2, windows_rejected=0,
            records_in_parsed_windows=2, kind_counts={'0x5008': 1, '0x5fff': 1}))
        self.assertEqual([w['status'] for w in report['windows']], ['parsed', 'parsed'])
        self.assertEqual(report['windows'][1]['records'], [])

    def test_truncated_record_is_rejected_not_counted_as_empty_or_partial(self):
        malformed = bytearray(window([(0x5008, b'one'), (0x5027, b'two')]))
        first_length = 12 + len(unicode_string('MCGS-SET DOCUMENT;VERSION 01.00')) + 4 + 4
        struct.pack_into('<H', malformed, first_length, 65534)
        report = self.inspect_windows([window([(0x5008, b'good')]), bytes(malformed)])
        self.assertFalse(report['complete'])
        self.assertEqual(report['summary'], dict(
            windows_total=2, windows_parsed=1, windows_rejected=1,
            records_in_parsed_windows=1, kind_counts={'0x5008': 1}))
        rejected = report['windows'][1]
        self.assertEqual(rejected['id'], 2)
        self.assertEqual(rejected['status'], 'rejected')
        self.assertEqual(rejected['error_type'], 'ArchiveError')
        self.assertEqual(rejected['error'], 'Truncated record payload')
        self.assertNotIn('records', rejected)

    def test_devices_and_objdata_summary_reported_when_present(self):
        obj_body = b'body' * 5
        obj_blob = b'\x00\x00\x40\x41' + struct.pack('<II', len(obj_body) + 4, 7) + obj_body
        tables = {
            'WndUser': {'iID': [1], 'lbObjects': [window([])]},
            'WndDevice': {
                'iWndDevID': [10],
                'strWndDevName': ['设备0'],
                'lbObjects': [unicode_string('modbusrtuex_str.ui')],
            },
            'System': {'strName': ['ObjData'], 'lbContext': [obj_blob]},
        }
        with patch.object(mcp_tool, 'snapshot', return_value=tables):
            report = mcp_tool.inspect(self.source)
        self.assertEqual(len(report['devices']), 1)
        self.assertEqual(report['devices'][0]['name'], '设备0')
        self.assertEqual(report['devices'][0]['strings'], ['modbusrtuex_str.ui'])
        self.assertEqual(report['variables']['header_count'], 7)

    def test_cli_strict_exit_reports_failure_and_default_preserves_compatibility(self):
        for strict, valid in [(False, False), (True, False), (True, True)]:
            with self.subTest(strict=strict, valid=valid):
                tables = {'WndUser': {'iID': [7], 'lbObjects': [window([]) if valid else b'bad']}}
                argv = ['mcp_tool.py', 'inspect', str(self.source)] + (['--require-complete'] if strict else [])
                output = io.StringIO()
                with patch.object(mcp_tool, 'snapshot', return_value=tables), patch.object(sys, 'argv', argv), contextlib.redirect_stdout(output):
                    if strict and not valid:
                        with self.assertRaises(SystemExit) as stopped:
                            mcp_tool.main()
                        self.assertEqual(stopped.exception.code, 2)
                    else:
                        self.assertIsNone(mcp_tool.main())
                report = json.loads(output.getvalue())
                self.assertEqual(report['complete'], valid)
                self.assertEqual(report['summary']['windows_rejected'], int(not valid))


if __name__ == '__main__':
    unittest.main()
