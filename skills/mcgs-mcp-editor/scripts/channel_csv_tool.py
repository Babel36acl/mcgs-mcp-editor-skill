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
    'wo': '只写',
    '只写': '只写',
    'write': '只写',
    '按需写': '只写',
}

# Verified against native McgsPro 7.101 CSV exports (0区/1区/4区 WUB/DUB) and
# modbusrtuex_str.ui 7.101 channel type tables (3区, 只写, WB/WD/DB/DD/DF/BUB/BB/BD).
AREA_SPECS = {
    '0': dict(label='0区', reg_name='[0区]输出继电器', reg_re=re.compile(r'\[0区\]输出继电器'),
              is_bit=True, allowed_access={'只读', '读写', '只写'}, poll_fc='FC01'),
    '1': dict(label='1区', reg_name='[1区]输入继电器', reg_re=re.compile(r'\[1区\]输入继电器'),
              is_bit=True, allowed_access={'只读'}, poll_fc='FC02'),
    '3': dict(label='3区', reg_name='[3区]输入寄存器', reg_re=re.compile(r'\[3区\]输入寄存器'),
              is_bit=False, allowed_access={'只读'}, poll_fc='FC04'),
    '4': dict(label='4区', reg_name='[4区]输出寄存器', reg_re=re.compile(r'\[4区\](输出|保持)寄存器'),
              is_bit=False, allowed_access={'只读', '读写', '只写'}, poll_fc='FC03'),
}

AREA_ALIASES = {
    '0': '0', '0区': '0', '0x': '0', 'coil': '0', 'coils': '0', '线圈': '0', '[0区]输出继电器': '0',
    '1': '1', '1区': '1', '1x': '1', 'di': '1', 'discrete': '1', '离散输入': '1', '输入继电器': '1', '[1区]输入继电器': '1',
    '3': '3', '3区': '3', '3x': '3', 'ir': '3', 'input': '3', '输入寄存器': '3', '[3区]输入寄存器': '3',
    '': '4', '4': '4', '4区': '4', '4x': '4', 'hr': '4', 'holding': '4', '保持寄存器': '4', '输出寄存器': '4',
    '[4区]输出寄存器': '4', '[4区]保持寄存器': '4',
}

# Register data types for 3区 and 4区: tag -> (canonical_dtype, regex, var_type, width_words)
REG_TYPES = {
    'WUB': ('16位 无符号二进制', re.compile(r'16位\s*无符号(二进制|整数)'), 'SINGLE', 1),
    'WB':  ('16位 有符号二进制', re.compile(r'16位\s*有符号(二进制|整数)'), 'SINGLE', 1),
    'WD':  ('16位 4位BCD',       re.compile(r'16位\s*4位BCD', re.I),        'SINGLE', 1),
    'DUB': ('32位 无符号二进制', re.compile(r'32位\s*无符号(二进制|整数)'), 'SINGLE', 2),
    'DB':  ('32位 有符号二进制', re.compile(r'32位\s*有符号(二进制|整数)'), 'SINGLE', 2),
    'DD':  ('32位 8位BCD',       re.compile(r'32位\s*8位BCD', re.I),        'SINGLE', 2),
    'DF':  ('32位 浮点数',       re.compile(r'32位\s*浮点数?'),              'SINGLE', 2),
    'BUB': ('8位 无符号二进制',  re.compile(r'8位\s*无符号(二进制|整数)'),  'SINGLE', 1),
    'BB':  ('8位 有符号二进制',  re.compile(r'8位\s*有符号(二进制|整数)'),  'SINGLE', 1),
    'BD':  ('8位 2位BCD',        re.compile(r'8位\s*2位BCD', re.I),         'SINGLE', 1),
}

WIDTH_32_HINTS = ('32位', '双字', '浮点')
WIDTH_32_CNAME_RE = re.compile(r'[34](DUB|DB|DD|DF|DIB)\d+', re.I)


