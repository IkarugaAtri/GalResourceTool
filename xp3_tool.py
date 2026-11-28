#!/usr/bin/env python3
"""只读 XP3 查看、统计与安全解包工具；仅使用 Python 标准库。"""
import argparse
import fnmatch
import hashlib
import json
import os
from pathlib import Path
import re
import stat
import struct
import sys
import tempfile
import zlib

MAGIC = b'XP3\r\n \n\x1a\x8bg\x01'
MAX_INDEX = 64 * 1024 * 1024
MAX_INDEX_TOTAL = 256 * 1024 * 1024
BLOCK = 1024 * 1024


class XP3Error(ValueError):
    pass


def exact(f, count):
    data = f.read(count)
    if len(data) != count:
        raise XP3Error('数据截断')
    return data


def bounds(offset, length, total):
    if offset < 0 or length < 0 or offset > total or length > total - offset:
        raise XP3Error('偏移或长度超出包边界')


def inflate(data, expected):
    obj = zlib.decompressobj()
    result = obj.decompress(data, expected + 1)
    if len(result) != expected or not obj.eof or obj.unused_data or obj.unconsumed_tail:
        raise XP3Error('zlib 长度、结束标记或尾随数据错误')
    return result


def chunks(data):
    pos = 0
    while pos < len(data):
        if len(data) - pos < 12:
            raise XP3Error('索引 chunk 头截断')
        tag, size = struct.unpack_from('<4sQ', data, pos)
        pos += 12
        bounds(pos, size, len(data))
        yield tag, data[pos:pos + size]
        pos += size


def parse_entry(body, total):
    values = {}
    for tag, data in chunks(body):
        if tag not in (b'info', b'segm', b'adlr'):
            continue
        if tag in values:
            raise XP3Error('重复文件元数据 chunk')
        values[tag] = data
    if set(values) != {b'info', b'segm', b'adlr'}:
        raise XP3Error('缺少 info/segm/adlr')
    info = values[b'info']
    if len(info) < 22:
        raise XP3Error('info 太短')
    flags, size, packed, chars = struct.unpack_from('<IQQH', info)
    if len(info) != 22 + chars * 2:
        raise XP3Error('文件名长度不符')
    name = info[22:].decode('utf-16le', errors='strict')
    if flags:
        raise XP3Error('拒绝 protected 或未知文件 flags: %s (0x%x)' % (name, flags))
    seg = values[b'segm']
    if len(seg) % 28:
        raise XP3Error('segm 长度不符')
    segments = list(struct.iter_unpack('<IQQQ', seg))
    for fl, offset, raw, stored in segments:
        if fl not in (0, 1):
            raise XP3Error('未知 segment flags: 0x%x' % fl)
        bounds(offset, stored, total)
        if fl == 0 and raw != stored:
            raise XP3Error('未压缩 segment 长度不符')
    if sum(s[2] for s in segments) != size or sum(s[3] for s in segments) != packed:
        raise XP3Error('文件与分段总长度不符')
    if len(values[b'adlr']) != 4:
        raise XP3Error('adlr 长度不符')
    return dict(name=name, flags=flags, size=size, packed_size=packed,
                segments=segments, adler32=struct.unpack('<I', values[b'adlr'])[0])


