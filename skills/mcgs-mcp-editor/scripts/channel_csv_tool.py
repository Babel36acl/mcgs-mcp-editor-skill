"""Inspect, generate, and verify McgsPro ModbusRTU (7.101) device channel GBK CSVs."""
import argparse
import csv
import io
import json
from pathlib import Path
import re

HEADER = [
    '通道号', '变量名', '变量类型', '通道名称', '读写类型',
    '寄存器名称', '数据类型', '寄存器地址', '地址偏移', '通道采集频次', '通道处理',
]

META_PATTERNS = (
    r'组态设备名称:.+',
    r'驱动库文件路径:.*[\\/]modbusrtuex_str\.ui',
    r'驱动构件名称:ModbusRTU(_串口)?',
    r'驱动构件版本:7\.101',
)

ACCESS_MAP = {
    'ro': '只读',
    '只读': '只读',
    'read': '只读',
    'rw': '读写',
    '读写': '读写',
    'readwrite': '读写',
}

HOLDING_AREA_RE = re.compile(r'\[4区\](输出|保持)寄存器')
WUB_TYPE_RE = re.compile(r'16位\s*无符号(二进制|整数)')
DUB_TYPE_RE = re.compile(r'32位\s*无符号(二进制|整数)')

WIDTH_32_HINTS = ('32位', '双字', '浮点', 'DUB', 'DIB', 'DF')


def _register_width(row):
    dtype = (row.get('数据类型') or '').strip()
    cname = (row.get('通道名称') or '').strip()
    if any(hint in dtype for hint in WIDTH_32_HINTS) or any(t in cname for t in ('4DUB', '4DIB', '4DF', '3DUB', '3DIB', '3DF')):
        return 2
    return 1


def _area_key(reg_name):
    match = re.match(r'^\[(\d+区)\]', (reg_name or '').strip())
    return match.group(1) if match else (reg_name or '').strip()


def read_channel_csv(path, require_7101=True):
    raw = path.read_bytes()
    if raw.startswith(b'\xef\xbb\xbf'):
        raise ValueError('Device channel CSV must be GBK without UTF-8 BOM')
    bare_lf = b'\n' in raw.replace(b'\r\n', b'')
    try:
        text = raw.decode('gbk')
    except UnicodeDecodeError as exc:
        raise ValueError(f'Failed to decode CSV as GBK: {exc}') from exc
    lines = text.splitlines()
    if len(lines) < 5:
        raise ValueError('Expected 4 metadata lines and 1 header line')
    metadata = lines[:4]
    if require_7101 and not all(re.fullmatch(p, s, re.I) for p, s in zip(META_PATTERNS, metadata)):
        raise ValueError('Metadata does not match native ModbusRTU_串口 7.101 export')
    reader = csv.DictReader(lines[4:])
    if reader.fieldnames != HEADER:
        raise ValueError(f'Unexpected CSV header: {reader.fieldnames}')
    rows = list(reader)
    if any(None in row or None in row.values() for row in rows):
        raise ValueError('Malformed row column count in CSV')
    return metadata, rows, dict(crlf=b'\r\n' in raw, bare_lf=bare_lf, bytes=len(raw))


def inspect_csv(path, require_7101=False):
    metadata, rows, encoding_info = read_channel_csv(path, require_7101=require_7101)
    by_area = {}
    occupied = {}
    overlaps = []
    seen_vars = {}
    dup_vars = []
    seen_names = set()
    dup_names = []
    unbound = []
    non_empty_offsets = []
    default_di_rows = []
    seq_ok = True

    for expected_idx, row in enumerate(rows):
        ch_num = row['通道号']
        if ch_num != str(expected_idx):
            seq_ok = False
        area = _area_key(row['寄存器名称'])
        by_area[area] = by_area.get(area, 0) + 1
        var = row['变量名']
        cname = row['通道名称']
        if not var:
            unbound.append(ch_num)
        else:
            if var in seen_vars:
                dup_vars.append(var)
            seen_vars[var] = ch_num
        if cname in seen_names:
            dup_names.append(cname)
        seen_names.add(cname)
        if row['地址偏移']:
            non_empty_offsets.append(dict(channel=ch_num, offset=row['地址偏移']))
        if area == '1区' and not var and re.fullmatch(r'只读1000[1-8]', cname):
            default_di_rows.append(ch_num)
        try:
            addr = int(row['寄存器地址'])
        except ValueError:
            addr = None
        if addr is not None:
            width = _register_width(row)
            for slot in range(addr, addr + width):
                key = (area, slot)
                if key in occupied:
                    overlaps.append(dict(
                        area=area, address=slot,
                        first=occupied[key], second=dict(channel=ch_num, variable=var, name=cname),
                    ))
                else:
                    occupied[key] = dict(channel=ch_num, variable=var, name=cname)

    return dict(
        path=str(path),
        metadata=metadata,
        encoding=encoding_info,
        channel_count=len(rows),
        areas=by_area,
        channel_numbers_sequential=seq_ok,
        unbound_channels=unbound,
        default_1x_channels=default_di_rows,
        duplicate_variables=sorted(set(dup_vars)),
        duplicate_channel_names=sorted(set(dup_names)),
        non_empty_offsets=non_empty_offsets,
        address_overlaps=overlaps,
    )


