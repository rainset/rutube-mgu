"""Публичные ролики RUTUBE для RideTube ID7. GPL-3.0-or-later."""
import json
import re
import shutil
import struct
import sys
import urllib.request
from fractions import Fraction
from pathlib import Path
from urllib.parse import urljoin, urlsplit


def checked(url):
    p = urlsplit(url)
    if p.scheme != 'https' or not re.fullmatch(r'(?:[a-z0-9-]+\.)*(?:rutube|rtbcdn)\.ru', p.netloc):
        raise ValueError('Недопустимый адрес CDN')
    return url


class Redirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        return super().redirect_request(req, fp, code, msg, headers, checked(newurl))


def read(url, limit=2 << 20):
    req = urllib.request.Request(checked(url), headers={'User-Agent': 'Mozilla/5.0', 'Referer': 'https://rutube.ru/'})
    with urllib.request.build_opener(Redirect).open(req, timeout=15) as response:
        data = response.read(limit + 1)
        if len(data) > limit:
            raise ValueError('Слишком большой ответ')
        return data, response.url


def playlist(vid, height):
    info = json.loads(read('https://rutube.ru/api/play/options/' + vid + '/?format=json')[0])
    if (info.get('video_id') != vid or not info.get('acl_access', {}).get('allowed')
            or any(info.get(k) for k in ('drm_token', 'is_adult', 'is_hidden', 'is_licensed'))):
        raise ValueError('Видео недоступно для этого плеера')
    data, base = read(info['video_balancer']['m3u8'])
    lines = data.decode().splitlines()
    variants = []
    for line, uri in zip(lines, lines[1:]):
        size = re.search(r'RESOLUTION=(\d+)x(\d+)', line)
        if line.startswith('#EXT-X-STREAM-INF:') and size and 'avc1' in line and 'mp4a.40.2' in line:
            w, h = map(int, size.groups())
            if 0 < w <= 1280 and 0 < h <= min(height, 720):
                variants.append((h, w, urljoin(base, uri)))
    if not variants:
        raise ValueError('Нет подходящего потока H.264/AAC')
    h, w, url = max(variants, key=lambda x: x[0])
    data, base = read(url)
    text = data.decode()
    if '#EXT-X-ENDLIST' not in text or any('#EXT-X-' + k in text for k in ('KEY', 'MAP', 'DISCONTINUITY', 'BYTERANGE')):
        raise ValueError('Нужна открытая запись MPEG-TS без разрывов')
    segments, end, length = [], 0, None
    for line in text.splitlines():
        if line.startswith('#EXTINF:'):
            length = round(float(line[8:].split(',')[0]) * 1000)
        elif line and not line.startswith('#'):
            if not length or not 0 < length <= 60000:
                raise ValueError('Некорректная длительность сегмента')
            end += length
            segments.append((end, checked(urljoin(base, line))))
            length = None
    if not segments:
        raise ValueError('Пустой плейлист')
    duration = end / 1000
    meta = dict(id=vid, title=str(info['title'])[:200], channel=str((info.get('author') or {}).get('name') or '')[:100], duration_s=duration)
    return meta, w, h, segments


def packets(data):
    # В выбранном варианте HLS один видеопоток и одна звуковая дорожка.
    if len(data) % 188:
        raise ValueError('Неполный MPEG-TS')
    pending = {}
    counters = {}
    for i in range(0, len(data), 188):
        p = data[i:i+188]
        if p[0] != 0x47 or p[1] & 128 or p[3] & 192:
            raise ValueError('Повреждённый или закрытый MPEG-TS')
        if not p[3] & 16:
            continue
        pid = (p[1] & 31) << 8 | p[2]
        payload = p[5+p[4]:] if p[3] & 32 else p[4:]
        if pid in pending and (p[3] & 15) != (counters[pid] + 1) % 16:
            raise ValueError('Потерян пакет MPEG-TS')
        counters[pid] = p[3] & 15
        if p[1] & 64:
            if pid in pending:
                yield pending.pop(pid)
            if payload[:3] != b'\0\0\1' or payload[3] not in (0xc0, 0xe0):
                continue
            pending[pid] = bytearray()
        if pid in pending:
            pending[pid].extend(payload)
    yield from pending.values()


def samples(data):
    for p in packets(data):
        end = int.from_bytes(p[4:6], 'big')
        if len(p) < 14 or not p[7] & 128 or (end and end + 6 != len(p)):
            raise ValueError('Неверный PES')
        pts = ((p[9] & 14) << 29) | (p[10] << 22) | ((p[11] >> 1) << 15) | (p[12] << 7) | (p[13] >> 1)
        yield p[3], pts, p[9+p[8]:]