def _register_width(row):
    area = _area_code(row.get('寄存器名称'))
    if area in ('0', '1'):
        return 1
    dtype = (row.get('数据类型') or '').strip()
    cname = (row.get('通道名称') or '').strip()
    if any(hint in dtype for hint in WIDTH_32_HINTS) or WIDTH_32_CNAME_RE.search(cname):
        return 2
    return 1


def _area_code(reg_name):
    match = re.match(r'^\[(\d+)区\]', (reg_name or '').strip())
    return match.group(1) if match else ''


def _area_key(reg_name):
    code = _area_code(reg_name)
    return f'{code}区' if code else (reg_name or '').strip()


def _normalize_area(raw):
    key = ('' if raw is None else str(raw)).strip().lower()
    if key in AREA_ALIASES:
        return AREA_ALIASES[key]
    raise ValueError(f'Unsupported Modbus area: {raw!r}')


def _normalize_access(raw):
    key = (raw or '').strip().lower()
    if key not in ACCESS_MAP:
        raise ValueError(f'Unsupported access value: {raw!r}')
    return ACCESS_MAP[key]


def _normalize_tag(area, raw_type, width):
    if AREA_SPECS[area]['is_bit']:
        if width not in (None, 1):
            raise ValueError(f'Bit area {area}区 only supports width=1, got {width}')
        if raw_type:
            rt = str(raw_type).strip().upper()
            if rt not in ('BIT', 'NULL', 'BOOL', '位', '1'):
                raise ValueError(f'Bit area {area}区 does not support register datatype {raw_type!r}')
        return 'BIT', 1

    if raw_type is not None and str(raw_type).strip() != '':
        raw_str = str(raw_type).strip()
        upper = raw_str.upper()
        if upper in REG_TYPES:
            tag = upper
            tag_width = REG_TYPES[tag][3]
        else:
            tag = None
            tag_width = None
            for candidate, (_, pattern, _, w) in REG_TYPES.items():
                if pattern.fullmatch(raw_str):
                    tag = candidate
                    tag_width = w
                    break
            if tag is None:
                raise ValueError(f'Unsupported register datatype: {raw_type!r}')
        if width is not None and int(width) != tag_width:
            raise ValueError(f'Datatype {tag} has width {tag_width}, conflicting with width={width}')
        return tag, tag_width

    w = 1 if width is None else int(width)
    if w == 1:
        return 'WUB', 1
    if w == 2:
        return 'DUB', 2
    raise ValueError(f'Unsupported register width {w}; expected 1 or 2')


def _validate_variable_name(var):
    if not var or len(var) > 64:
        raise ValueError(f'Invalid or empty variable name: {var!r}')
    if var != var.strip() or any(ord(ch) < 32 or ch in ',"' for ch in var):
        raise ValueError(f'Variable name contains disallowed control/CSV characters: {var!r}')
    try:
        var.encode('gbk')
    except UnicodeEncodeError as exc:
        raise ValueError(f'Variable name cannot be encoded in GBK: {var!r}') from exc
    return var


def _expected_channel_name(area, access, tag, addr):
    if AREA_SPECS[area]['is_bit']:
        return f'{access}{area}{addr:04d}'
    return f'{access}{area}{tag}{addr:04d}'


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


