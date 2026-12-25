# SPDX-License-Identifier: GPL-3.0-or-later
"""Сравнение двух обработчиков одних и тех же 66 секунд H.264/AAC без сети."""
import json, os, subprocess as sp, sys, tempfile, time
from pathlib import Path
from statistics import median

d = Path(__file__).resolve().parents[1]
vid = "a"*32
old = Path("dist/rust-bench/old/files").resolve()
sys.path.insert(0, str(old))
import ytfetch

def python_worker(root):
    import rutube
    from types import SimpleNamespace
    media = rutube.Media("test", 0, [(2000, str(root/f"clip{i}.ts"), False) for i in range(33)], True)
    rutube.playlist = lambda *_: (dict(title="Test", id=vid, channel="", duration_s=66), 640, 360, media)
    rutube.read = lambda url, _: (Path(url).read_bytes(), url)
    rutube.fetch_ru(SimpleNamespace(stream=True, video_dir=root/vid, height=360, start_ms=0, ru_auto=False, id=vid), ytfetch)

def run(root, rust):
    folder = root/vid
    cmd = [d/"rust/target/release/ru-test", "stream", vid, folder, "360", "0", "fixed"] if rust else [sys.executable, __file__, root]
    start = time.perf_counter_ns()
    with sp.Popen(cmd, stdin=sp.PIPE, stdout=sp.PIPE, env=dict(os.environ, RU_FIXTURES=str(root))) as p:
        try:
            assert json.loads(p.stdout.readline())["ev"] == "meta"
            times = []
            for slot, end in enumerate((2000,32000,62000,66000)):
                ev = json.loads(p.stdout.readline())
                now = time.perf_counter_ns()
                assert ev["ev"] == "ru_window" and ev["end"] == end and ev["slot"] == slot%2, ev
                times.append((now-start)/1e6)
                if slot == 1:
                    rss = int(sp.check_output(["ps","-o","rss=","-p",str(p.pid)]))/1024
                    f = folder/"1"
                    ytfetch.validate(f/"index.bin", f/"video.h264")
                    for name, codec in (("audio.m4a","aac"),("video.h264","h264")):
                        assert sp.check_output(["ffprobe","-v","error","-show_entries","stream=codec_name","-of","csv=p=0",f/name]).strip().decode()==codec
                if end < 66000:
                    start = time.perf_counter_ns()
                    p.stdin.write(b"next\n")
                    p.stdin.flush()
            assert p.wait(timeout=5) == 0
            return times[0], sum(times), rss
        finally:
            if p.poll() is None:
                p.kill()

if __name__ == "__main__":
    if len(sys.argv)>1:
        python_worker(Path(sys.argv[1]))
    else:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            (root/vid).mkdir()
            sp.run(["ffmpeg","-v","error","-f","lavfi","-i","testsrc2=s=640x360:r=25","-f","lavfi","-i","anullsrc=r=48000:cl=stereo","-t","66","-c:v","libx264","-preset","veryfast","-g","50","-c:a","aac","-f","hls","-hls_time","2","clip.m3u8"],cwd=root,check=True)
            data = [[],[]]
            for j in range(8):
                for i in (j%2,1-j%2):
                    data[i].append(run(root,i))
            for name,vals in zip(["Python","Rust"],data):
                print(name,"first_ms, total_ms, rss_MiB",[round(median(v),2) for v in zip(*vals[1:])])
