#!/usr/bin/env python3
"""Live check of ytfetch.py fetch --subs against YouTube (the check video, 3:33), on a computer:
--subs en must give captions.json with more than 50 cues and one captions event {ev, n, lang, kind}, with no caption
text on stderr; --subs fr (a translation, which YouTube answered with 429 on 2026-12-17) is reported, never failed
on; without --subs, no captions.json and no captions event. The fr run asks --stream: which path ran (stream, or
spill to the whole fetch, as on a Mac without hole punching) is printed. The prefetch route: extract's info file
must carry rt_captions (no xpe/xpv URL), and fetch --info with it --subs en must give captions too.

    python3 -I test/live_captions.py $PWD/ytfetch.py /abs/ytdlp.pyz --work /abs/scratch/dir [--height 360]

Needs the network, Node.js and the yt-dlp zipapp (absolute paths: ytfetch runs in /). Its files go to a new folder
in --work (kept, for a look).
It ends with LIVE CAPTIONS CHECK: PASS or FAIL.
"""
import argparse, json, os, shutil, subprocess, sys, tempfile, urllib.parse

ID = 'dQw4w9WgXcQ'


def fetch(a, out, extra, cmd='fetch'):
    if cmd == 'fetch':
        os.makedirs(out)
    p = subprocess.run([sys.executable, '-I', a.ytfetch, cmd, ID, out, '--cache-dir', os.path.join(a.work, 'cache'),
                        '--pyz', a.pyz, '--node', shutil.which('node'), '--lease', os.path.join(a.work, 'lease.json'),
                        '--height', str(a.height)] + extra, stdin=subprocess.DEVNULL, capture_output=True, text=True,
                       cwd='/', timeout=600)
    evs = [json.loads(x) for x in p.stdout.splitlines() if x.startswith('{')]
    caps = None
    if os.path.exists(os.path.join(out, 'captions.json')):
        with open(os.path.join(out, 'captions.json'), 'rb') as f:
            caps = json.loads(f.read().decode('utf-8'))
    return p.returncode, evs, p.stderr, caps


def report(name, rc, evs, err, caps):
    ce = [e for e in evs if e['ev'] == 'captions']
    path = next((e['ev'] for e in evs if e['ev'] in ('stream', 'spill')), 'whole')
    print('%s: exit %d, path %s, captions events %s, file %s' % (
        name, rc, path, ce, caps and {'lang': caps['lang'], 'kind': caps['kind'], 'cues': len(caps['cues'])}))
    print('  stderr captions lines:', [x for x in err.splitlines() if x.startswith('captions')])
    leaked = bool(caps) and any(c[2] in err for c in caps['cues'] if len(c[2]) > 8)
    if leaked:
        print('  CAPTION TEXT ON STDERR')
    if rc != 0:
        print(err[-2000:])
    return ce, leaked


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('ytfetch')
    ap.add_argument('pyz')
    ap.add_argument('--work', required=True, help='an absolute scratch folder: a new folder is made in it')
    ap.add_argument('--height', type=int, default=360)
    a = ap.parse_args()
    a.work = tempfile.mkdtemp(prefix='rt-captions-', dir=a.work)
    print('work folder:', a.work)
    os.makedirs(os.path.join(a.work, 'cache'))
    with open(os.path.join(a.work, 'lease.json'), 'w') as f:
        json.dump({'dns': ['1.1.1.1']}, f)

    rc, evs, err, caps = fetch(a, os.path.join(a.work, 'en'), ['--subs', 'en'])
    ce, leaked = report('--subs en', rc, evs, err, caps)
    good = (rc == 0 and caps is not None and len(caps['cues']) > 50 and not leaked
            and [sorted(e) for e in ce] == [['ev', 'kind', 'lang', 'n']] and ce[0]['n'] == len(caps['cues'])
            and evs[-1] == {'ev': 'done'} and all(c[0] < c[1] for c in caps['cues'])
            and [c[0] for c in caps['cues']] == sorted(c[0] for c in caps['cues']))

    rc2, evs2, err2, caps2 = fetch(a, os.path.join(a.work, 'fr'), ['--subs', 'fr', '--stream', '60000,10000'])
    _, leaked2 = report('--subs fr --stream (reported only)', rc2, evs2, err2, caps2)
    good = good and rc2 == 0 and not leaked2

    rc3, evs3, err3, caps3 = fetch(a, os.path.join(a.work, 'off'), [])
    report('no --subs', rc3, evs3, err3, caps3)
    good = good and rc3 == 0 and caps3 is None and not any(e['ev'] == 'captions' for e in evs3)

    info = os.path.join(a.work, 'info', 'x.json')
    rc4, _, err4, _ = fetch(a, info, [], cmd='extract')
    tracks = []
    if rc4 == 0:
        with open(info) as f:
            tracks = json.load(f).get('rt_captions')
    print('extract: exit %d, rt_captions %s' % (rc4, [(t.get('languageCode'), t.get('kind')) for t in tracks or []]))
    exps = [e for t in tracks or [] for e in urllib.parse.parse_qs(urllib.parse.urlsplit(t['baseUrl']).query).get('exp', [])]
    good = good and rc4 == 0 and isinstance(tracks, list) and tracks and not any('xpe' in e or 'xpv' in e for e in exps)
    rc5, evs5, err5, caps5 = fetch(a, os.path.join(a.work, 'info-en'), ['--subs', 'en', '--info', info])
    report('--info --subs en', rc5, evs5, err5, caps5)
    good = good and rc5 == 0 and caps5 is not None and len(caps5['cues']) > 50
    print('LIVE CAPTIONS CHECK:', 'PASS' if good else 'FAIL')
    sys.exit(0 if good else 1)


if __name__ == '__main__':
    main()
