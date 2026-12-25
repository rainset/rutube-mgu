"""Проверка адаптера RUTUBE на локальных сегментах без сети."""
import io
import json
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import rutube
import ytfetch as rt

VID = '1'*32
BASE = 'https://test.rtbcdn.ru/'


class TestRu(unittest.TestCase):
    def test_denied(self):
        for url in ['https://rutube.ru.example.org/', 'http://rutube.ru/', 'https://localhost/', 'https://a@rutube.ru/']:
            with self.assertRaises(ValueError):
                rutube.checked(url)
        with patch.object(rutube, 'read', return_value=(b'{"acl_access":{"allowed":false}}', BASE)):
            with self.assertRaises(ValueError):
                rutube.playlist(VID, 360)
        with self.assertRaises(ValueError):
            list(rutube.samples(b'bad'))

    def test_live(self):
        info = dict(video_id=VID, acl_access={'allowed': True}, is_licensed=True,
                    live_streams={'hls': [{'url': BASE+'master'}]})
        master = ('#EXTM3U\n#EXT-X-STREAM-INF:RESOLUTION=640x360,CODECS="avc1.64001f,mp4a.40.2"\nsd\n'
                  '#EXT-X-STREAM-INF:RESOLUTION=1280x720,CODECS="avc1.64001f,mp4a.40.2"\nhd')
        def manifest(seq):
            return '#EXTM3U\n#EXT-X-MEDIA-SEQUENCE:%d\n'%seq + ''.join('#EXTINF:4,\n%d.ts\n'%n for n in range(seq, seq+6))
        def fake(url):
            if 'play/options' in url:
                return json.dumps(info).encode(), url
            return (master if url.endswith('master') else manifest(10)).encode(), url
        with patch.object(rutube, 'read', side_effect=fake):
            meta, w, h, stream = rutube.playlist(VID, 480)
            self.assertEqual((meta['duration_s'], w, h, stream.seq), (0, 640, 360, 10))
            self.assertEqual(rutube.live_batch(stream, None)[1], 2)
            self.assertEqual(rutube.playlist(VID, 720)[1], 1280)
            for field in ('is_paid', 'is_private', 'is_hidden', 'is_adult'):
                info[field] = True
                with self.assertRaises(ValueError):
                    rutube.playlist(VID, 720)
                del info[field]
            info['drm_token'] = 'locked'
            with self.assertRaises(ValueError):
                rutube.playlist(VID, 720)
        with patch.object(rutube, 'read', return_value=(manifest(25).encode(), BASE)):
            latest, i = rutube.live_batch(stream, 14)
            self.assertEqual(latest.items[i][1], BASE+'27.ts')
        with patch.object(rutube, 'read', return_value=((manifest(30)+'#EXT-X-KEY:METHOD=AES-128').encode(), BASE)):
            with self.assertRaises(ValueError):
                rutube.media(BASE)

    def test_play(self):
        with tempfile.TemporaryDirectory() as tmp:
            d = Path(tmp)
            subprocess.run(['ffmpeg', '-loglevel', 'error', '-f', 'lavfi', '-i', 'testsrc2=s=320x180:r=25',
                            '-f', 'lavfi', '-i', 'anullsrc=r=48000:cl=stereo', '-t', '4', '-c:v', 'libx264',
                            '-g', '50', '-c:a', 'aac', '-f', 'hls', '-hls_time', '2', 'clip.m3u8'], cwd=d, check=True)
            info = dict(video_id=VID, acl_access={'allowed': True}, is_licensed=True, duration=4000, title='Тест', video_balancer={'m3u8': BASE+'master'})
            def fake(url, limit=None):
                if 'play/options' in url:
                    return json.dumps(info).encode(), url
                if url == BASE+'master':
                    return b'#EXTM3U\n#EXT-X-STREAM-INF:RESOLUTION=320x180,CODECS="avc1.4d400c, mp4a.40.2"\nclip.m3u8', url
                return (d/url.split('/')[-1]).read_bytes(), url
            requests = []
            def respond(req, timeout):
                requests.append(req.full_url)
                data, url = fake(req.full_url)
                response = io.BytesIO(data)
                response.url = url
                return response
            with patch('urllib.request.build_opener') as opener, patch.object(rt, 'emit') as emit, patch.object(rt, 'fail', self.fail):
                opener.return_value.open.side_effect = respond
                args = ['fetch', '--cache-dir', tmp, '--height', '360', '--stream', '30000,0', '--video-dir', tmp]
                def advance():
                    self.assertEqual(emit.call_args.kwargs['ev'], 'ru_window')
                    self.assertEqual(emit.call_args.kwargs['end'], 2000)
                    self.assertNotIn(BASE+'clip1.ts', requests)
                    return 'next\n'
                with patch('sys.stdin.readline', side_effect=advance):
                    self.assertEqual(rt.main(args + ['--', VID, tmp]), 0)
                self.assertEqual(emit.call_args.kwargs, dict(ev='ru_window', slot=1, start=2000, end=4000, total=4000))
                for slot in ('0', '1'):
                    folder = d/slot
                    self.assertEqual(rt.validate(folder/'index.bin', folder/'video.h264'), 50)
                    for name in ('audio.m4a', 'video.h264'):
                        subprocess.run(['ffmpeg', '-v', 'error', '-xerror', '-i', name, '-f', 'null', '-'], cwd=folder, check=True)
                    duration = subprocess.check_output(['ffprobe', '-v', 'error', '-show_entries', 'format=duration', '-of', 'csv=p=0', 'audio.m4a'], cwd=folder)
                    self.assertAlmostEqual(float(duration), 2, delta=0.15)
                requests.clear()
                self.assertEqual(rt.main(args + ['--start-ms', '2500', '--', VID, tmp]), 0)
                self.assertNotIn(BASE+'clip0.ts', requests)
                self.assertEqual(emit.call_args.kwargs['start'], 2000)


if __name__ == '__main__':
    unittest.main()