def analyze_poll_blocks(rows, max_reg_block=125, max_bit_block=2000, max_gap=0):
    """Group polled channels by Modbus area into contiguous/max-span FC read blocks."""
    by_area = {}
    write_only = {}
    for row in rows:
        area_code = _area_code(row.get('寄存器名称'))
        area_label = _area_key(row.get('寄存器名称'))
        if (row.get('读写类型') or '').strip() == '只写':
            write_only[area_label] = write_only.get(area_label, 0) + 1
            continue
        try:
            addr = int(row['寄存器地址'])
        except (ValueError, TypeError):
            continue
        width = _register_width(row)
        by_area.setdefault(area_label, []).append((addr, addr + width - 1, area_code))

    blocks_report = {}
    notes = []
    for area_label in sorted(set(by_area.keys()) | set(write_only.keys())):
        items = sorted(by_area.get(area_label, []), key=lambda item: (item[0], item[1]))
        wo_count = write_only.get(area_label, 0)
        area_code = items[0][2] if items else (area_label[:-1] if area_label.endswith('区') else '')
        is_bit = area_code in ('0', '1')
        max_span = max_bit_block if is_bit else max_reg_block

        blocks = []
        for start, end, _ in items:
            if not blocks:
                blocks.append(dict(start=start, end=end, count=end - start + 1, channels=1))
                continue
            cur = blocks[-1]
            new_end = max(cur['end'], end)
            gap = start - cur['end'] - 1
            if gap <= max_gap and (new_end - cur['start'] + 1) <= max_span:
                cur['end'] = new_end
                cur['count'] = new_end - cur['start'] + 1
                cur['channels'] += 1
            else:
                blocks.append(dict(start=start, end=end, count=end - start + 1, channels=1))

        blocks_report[area_label] = dict(
            polled_channels=len(items),
            write_only_channels=wo_count,
            block_count=len(blocks),
            total_span=sum(b['count'] for b in blocks),
            blocks=blocks,
        )
        if items and area_code in ('0', '1', '3'):
            fc = AREA_SPECS[area_code]['poll_fc']
            notes.append(
                f'{area_label} has {len(items)} polled channel(s) across {len(blocks)} {fc} block(s); verify slave supports {fc}'
            )

    return blocks_report, notes


def inspect_csv(path, require_7101=False, max_reg_block=125, max_bit_block=2000, max_gap=0):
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

    poll_blocks, area_notes = analyze_poll_blocks(
        rows, max_reg_block=max_reg_block, max_bit_block=max_bit_block, max_gap=max_gap,
    )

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
        poll_blocks=poll_blocks,
        area_notes=area_notes,
    )


def _decode_spec_text(raw):
    for enc in ('utf-8-sig', 'gbk'):
        try:
            return raw.decode(enc)
        except UnicodeDecodeError:
            continue
    raise ValueError('Failed to decode spec file as UTF-8 or GBK')


def load_spec(spec_path, filter_holding=True, allowed_areas=None):
    raw = spec_path.read_bytes()
    text = _decode_spec_text(raw)
    if spec_path.suffix.lower() == '.json':
        data = json.loads(text)
        if isinstance(data, dict):
            data = data.get('channels') or data.get('points') or []
        items = data
    else:
        items = list(csv.DictReader(io.StringIO(text)))

    area_filter = None
    if allowed_areas is not None:
        area_filter = {_normalize_area(a) for a in allowed_areas}

    result = {}
    occupied = {}
    for row in items:
        if filter_holding and '导入MCGS' in row and (row['导入MCGS'] or '').strip() != '是':
            continue

        raw_area = (
            row.get('空间') if '空间' in row else
            row.get('space') if 'space' in row else
            row.get('区') if '区' in row else
            row.get('area') if 'area' in row else
            row.get('寄存器名称')
        )
        area = _normalize_area(raw_area)
        if area_filter is not None and area not in area_filter:
            continue
        if area_filter is None and filter_holding and ('空间' in row or 'space' in row) and area != '4':
            continue

        var = _validate_variable_name((row.get('变量名') or row.get('variable') or '').strip())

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
        if access not in AREA_SPECS[area]['allowed_access']:
            raise ValueError(f'Area {area}区 does not allow access {access!r} for {var}')

        raw_type = row.get('datatype') or row.get('type') or row.get('tag') or row.get('数据类型')
        raw_width = row.get('width')
        width_arg = int(raw_width) if raw_width is not None and str(raw_width).strip() != '' else None
        tag, width = _normalize_tag(area, raw_type, width_arg)

        offset = (row.get('地址偏移') or row.get('offset') or '').strip()

        if var in result:
            raise ValueError(f'Duplicate variable in spec: {var}')
        for slot in range(addr, addr + width):
            key = (area, slot)
            if key in occupied:
                raise ValueError(f'Address overlap at {area}x{slot}: {occupied[key]} vs {var}')
            occupied[key] = var
        result[var] = dict(area=area, addr=addr, access=access, tag=tag, width=width, offset=offset)

    if not result:
        raise ValueError('Spec produced zero device channels')
    return result