def _normalize_access(raw):
    key = (raw or '').strip().lower()
    if key not in ACCESS_MAP:
        raise ValueError(f'Unsupported access value: {raw!r}')
    return ACCESS_MAP[key]


def load_spec(spec_path, filter_holding=True):
    raw = spec_path.read_bytes()
    if spec_path.suffix.lower() == '.json':
        data = json.loads(raw.decode('utf-8-sig'))
        if isinstance(data, dict):
            data = data.get('channels') or data.get('points') or []
        items = data
    else:
        text = raw.decode('utf-8-sig')
        items = list(csv.DictReader(io.StringIO(text)))

    result = {}
    occupied = {}
    for row in items:
        if filter_holding and '导入MCGS' in row and (row['导入MCGS'] or '').strip() != '是':
            continue
        if filter_holding and '空间' in row and (row['空间'] or '').strip() not in ('', '保持寄存器', 'holding'):
            continue
        if filter_holding and 'space' in row and (row['space'] or '').strip() not in ('', 'holding', '保持寄存器'):
            continue

        var = (row.get('变量名') or row.get('variable') or '').strip()
        if not var or not re.fullmatch(r'[A-Z][A-Z0-9_]{0,63}', var):
            raise ValueError(f'Invalid or empty variable name: {var!r}')

        raw_addr = row.get('MCGS候选地址') or row.get('mcgs_address_candidate') or row.get('寄存器地址') or row.get('address')
        if raw_addr is None or str(raw_addr).strip() == '':
            raw_pdu = row.get('PDU地址') or row.get('pdu_address') or row.get('pdu')
            if raw_pdu is None or str(raw_pdu).strip() == '':
                raise ValueError(f'Missing address or PDU for {var}')
            addr = int(str(raw_pdu).strip()) + 1
        else:
            addr = int(str(raw_addr).strip())
        if addr < 1:
            raise ValueError(f'1-based MCGS register address must be >= 1 for {var}: {addr}')

        raw_access = row.get('组态权限') or row.get('读写类型') or row.get('access') or '只读'
        access = _normalize_access(raw_access)

        width = int(row.get('width') or 1)
        if width not in (1, 2):
            raise ValueError(f'Unsupported register width {width} for {var}; expected 1 or 2')

        if var in result:
            raise ValueError(f'Duplicate variable in spec: {var}')
        for slot in range(addr, addr + width):
            if slot in occupied:
                raise ValueError(f'Address overlap at 4x{slot}: {occupied[slot]} vs {var}')
            occupied[slot] = var
        result[var] = (addr, access, width)

    if not result:
        raise ValueError('Spec produced zero holding-register channels')
    return result


def _row_matches_4x(row):
    try:
        addr = int(row['寄存器地址'])
    except (ValueError, TypeError):
        return None
    access = row['读写类型']
    width = _register_width(row)
    tag = '4DUB' if width == 2 else '4WUB'
    type_re = DUB_TYPE_RE if width == 2 else WUB_TYPE_RE
    if (row['变量类型'] != 'SINGLE' or row['地址偏移'] != ''
            or not HOLDING_AREA_RE.fullmatch(row['寄存器名称'])
            or not type_re.fullmatch(row['数据类型'])
            or row['通道名称'] != f'{access}{tag}{addr:04d}'
            or access not in {'只读', '读写'} or addr < 1):
        return None
    return addr, access, width


def _pick_4wub_exemplar(rows):
    for row in rows:
        parsed = _row_matches_4x(row)
        if parsed and parsed[2] == 1:
            return dict(row)
    return {
        '通道号': '0',
        '变量名': '',
        '变量类型': 'SINGLE',
        '通道名称': '只读4WUB0001',
        '读写类型': '只读',
        '寄存器名称': '[4区]输出寄存器',
        '数据类型': '16位 无符号二进制',
        '寄存器地址': '1',
        '地址偏移': '',
        '通道采集频次': '1',
        '通道处理': '',
    }