def entries(f):
    total = os.fstat(f.fileno()).st_size
    if exact(f, 11) != MAGIC:
        raise XP3Error('不是标准 XP3 文件')
    pos = struct.unpack('<Q', exact(f, 8))[0]
    seen = set()
    consumed = 0
    while True:
        if pos in seen or len(seen) >= 4096:
            raise XP3Error('索引链循环或过长')
        seen.add(pos)
        bounds(pos, 1, total)
        f.seek(pos)
        flag = exact(f, 1)[0]
        if flag & ~0x81:
            raise XP3Error('未知 index flags: 0x%x' % flag)
        if flag & 1:
            stored, raw = struct.unpack('<QQ', exact(f, 16))
        else:
            raw = stored = struct.unpack('<Q', exact(f, 8))[0]
        consumed += raw
        if raw > MAX_INDEX or stored > MAX_INDEX or consumed > MAX_INDEX_TOTAL:
            raise XP3Error('索引大小超过安全上限')
        bounds(f.tell(), stored + (8 if flag & 128 else 0), total)
        data = exact(f, stored)
        next_pos = struct.unpack('<Q', exact(f, 8))[0] if flag & 128 else None
        if flag & 1:
            data = inflate(data, raw)
        for tag, body in chunks(data):
            if tag == b'File':
                yield parse_entry(body, total)
        if next_pos is None:
            return
        pos = next_pos


def safe_parts(name):
    # XP3 uses forward slashes. Backslashes are rejected, never normalized.
    if not name or name.startswith('/') or '\\' in name or ':' in name:
        raise XP3Error('不安全文件名: %r' % name)
    parts = name.split('/')
    for part in parts:
        if (part in ('', '.', '..') or part.endswith((' ', '.'))
                or any(ord(c) < 32 or c in '<>"|?*' for c in part)
                or re.match(r'^(CON|PRN|AUX|NUL|COM[1-9¹²³]|LPT[1-9¹²³])(?:\.|$)', part, re.I)):
            raise XP3Error('不安全路径组件: %r' % part)
    return parts


def no_links(path):
    path = Path(os.path.abspath(path))
    for item in reversed([path] + list(path.parents)):
        try:
            st = item.lstat()
        except FileNotFoundError:
            continue
        if stat.S_ISLNK(st.st_mode) or getattr(st, 'st_file_attributes', 0) & 0x400:
            raise XP3Error('拒绝 symlink/junction/reparse 输出路径: %s' % item)
    return path


def inside(path, parent):
    try:
        path.relative_to(parent)
        return True
    except ValueError:
        return False


def discover(inputs, recursive):
    found = {}
    for value in inputs:
        path = Path(value)
        if path.is_dir():
            candidates = path.rglob('*') if recursive else path.iterdir()
            candidates = [p for p in candidates if p.is_file() and p.suffix.lower() == '.xp3']
        elif path.is_file() and path.suffix.lower() == '.xp3':
            candidates = [path]
        else:
            raise XP3Error('输入不是 xp3 文件或目录: %s' % value)
        for candidate in candidates:
            resolved = candidate.resolve(strict=True)
            found[os.path.normcase(str(resolved))] = resolved
    if not found:
        raise XP3Error('没有找到 XP3 文件')
    return [found[k] for k in sorted(found)]


def archive_dir(path):
    stem = re.sub(r'[^\w.-]', '_', path.stem)[:64].strip(' .') or 'archive'
    digest = hashlib.sha256(os.path.normcase(str(path)).encode('utf-8')).hexdigest()[:20]
    return 'xp3_' + stem + '_' + digest


def stream_file(f, entry, dest):
    checksum = 1
    sha = hashlib.sha256()
    count = 0
    prefix = bytearray()

    def emit(data):
        nonlocal checksum, count
        count += len(data)
        checksum = zlib.adler32(data, checksum)
        sha.update(data)
        if len(prefix) < 4:
            prefix.extend(data[:4 - len(prefix)])
        dest.write(data)

    for flags, offset, raw, stored in entry['segments']:
        f.seek(offset)
        left, produced = stored, 0
        decoder = zlib.decompressobj() if flags else None
        while left:
            data = exact(f, min(left, BLOCK))
            left -= len(data)
            if decoder is None:
                emit(data)
                produced += len(data)
            else:
                while data:
                    out = decoder.decompress(data, min(BLOCK, raw - produced + 1))
                    produced += len(out)
                    if produced > raw:
                        raise XP3Error('分段解压长度超限')
                    emit(out)
                    data = decoder.unconsumed_tail
                if decoder.unused_data:
                    raise XP3Error('zlib 分段存在尾随数据')
        if produced != raw or (decoder and (not decoder.eof or decoder.unused_data)):
            raise XP3Error('分段长度或 zlib 结束标记不符')
    if count != entry['size'] or checksum & 0xffffffff != entry['adler32']:
        raise XP3Error('文件长度或 adler32 校验失败')
    return dict(adler32_expected='%08x' % entry['adler32'],
                adler32_actual='%08x' % (checksum & 0xffffffff),
                adler32_verified=True, sha256=sha.hexdigest(), is_ogg=bytes(prefix) == b'OggS')