def _parse_channel_row(row):
    area = _area_code(row.get('寄存器名称'))
    if area not in AREA_SPECS:
        return None
    spec = AREA_SPECS[area]
    if not spec['reg_re'].fullmatch(row['寄存器名称']):
        return None
    access = row['读写类型']
    if access not in spec['allowed_access']:
        return None
    try:
        addr = int(row['寄存器地址'])
    except (ValueError, TypeError):
        return None
    if addr < 1:
        return None

    if spec['is_bit']:
        if row['变量类型'] != 'INTEGER' or row['数据类型'] != 'NULL':
            return None
        tag, width = 'BIT', 1
    else:
        matched_tag = None
        matched_width = None
        for candidate, (_, pattern, vtype, w) in REG_TYPES.items():
            if row['变量类型'] == vtype and pattern.fullmatch(row['数据类型']):
                matched_tag = candidate
                matched_width = w
                break
        if matched_tag is None:
            return None
        tag, width = matched_tag, matched_width

    if row['通道名称'] != _expected_channel_name(area, access, tag, addr):
        return None
    return dict(area=area, addr=addr, access=access, tag=tag, width=width, offset=row['地址偏移'])


def _pick_exemplars(rows):
    exemplars = {}
    for row in rows:
        parsed = _parse_channel_row(row)
        if parsed is None:
            continue
        key = (parsed['area'], parsed['tag'])
        if key not in exemplars:
            exemplars[key] = dict(row)
    return exemplars


def generate_csv(seed_path, spec_path, output_path, overwrite=False, filter_holding=True, allowed_areas=None):
    metadata, seed_rows, _ = read_channel_csv(seed_path, require_7101=True)
    spec = load_spec(spec_path, filter_holding=filter_holding, allowed_areas=allowed_areas)
    exemplars = _pick_exemplars(seed_rows)

    buffer = io.StringIO(newline='')
    buffer.write('\r\n'.join(metadata) + '\r\n')
    writer = csv.DictWriter(buffer, HEADER, lineterminator='\r\n')
    writer.writeheader()
    for number, (var, item) in enumerate(spec.items()):
        area = item['area']
        addr = item['addr']
        access = item['access']
        tag = item['tag']
        offset = item['offset']
        area_spec = AREA_SPECS[area]
        ex = exemplars.get((area, tag))

        if area_spec['is_bit']:
            var_type = 'INTEGER'
            dtype = 'NULL'
        else:
            canonical_dtype, _, var_type, _ = REG_TYPES[tag]
            dtype = ex['数据类型'] if ex else canonical_dtype
        reg_name = ex['寄存器名称'] if ex else area_spec['reg_name']

        writer.writerow({
            '通道号': str(number),
            '变量名': var,
            '变量类型': var_type,
            '通道名称': _expected_channel_name(area, access, tag, addr),
            '读写类型': access,
            '寄存器名称': reg_name,
            '数据类型': dtype,
            '寄存器地址': str(addr),
            '地址偏移': offset,
            '通道采集频次': '1',
            '通道处理': '',
        })

    encoded = buffer.getvalue().encode('gbk')
    if overwrite:
        output_path.write_bytes(encoded)
    else:
        with output_path.open('xb') as stream:
            stream.write(encoded)
    return verify_csv(
        output_path, spec_path, seed_path=seed_path,
        filter_holding=filter_holding, allowed_areas=allowed_areas,
    )


