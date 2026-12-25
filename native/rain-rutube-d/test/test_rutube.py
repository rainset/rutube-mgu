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

    def test_play(self):
        with tempfile.TemporaryDirectory() as tmp:
            d = Path(tmp)
            subprocess.run(['ffmpeg', '-loglevel', 'error', '-f', 'lavfi', '-i', 'testsrc2=s=320x180:r=25',
                            '-f', 'lavfi', '-i', 'anullsrc=r=48000:cl=stereo', '-t', '4', '-c:v', 'libx264',
                            '-g', '50', '-c:a', 'aac', '-f', 'hls', '-hls_time', '2', 'clip.m3u8'], cwd=d, check=True)
            info = dict(video_id=VID, acl_access={'allowed': True}, duration=4000, title='Тест', video_balancer={'m3u8': BASE+'master'})
            def fake(url, limit=None):
                if 'play/options' in url:
                    return json.dumps(info).encode(), url
                if url == BASE+'master':
                    return b'#EXTM3U\n#EXT-X-STREAM-INF:RESOLUTION=320x180,CODECS="avc1.4d400c, mp4a.40.2"\nclip.m3u8', url
                return (d/url.split('/')[-1]).read_bytes(), url
            def respond(req, timeout):
                data, url = fake(req.full_url)
                response = io.BytesIO(data)
                response.url = url
                return response
            with patch('urllib.request.build_opener') as opener, patch.object(rt, 'emit') as emit, patch.object(rt, 'fail', self.fail):
                opener.return_value.open.side_effect = respond
                self.assertEqual(rt.main(['fetch', '--cache-dir', tmp, '--height', '360', '--', VID, tmp]), 0)
                self.assertEqual([x.kwargs['ev'] for x in emit.call_args_list][-3:], ['audio_ready', 'video', 'done'])
                self.assertEqual(json.loads((d/'meta.json').read_text())['title'], 'Тест')
            self.assertEqual(rt.validate(d/'index.bin', d/'video.h264'), 100)
            for name in ('audio.m4a', 'video.h264'):
                subprocess.run(['ffmpeg', '-v', 'error', '-xerror', '-i', name, '-f', 'null', '-'], cwd=d, check=True)
            duration = subprocess.check_output(['ffprobe', '-v', 'error', '-show_entries', 'format=duration', '-of', 'csv=p=0', 'audio.m4a'], cwd=d)
            self.assertAlmostEqual(float(duration), 4, delta=0.05)


if __name__ == '__main__':
    unittest.main()