def aac(data):
    pos = 0
    while pos < len(data):
        p = data[pos:pos+7]
        if len(p) != 7 or p[0] != 255 or p[1] & 246 != 240 or p[2] >> 6 != 1 or p[6] & 3:
            raise ValueError('Ожидался AAC-LC ADTS')
        rate = (p[2] >> 2) & 15
        channels = (p[2] & 1) * 4 + (p[3] >> 6)
        length = ((p[3] & 3) << 11) + (p[4] << 3) + (p[5] >> 5)
        header = 7 if p[1] & 1 else 9
        if length <= header or pos + length > len(data) or channels not in (1, 2) or rate not in (3, 4, 5):
            raise ValueError('Неподдерживаемый формат AAC')
        yield (rate, channels), data[pos+header:pos+length]
        pos += length


def finish_audio(rt, out, config, sizes, meta):
    rate, channels = config
    hz = {3: 48000, 4: 44100, 5: 32000}[rate]
    asc = struct.pack('>H', (2 << 11) | (rate << 7) | channels << 3)
    esds = rt.full(b'esds', 0, bytes.fromhex('03190001000411401500000000000000000000000502'), asc, b'\x06\x01\x02')
    entry = rt.box(b'mp4a', struct.pack('>6xH8xHH4xI', 1, channels, 16, hz << 16), esds)
    stsd = rt.full(b'stsd', 0, struct.pack('>I', 1), entry)
    offset = out.tell() - sum(sizes)
    moov = rt.flat_moov(hz, stsd, [1024]*len(sizes), sizes, [(0, len(sizes))], [offset],
                        rt.tags_udta(meta['title'], meta['channel']))
    out.write(moov)
    out.seek(offset-8)
    out.write(struct.pack('>I', sum(sizes)+8))
    return len(sizes)*1024/hz


def convert(rt, folder, meta, w, h, urls):
    sizes, config, start, count, last = [], None, None, 0, 0
    with (folder/'audio.m4a.part').open('wb') as audio, (folder/'video.h264.part').open('wb') as video, (folder/'index.bin').open('wb') as idx:
        audio.write(rt.box(b'ftyp', b'M4A \x00\x00\x02\x00M4A isomiso2') + rt.box(b'mdat'))
        idx.write(bytes(rt.HDR.size))
        for url in urls:
            if shutil.disk_usage(folder).free < (20 << 20) or audio.tell()+video.tell() > 80 << 20:
                raise ValueError('Недостаточно места или превышен лимит кэша')
            data = read(url, 16 << 20)[0]
            for kind, pts, payload in samples(data):
                if kind == 0xc0:
                    for fmt, frame in aac(payload):
                        if config and config != fmt:
                            raise ValueError('Изменился формат звука')
                        config = fmt
                        sizes.append(len(frame))
                        audio.write(frame)
                    continue
                key = bool(re.search(b'\x00\x00\x01[\x05\x25\x45\x65]', payload))
                if start is None:
                    if not key:
                        raise ValueError('Нет начального ключевого кадра')
                    start = pts
                ms = ((pts-start) % (1 << 33)) // 90
                if ms > (meta['duration_s']+2)*1000:
                    raise ValueError('Разрыв временной шкалы')
                idx.write(rt.REC.pack(ms, video.tell(), len(payload), key))
                video.write(payload)
                last = max(last, ms)
                count += 1
        if not count or not config:
            raise ValueError('Нет видео или звука')
        duration = finish_audio(rt, audio, config, sizes, meta)
        if abs(last/1000-duration) > 0.6 or abs(duration-meta['duration_s']) > 1:
            raise ValueError('Длительность дорожек не совпадает')
        fps = Fraction(count/duration).limit_denominator(500)
        idx.seek(0)
        idx.write(rt.HDR.pack(b'MGYI', 1, w, h, fps.numerator, fps.denominator, count, bytes(4)))
    rt.validate(folder/'index.bin', folder/'video.h264.part')
    for name in ('video.h264', 'audio.m4a'):
        (folder/(name+'.part')).replace(folder/name)


def fetch_ru(a, rt):
    if not a.stream or not a.video_dir:
        raise ValueError('Нет буфера в оперативной памяти')
    meta, w, h, segments = playlist(a.id, a.height)
    total = segments[-1][0]
    target = min(max(0, a.start_ms), max(0, total - 1000))
    i = next(i for i, (end, _) in enumerate(segments) if end > target)
    base = segments[i-1][0] if i else 0
    rt.emit(ev='meta', **meta)
    slot = 0
    while i < len(segments):
        folder = Path(a.video_dir)/str(slot)
        if folder.exists():
            shutil.rmtree(folder)
        folder.mkdir(mode=0o711)
        # Для старта нужен один сегмент. Далее готовим до 30 секунд вперёд.
        urls = []
        while i < len(segments):
            end, url = segments[i]
            urls.append(url)
            i += 1
            if base <= target or end - base >= 30000:
                break
        convert(rt, folder, dict(meta, duration_s=(end-base)/1000), w, h, urls)
        rt.emit(ev='ru_window', slot=slot, start=base, end=end, total=total)
        if i == len(segments) or sys.stdin.readline().strip() != 'next':
            break
        base, slot = end, 1-slot
    return 0
