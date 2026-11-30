"""Synthetic tests for ModbusRTU_串口 7.101 GBK device channel CSV tools."""
import json
from pathlib import Path
import sys
import tempfile
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'skills/mcgs-mcp-editor/scripts'))
import channel_csv_tool


FRESH_SEED = '\r\n'.join([
    '组态设备名称:设备0',
    r'驱动库文件路径:d:\mcgspro\program\drivers\通用设备\modbus\modbusrtu\modbusrtuex_str.ui',
    '驱动构件名称:ModbusRTU_串口',
    '驱动构件版本:7.101',
    '通道号,变量名,变量类型,通道名称,读写类型,寄存器名称,数据类型,寄存器地址,地址偏移,通道采集频次,通道处理',
    '0,,INTEGER,只读10001,只读,[1区]输入继电器,NULL,1,,1,',
    '1,,INTEGER,只读10002,只读,[1区]输入继电器,NULL,2,,1,',
]) + '\r\n'


class ChannelCsvTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.dir = Path(self.temp.name)
        self.seed = self.dir / 'seed.csv'
        self.seed.write_bytes(FRESH_SEED.encode('gbk'))

    def test_inspect_fresh_seed_reports_default_1x_and_poll_blocks(self):
        report = channel_csv_tool.inspect_csv(self.seed, require_7101=True)
        self.assertEqual(report['channel_count'], 2)
        self.assertEqual(report['areas'], {'1区': 2})
        self.assertEqual(report['default_1x_channels'], ['0', '1'])
        self.assertEqual(report['unbound_channels'], ['0', '1'])
        self.assertEqual(report['address_overlaps'], [])
        self.assertEqual(report['poll_blocks']['1区']['block_count'], 1)
        self.assertEqual(report['poll_blocks']['1区']['blocks'][0]['count'], 2)
        self.assertTrue(any('FC02' in note for note in report['area_notes']))

    def test_generate_and_verify_from_fresh_1x_seed(self):
        spec = self.dir / 'spec.json'
        spec.write_text(json.dumps([
            {'variable': 'ST_VER', 'pdu': 0, 'access': 'ro'},
            {'variable': 'P010_SET', 'address': 11, 'access': 'rw'},
            {'variable': 'ST_TOTAL', 'address': 20, 'access': 'ro', 'width': 2},
        ]), encoding='utf-8')
        out = self.dir / 'import.csv'
        res = channel_csv_tool.generate_csv(self.seed, spec, out)
        self.assertEqual(res['status'], 'PASS')
        self.assertEqual(res['channels'], 3)
        raw = out.read_bytes()
        self.assertFalse(raw.startswith(b'\xef\xbb\xbf'))
        lines = raw.decode('gbk').splitlines()
        self.assertEqual(lines[0], '组态设备名称:设备0')
        self.assertEqual(lines[5], '0,ST_VER,SINGLE,只读4WUB0001,只读,[4区]输出寄存器,16位 无符号二进制,1,,1,')
        self.assertEqual(lines[6], '1,P010_SET,SINGLE,读写4WUB0011,读写,[4区]输出寄存器,16位 无符号二进制,11,,1,')
        self.assertEqual(lines[7], '2,ST_TOTAL,SINGLE,只读4DUB0020,只读,[4区]输出寄存器,32位 无符号二进制,20,,1,')

    def test_multi_area_unicode_and_write_only_coils(self):
        spec = self.dir / 'multi.json'
        spec.write_text(json.dumps([
            {'area': '0区', 'variable': '测试0区10', 'address': 10, 'access': '只读'},
            {'area': '0区', 'variable': 'CmdReset', 'address': 33, 'access': '只写'},
            {'area': '1区', 'variable': '测试BIT152', 'address': 152, 'access': '只读'},
            {'area': '3区', 'variable': 'AnalogIn1', 'address': 1, 'access': '只读', 'type': 'WB'},
            {'area': '4区', 'variable': '测试D110', 'address': 110, 'access': '只读', 'type': 'DUB'},
            {'area': '4区', 'variable': '温度设定', 'address': 120, 'access': '读写', 'type': 'DF'},
        ], ensure_ascii=False), encoding='utf-8')
        out = self.dir / 'multi_import.csv'
        res = channel_csv_tool.generate_csv(self.seed, spec, out, filter_holding=False)
        self.assertEqual(res['status'], 'PASS')
        self.assertEqual(res['channels'], 6)
        self.assertEqual(res['areas'], {'0区': 2, '1区': 1, '3区': 1, '4区': 2})

        lines = out.read_bytes().decode('gbk').splitlines()
        self.assertEqual(lines[5], '0,测试0区10,INTEGER,只读00010,只读,[0区]输出继电器,NULL,10,,1,')
        self.assertEqual(lines[6], '1,CmdReset,INTEGER,只写00033,只写,[0区]输出继电器,NULL,33,,1,')
        self.assertEqual(lines[7], '2,测试BIT152,INTEGER,只读10152,只读,[1区]输入继电器,NULL,152,,1,')
        self.assertEqual(lines[8], '3,AnalogIn1,SINGLE,只读3WB0001,只读,[3区]输入寄存器,16位 有符号二进制,1,,1,')
        self.assertEqual(lines[9], '4,测试D110,SINGLE,只读4DUB0110,只读,[4区]输出寄存器,32位 无符号二进制,110,,1,')
        self.assertEqual(lines[10], '5,温度设定,SINGLE,读写4DF0120,读写,[4区]输出寄存器,32位 浮点数,120,,1,')

        insp = channel_csv_tool.inspect_csv(out, require_7101=True)
        self.assertEqual(insp['poll_blocks']['0区']['polled_channels'], 1)
        self.assertEqual(insp['poll_blocks']['0区']['write_only_channels'], 1)
        self.assertEqual(insp['poll_blocks']['4区']['block_count'], 2)
        self.assertEqual(insp['poll_blocks']['4区']['total_span'], 4)

    def test_gbk_csv_spec_and_area_filter_and_readonly_area_rejection(self):
        gbk_csv = self.dir / 'spec_gbk.csv'
        gbk_csv.write_bytes('\r\n'.join([
            '空间,MCGS候选地址,变量名,组态权限,数据类型,地址偏移',
            '4区,1,版本号,只读,WUB,通讯地址偏移',
            '0区,33,复位命令,只写,,',
        ]).encode('gbk'))
        out = self.dir / 'filtered.csv'
        res = channel_csv_tool.generate_csv(
            self.seed, gbk_csv, out, filter_holding=False, allowed_areas=['4'],
        )
        self.assertEqual(res['channels'], 1)
        lines = out.read_bytes().decode('gbk').splitlines()
        self.assertEqual(lines[5], '0,版本号,SINGLE,只读4WUB0001,只读,[4区]输出寄存器,16位 无符号二进制,1,通讯地址偏移,1,')

        bad_ro = self.dir / 'bad_ro.json'
        bad_ro.write_text(json.dumps([
            {'area': '1区', 'variable': 'DI_1', 'address': 1, 'access': '读写'},
        ]), encoding='utf-8')
        with self.assertRaises(ValueError):
            channel_csv_tool.load_spec(bad_ro, filter_holding=False)

    def test_overlap_detection_accounts_for_32bit_db_and_dub_and_separates_areas(self):
        csv_text = '\r\n'.join([
            '组态设备名称:设备0',
            r'驱动库文件路径:d:\mcgspro\program\drivers\通用设备\modbus\modbusrtu\modbusrtuex_str.ui',
            '驱动构件名称:ModbusRTU_串口',
            '驱动构件版本:7.101',
            '通道号,变量名,变量类型,通道名称,读写类型,寄存器名称,数据类型,寄存器地址,地址偏移,通道采集频次,通道处理',
            '0,VAR_A,SINGLE,只读4DB0034,只读,[4区]输出寄存器,32位 有符号二进制,34,,1,',
            '1,VAR_B,SINGLE,读写4WUB0035,读写,[4区]输出寄存器,16位 无符号二进制,35,,1,',
            '2,COIL_34,INTEGER,只写00034,只写,[0区]输出继电器,NULL,34,,1,',
        ]) + '\r\n'
        p = self.dir / 'overlap.csv'
        p.write_bytes(csv_text.encode('gbk'))
        report = channel_csv_tool.inspect_csv(p, require_7101=True)
        self.assertEqual(len(report['address_overlaps']), 1)
        self.assertEqual(report['address_overlaps'][0]['area'], '4区')
        self.assertEqual(report['address_overlaps'][0]['address'], 35)

        spec = self.dir / 'bad_spec.json'
        spec.write_text(json.dumps([
            {'variable': 'VAR_A', 'address': 34, 'access': 'ro', 'type': 'DB'},
            {'variable': 'VAR_B', 'address': 35, 'access': 'rw', 'type': 'WUB'},
        ]), encoding='utf-8')
        with self.assertRaises(ValueError):
            channel_csv_tool.load_spec(spec)

    def test_verify_rejects_leftover_1x_or_mismatched_metadata(self):
        spec = self.dir / 'spec.json'
        spec.write_text(json.dumps([{'variable': 'ST_VER', 'pdu': 0, 'access': 'ro'}]), encoding='utf-8')
        out = self.dir / 'import.csv'
        channel_csv_tool.generate_csv(self.seed, spec, out)
        other_seed = self.dir / 'other.csv'
        other_seed.write_bytes(FRESH_SEED.replace('设备0', '设备1').encode('gbk'))
        with self.assertRaises(ValueError):
            channel_csv_tool.verify_csv(out, spec, seed_path=other_seed)
        with self.assertRaises(ValueError):
            channel_csv_tool.verify_csv(self.seed, spec)


if __name__ == '__main__':
    unittest.main()