def generate_csv(seed_path, spec_path, output_path, overwrite=False, filter_holding=True):
    metadata, seed_rows, _ = read_channel_csv(seed_path, require_7101=True)
    spec = load_spec(spec_path, filter_holding=filter_holding)
    exemplar = _pick_4wub_exemplar(seed_rows)

    buffer = io.StringIO(newline='')
    buffer.write('\r\n'.join(metadata) + '\r\n')
    writer = csv.DictWriter(buffer, HEADER, lineterminator='\r\n')
    writer.writeheader()
    for number, (var, (addr, access, width)) in enumerate(spec.items()):
        row = dict(exemplar)
        tag = '4DUB' if width == 2 else '4WUB'
        dtype = '32位 无符号二进制' if width == 2 else '16位 无符号二进制'
        row.update({
            '通道号': str(number),
            '变量名': var,
            '变量类型': 'SINGLE',
            '通道名称': f'{access}{tag}{addr:04d}',
            '读写类型': access,
            '寄存器名称': '[4区]输出寄存器',
            '数据类型': dtype,
            '寄存器地址': str(addr),
            '地址偏移': '',
            '通道采集频次': '1',
            '通道处理': '',
        })
        writer.writerow(row)

    encoded = buffer.getvalue().encode('gbk')
    if overwrite:
        output_path.write_bytes(encoded)
    else:
        with output_path.open('xb') as stream:
            stream.write(encoded)
    return verify_csv(output_path, spec_path, seed_path=seed_path, filter_holding=filter_holding)


def verify_csv(export_path, spec_path, seed_path=None, filter_holding=True):
    metadata, rows, encoding_info = read_channel_csv(export_path, require_7101=True)
    if encoding_info['bare_lf']:
        raise ValueError('CSV contains bare LF line endings; expected CRLF')
    if seed_path is not None:
        seed_meta, _, _ = read_channel_csv(seed_path, require_7101=True)
        if metadata != seed_meta:
            raise ValueError('Device metadata differs from seed export')
    spec = load_spec(spec_path, filter_holding=filter_holding)

    seen_vars = set()
    seen_nums = set()
    occupied = {}
    for row in rows:
        var = row['变量名']
        num = int(row['通道号'])
        if num < 0 or num in seen_nums:
            raise ValueError(f'Invalid or duplicate channel number: {row["通道号"]}')
        seen_nums.add(num)
        if not var or var not in spec or var in seen_vars:
            raise ValueError(f'Unexpected, unbound, or duplicate channel {row["通道号"]}: {var!r}')
        parsed = _row_matches_4x(row)
        if parsed is None:
            raise ValueError(f'Channel {row["通道号"]} ({var}) does not match 4x WUB/DUB layout: {row}')
        if parsed != spec[var]:
            raise ValueError(f'Channel {var} mismatch: got {parsed}, expected {spec[var]}')
        addr, _, width = parsed
        for slot in range(addr, addr + width):
            if slot in occupied:
                raise ValueError(f'Register overlap at 4x{slot}: {occupied[slot]} vs {var}')
            occupied[slot] = var
        seen_vars.add(var)

    missing = sorted(set(spec.keys()) - seen_vars)
    if missing:
        raise ValueError(f'Missing expected channels: {missing}')

    return dict(
        status='PASS',
        channels=len(rows),
        metadata=metadata,
        encoding=encoding_info,
    )


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    sub = parser.add_subparsers(dest='command', required=True)

    p_inspect = sub.add_parser('inspect', help='Inspect a device channel GBK CSV')
    p_inspect.add_argument('csv', type=Path)
    p_inspect.add_argument('--require-7101', action='store_true')

    p_gen = sub.add_parser('generate', help='Generate a 4x import CSV from a native 7.101 seed export')
    p_gen.add_argument('--seed', type=Path, required=True)
    p_gen.add_argument('--spec', type=Path, required=True)
    p_gen.add_argument('--output', type=Path, required=True)
    p_gen.add_argument('--overwrite', action='store_true')
    p_gen.add_argument('--all-rows', action='store_true', help='Do not filter spec by 导入MCGS/空间')

    p_ver = sub.add_parser('verify', help='Verify a re-exported GBK CSV against the spec')
    p_ver.add_argument('export', type=Path)
    p_ver.add_argument('--spec', type=Path, required=True)
    p_ver.add_argument('--seed', type=Path)
    p_ver.add_argument('--all-rows', action='store_true')

    args = parser.parse_args()
    try:
        if args.command == 'inspect':
            report = inspect_csv(args.csv, require_7101=args.require_7101)
        elif args.command == 'generate':
            report = generate_csv(
                args.seed, args.spec, args.output,
                overwrite=args.overwrite, filter_holding=not args.all_rows,
            )
        else:
            report = verify_csv(
                args.export, args.spec, seed_path=args.seed, filter_holding=not args.all_rows,
            )
        print(json.dumps(report, ensure_ascii=False, indent=2))
    except (ValueError, OSError) as exc:
        parser.exit(1, f'{exc}\n')


if __name__ == '__main__':
    main()
