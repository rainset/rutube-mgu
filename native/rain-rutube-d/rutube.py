"""Публичные ролики RUTUBE для RideTube ID7. GPL-3.0-or-later."""
import http.client
import json
import time
import urllib.error
from collections import namedtuple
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


Media = namedtuple('Media', 'url seq items ended')


def media(url):
    data, base = read(url)
    text = data.decode('utf-8-sig')
    if not text.startswith('#EXTM3U') or any('#EXT-X-' + k in text for k in ('KEY:', 'SESSION-KEY:', 'MAP:', 'BYTERANGE:', 'GAP')):
        raise ValueError('Нужен открытый поток MPEG-TS')
    seq, length, cut, items = 0, None, False, []
    for line in text.splitlines():
        line = line.strip()
        if line.startswith('#EXT-X-MEDIA-SEQUENCE:'):
            seq = int(line.split(':')[1])
        elif line == '#EXT-X-DISCONTINUITY':
            cut = True
        elif line.startswith('#EXTINF:'):
            length = round(float(line[8:].split(',')[0]) * 1000)
        elif line and not line.startswith('#'):
            if not length or not 0 < length <= 60000:
                raise ValueError('Некорректная длительность сегмента')
            items.append((length, checked(urljoin(base, line)), cut))
            length, cut = None, False
    if not items or seq < 0:
        raise ValueError('Пустой или некорректный плейлист')
    return Media(url, seq, items, '#EXT-X-ENDLIST' in text)


def playlist(vid, height):
    info = json.loads(read('https://rutube.ru/api/play/options/' + vid + '/?format=json')[0])
    if (info.get('video_id') != vid or (info.get('acl_access') or {}).get('allowed') is not True
            or any(info.get(k) for k in ('drm_token', 'is_drm', 'is_adult', 'is_hidden', 'is_paid', 'is_private'))):
        raise ValueError('Видео недоступно для этого плеера')
    # is_licensed встречается и у открытых записей. Доступ определяет ответ для гостя.
    streams = (info.get('live_streams') or {}).get('hls') or []
    live = next((s.get('url') for s in streams if isinstance(s, dict) and s.get('url')
                 and not s.get('is_dvr') and s.get('is_video', True) and s.get('is_audio', True)), None)
    master = live or (info.get('video_balancer') or {}).get('m3u8')
    if not master:
        raise ValueError('Нет открытого потока HLS')
    data, base = read(master)
    if b'#EXT-X-SESSION-KEY:' in data:
        raise ValueError('Защищённый поток недоступен')
    lines = data.decode().splitlines()
    variants = []
    for line, uri in zip(lines, lines[1:]):
        size = re.search(r'RESOLUTION=(\d+)x(\d+)', line)
        codec = re.search(r'mp4a\.40\.(2|5|29)\b', line)
        if line.startswith('#EXT-X-STREAM-INF:') and size and 'avc1' in line and codec:
            w, h = map(int, size.groups())
            if 0 < min(w, h) <= 720 and max(w, h) <= 1280:
                variants.append((h, w, codec[1] == '2', urljoin(base, uri)))
    if not variants:
        raise ValueError('Нет подходящего потока H.264/AAC')
    # Если запрошенного качества нет, берём ближайшее ниже, затем минимальное выше.
    h, w, _, url = max(variants, key=lambda x: (x[0] <= height, x[0] if x[0] <= height else -x[0], x[2]))
    stream = media(url)
    duration = sum(s[0] for s in stream.items)/1000 if stream.ended else 0
    meta = dict(id=vid, title=str(info.get('title') or 'RUTUBE')[:200],
                channel=str((info.get('author') or {}).get('name') or '')[:100], duration_s=duration)
    return meta, w, h, stream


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
        if length <= header or pos + length > len(data) or channels not in (1, 2) or rate not in (3, 4, 5, 6, 7, 8):
            raise ValueError('Неподдерживаемый формат AAC')
        yield (rate, channels), data[pos+header:pos+length]
        pos += length


def finish_audio(rt, out, config, sizes, meta):
    rate, channels = config
    # В HE-AAC частота ядра ADTS вдвое ниже частоты вывода с SBR.
    hz = {3: 48000, 4: 44100, 5: 32000, 6: 24000, 7: 22050, 8: 16000}[rate]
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


def live_batch(stream, cursor):
    # Начинаем примерно в 16 секундах от края эфира. Номер сегмента
    # остаётся тем же при смене подписи URL и сдвиге окна плейлиста.
    for _ in range(16):
        if cursor is not None:
            stream = media(stream.url)
        i = len(stream.items)
        if cursor is None or cursor < stream.seq:
            delay = 0
            while i and delay < 16000:
                i -= 1
                delay += stream.items[i][0]
        else:
            i = cursor - stream.seq
        if i < len(stream.items):
            return stream, i
        if stream.ended:
            return stream, None
        time.sleep(min(2, stream.items[-1][0]/2000))
    raise TimeoutError('Плейлист эфира не обновляется')


def fetch_ru(a, rt):
    if not a.stream or not a.video_dir:
        raise ValueError('Нет буфера в оперативной памяти')
    slot, base, cursor, total = 0, 0, None, None
    height, stream, failures = a.height, None, 0
    while True:
        try:
            if stream is None:
                meta, w, h, stream = playlist(a.id, height)
                if total is None:
                    total = round(meta['duration_s']*1000)
                    rt.emit(ev='meta', **meta)
                elif total and (not stream.ended or round(meta['duration_s']*1000) != total):
                    raise ValueError('Изменилась длительность записи')
                if total:
                    target = min(max(0, a.start_ms), max(0, total - 1000)) if cursor is None else base
                    i, offset = 0, 0
                    while i < len(stream.items) and offset + stream.items[i][0] <= target:
                        offset += stream.items[i][0]
                        i += 1
                    if cursor is None:
                        base = offset
                    elif offset != base:
                        raise ValueError('Изменилась разметка записи')
            if not total:
                stream, i = live_batch(stream, cursor)
                if i is None:
                    rt.emit(ev='ru_end')
                    return 0
            folder = Path(a.video_dir)/str(slot)
            if folder.exists():
                shutil.rmtree(folder)
            folder.mkdir(mode=0o711)
            urls, end = [], base
            budget = (1 if cursor is None else 30000) if total else 8000
            while i < len(stream.items) and end-base < budget:
                duration, url, cut = stream.items[i]
                if urls and cut:
                    break
                urls.append(url)
                end += duration
                i += 1
            if not urls:
                raise ValueError('Нет новых сегментов')
            started = time.monotonic()
            convert(rt, folder, dict(meta, duration_s=(end-base)/1000), w, h, urls)
        except (urllib.error.URLError, TimeoutError, ConnectionError, http.client.IncompleteRead) as exc:
            if failures >= 3 or isinstance(exc, urllib.error.HTTPError) and exc.code in (401, 403, 451):
                raise
            failures += 1
            rt.emit(ev='retry', n=failures)
            time.sleep(2**(failures-1))
            if a.ru_auto:
                height = max(144, height//2)
            stream = None
            continue
        failures = 0
        rt.emit(ev='ru_window', slot=slot, start=base, end=end, total=total)
        if total and i == len(stream.items):
            break
        ended = stream.ended and i == len(stream.items)
        slow = (time.monotonic()-started)*1000 > (end-base)*0.9
        if sys.stdin.readline().strip() != 'next':
            break
        if ended:
            rt.emit(ev='ru_end')
            return 0
        cursor, base, slot = stream.seq+i, end, 1-slot
        if a.ru_auto and slow and h > 360:
            height, stream = max(360, h//2), None
    return 0