def verify_csv(export_path, spec_path, seed_path=None, filter_holding=True, allowed_areas=None):
    metadata, rows, encoding_info = read_channel_csv(export_path, require_7101=True)
    if encoding_info['bare_lf']:
        raise ValueError('CSV contains bare LF line endings; expected CRLF')
    if seed_path is not None:
        seed_meta, _, _ = read_channel_csv(seed_path, require_7101=True)
        if metadata != seed_meta:
            raise ValueError('Device metadata differs from seed export')
    spec = load_spec(spec_path, filter_holding=filter_holding, allowed_areas=allowed_areas)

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
        parsed = _parse_channel_row(row)
        if parsed is None:
            raise ValueError(f'Channel {row["通道号"]} ({var}) does not match ModbusRTU 7.101 layout: {row}')
        if parsed != spec[var]:
            raise ValueError(f'Channel {var} mismatch: got {parsed}, expected {spec[var]}')
        area = parsed['area']
        addr = parsed['addr']
        width = parsed['width']
        for slot in range(addr, addr + width):
            key = (area, slot)
            if key in occupied:
                raise ValueError(f'Register overlap at {area}x{slot}: {occupied[key]} vs {var}')
            occupied[key] = var
        seen_vars.add(var)

    missing = sorted(set(spec.keys()) - seen_vars)
    if missing:
        raise ValueError(f'Missing expected channels: {missing}')

    poll_blocks, _ = analyze_poll_blocks(rows)
    return dict(
        status='PASS',
        channels=len(rows),
        areas={k: v['polled_channels'] + v['write_only_channels'] for k, v in poll_blocks.items()},
        metadata=metadata,
        encoding=encoding_info,
    )


def _parse_areas_arg(raw):
    if not raw:
        return None
    parts = [part.strip() for part in raw.split(',') if part.strip()]
    return parts or None


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    sub = parser.add_subparsers(dest='command', required=True)

    p_inspect = sub.add_parser('inspect', help='Inspect a device channel GBK CSV and summarize poll blocks')
    p_inspect.add_argument('csv', type=Path)
    p_inspect.add_argument('--require-7101', action='store_true')
    p_inspect.add_argument('--max-reg-block', type=int, default=125)
    p_inspect.add_argument('--max-bit-block', type=int, default=2000)
    p_inspect.add_argument('--max-gap', type=int, default=0)

    p_gen = sub.add_parser('generate', help='Generate a ModbusRTU 7.101 import CSV from a native seed export')
    p_gen.add_argument('--seed', type=Path, required=True)
    p_gen.add_argument('--spec', type=Path, required=True)
    p_gen.add_argument('--output', type=Path, required=True)
    p_gen.add_argument('--overwrite', action='store_true')
    p_gen.add_argument('--all-rows', action='store_true', help='Do not filter spec by 导入MCGS')
    p_gen.add_argument('--areas', help='Comma-separated areas to include, e.g. 4 or 0,4')

    p_ver = sub.add_parser('verify', help='Verify a re-exported GBK CSV against the spec')
    p_ver.add_argument('export', type=Path)
    p_ver.add_argument('--spec', type=Path, required=True)
    p_ver.add_argument('--seed', type=Path)
    p_ver.add_argument('--all-rows', action='store_true')
    p_ver.add_argument('--areas', help='Comma-separated areas to verify, e.g. 4 or 0,4')

    args = parser.parse_args()
    try:
        if args.command == 'inspect':
            report = inspect_csv(
                args.csv,
                require_7101=args.require_7101,
                max_reg_block=args.max_reg_block,
                max_bit_block=args.max_bit_block,
                max_gap=args.max_gap,
            )
        elif args.command == 'generate':
            report = generate_csv(
                args.seed, args.spec, args.output,
                overwrite=args.overwrite,
                filter_holding=not args.all_rows,
                allowed_areas=_parse_areas_arg(args.areas),
            )
        else:
            report = verify_csv(
                args.export, args.spec, seed_path=args.seed,
                filter_holding=not args.all_rows,
                allowed_areas=_parse_areas_arg(args.areas),
            )
        print(json.dumps(report, ensure_ascii=False, indent=2))
    except (ValueError, OSError) as exc:
        parser.exit(1, f'{exc}\n')


if __name__ == '__main__':
    main()