def ogg_metadata(path):
    """Read ordinary single-stream Vorbis page metadata; not a decoder."""
    try:
        with open(path, 'rb') as f:
            rate = channels = serial = None
            last = 0
            while True:
                header = f.read(27)
                if not header:
                    break
                if len(header) != 27 or header[:4] != b'OggS' or header[4] != 0:
                    return None
                current = struct.unpack_from('<I', header, 14)[0]
                if serial is None:
                    serial = current
                elif current != serial:
                    return None  # chained or multiplexed stream needs a real decoder
                table = exact(f, header[26])
                payload = exact(f, sum(table))
                if rate is None and payload.startswith(b'\x01vorbis') and len(payload) >= 16:
                    channels = payload[11]
                    rate = struct.unpack_from('<I', payload, 12)[0]
                granule = struct.unpack_from('<Q', header, 6)[0]
                if granule != 0xffffffffffffffff:
                    last = granule
            if rate and channels:
                return dict(sample_rate=rate, channels=channels, duration_seconds=last / rate,
                            duration_method='ogg_granule_estimate_not_decoded')
    except (OSError, ValueError, struct.error):
        pass
    return None


def extract_one(f, entry, target, dry_run):
    no_links(target)
    if target.exists():
        if not target.is_file():
            raise XP3Error('输出已存在但不是普通文件: %s' % target)
        return dict(status='skipped_existing', checksum={'adler32_verified': False})
    if dry_run:
        return dict(status='dry_run', checksum={'adler32_verified': False})
    target.parent.mkdir(parents=True, exist_ok=True)
    no_links(target)
    temporary = None
    try:
        fd, temporary = tempfile.mkstemp(prefix='.xp3-', suffix='.tmp', dir=target.parent)
        with os.fdopen(fd, 'wb') as dest:
            check = stream_file(f, entry, dest)
            dest.flush()
            os.fsync(dest.fileno())
        if check['is_ogg']:
            check['audio'] = ogg_metadata(temporary)
        no_links(target)
        try:
            # Hard-link publication is atomic and exclusive; never replace an existing name.
            os.link(temporary, target)
        except FileExistsError:
            return dict(status='skipped_existing', checksum={'adler32_verified': False})
        return dict(status='extracted', checksum=check)
    finally:
        if temporary is not None:
            os.unlink(temporary)


def nonnegative(value):
    number = int(value)
    if number < 0:
        raise argparse.ArgumentTypeError('必须为非负整数')
    return number


def parser():
    p = argparse.ArgumentParser(description='标准 XP3 只读工具；不支持受保护文件。索引上限单块 64 MiB / 总计 256 MiB。')
    sub = p.add_subparsers(dest='command', required=True, title='子命令')
    for name, help_text in [('list', '列出匹配条目的名称、大小、flags'),
                            ('stats', '仅统计匹配条目的数量及字节，不解压'),
                            ('extract', '安全解包并向标准输出写 JSON manifest')]:
        child = sub.add_parser(name, help=help_text, description=help_text)
        child.add_argument('inputs', nargs='+', help='一个或多个 XP3 文件或目录')
        child.add_argument('--recursive', action='store_true', help='递归搜索输入目录中的 *.xp3（忽略大小写）')
        child.add_argument('--pattern', default='*', help='完整名或 basename 的 glob，忽略大小写，默认 *')
        child.add_argument('--limit', type=nonnegative, help='所有包合计最多处理的匹配条目数量，0 表示零条')
        if name == 'extract':
            child.add_argument('--output', required=True, help='输出根目录，不得位于任何输入包所在目录或其下')
            child.add_argument('--dry-run', action='store_true', help='仅计划，不创建目录或文件、不校验数据')
    return p


def main(argv=None):
    args = parser().parse_args(argv)
    records, errors, summaries = [], [], []
    try:
        packages = discover(args.inputs, args.recursive)
        output = None
        if args.command == 'extract':
            output = no_links(Path(args.output))
            resolved = output.resolve()
            if any(inside(resolved, package.parent) for package in packages):
                raise XP3Error('输出目录不得位于任何输入包所在目录或其下')
        selected = 0
        for package in packages:
            summary = dict(source=str(package), entries=0, bytes=0, packed_bytes=0)
            summaries.append(summary)
            try:
                with package.open('rb') as f:
                    # Parse all indexes first: extraction seeks must not disturb index traversal.
                    items = list(entries(f))
                    for entry in items:
                        name = entry['name']
                        pattern = args.pattern.casefold()
                        if not (fnmatch.fnmatchcase(name.casefold(), pattern) or
                                fnmatch.fnmatchcase(name.rsplit('/', 1)[-1].casefold(), pattern)):
                            continue
                        if args.limit is not None and selected >= args.limit:
                            continue
                        selected += 1
                        summary['entries'] += 1
                        summary['bytes'] += entry['size']
                        summary['packed_bytes'] += entry['packed_size']
                        if args.command == 'list':
                            print(json.dumps(dict(source=str(package), name=name, size=entry['size'],
                                                  packed_size=entry['packed_size'], flags=entry['flags']), ensure_ascii=False))
                        elif args.command == 'extract':
                            record = dict(source=str(package), name=name, size=entry['size'],
                                          output=None, status='error', checksum={'adler32_expected': '%08x' % entry['adler32'], 'adler32_verified': False})
                            records.append(record)
                            try:
                                target = output / archive_dir(package)
                                target = target.joinpath(*safe_parts(name))
                                record['output'] = str(target)
                                result = extract_one(f, entry, target, args.dry_run)
                                record['status'] = result['status']
                                record['checksum'].update(result['checksum'])
                            except (OSError, ValueError, zlib.error) as exc:
                                record['error'] = str(exc)
                                errors.append(dict(source=str(package), name=name, error=str(exc)))
            except (OSError, ValueError, zlib.error, struct.error) as exc:
                errors.append(dict(source=str(package), error=str(exc)))
        if args.command != 'list':
            report = dict(command=args.command, packages=summaries,
                          totals={key: sum(s[key] for s in summaries) for key in ('entries', 'bytes', 'packed_bytes')}, errors=errors)
            if args.command == 'extract':
                report.update(files=records, dry_run=args.dry_run,
                              ogg_identified=sum(r['checksum'].get('is_ogg', False) for r in records),
                              extracted_audio_seconds=sum((r['checksum'].get('audio') or {}).get('duration_seconds', 0) for r in records),
                              status_counts={s: sum(r['status'] == s for r in records)
                                             for s in ('extracted', 'skipped_existing', 'dry_run', 'error')})
            print(json.dumps(report, ensure_ascii=False, indent=2))
        for error in errors:
            print('错误: ' + json.dumps(error, ensure_ascii=False), file=sys.stderr)
        return 1 if errors else 0
    except (OSError, ValueError, zlib.error, struct.error) as exc:
        print('错误: %s' % exc, file=sys.stderr)
        return 1
    except KeyboardInterrupt:
        print('已取消', file=sys.stderr)
        return 130


if __name__ == '__main__':
    for stream in (sys.stdout, sys.stderr):
        if hasattr(stream, 'reconfigure'):
            stream.reconfigure(encoding='utf-8', errors='replace')
    sys.exit(main())
