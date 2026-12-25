'use strict';
// Настоящий процесс обработки HLS. Сеть и устройства BMW заменены локальными данными.
const { Daemon } = require('../ytd');
const assert = require('assert');
const fs = require('fs'), os = require('os'), path = require('path'), cp = require('child_process');
const root = fs.mkdtempSync(path.join(os.tmpdir(), 'ru-stream-'));
const id = 'a'.repeat(32);
const d = new Daemon({ noSetuid: true, resume: false, cacheDir: path.join(root, 'cache'), stateDir: root, log: () => {} });
const audio = [], clocks = [], seeks = [];
d.ram = path.join(root, 'ram');
fs.mkdirSync(d.ram);
fs.mkdirSync(d.opts.cacheDir);
d.readyResolve();
d.audio = { release: async () => {}, play: async f => { assert(fs.statSync(f).size > 0); audio.push(f); },
    seek: async ms => seeks.push(ms) };
d.spawnYtdec = () => assert(fs.statSync(path.join(d.cur.vdir, 'video.h264')).size > 0);
d.toYtdec = line => clocks.push(line);
d.spawnJob = args => cp.spawn('python3', ['-c', `
import sys, pathlib, ytfetch, rutube, runpy
root = pathlib.Path(sys.argv.pop(1))
broadcast = sys.argv[-2] == 'b'*32
def fragments(start, stop, ended=False):
    return rutube.Media('mock', start, [(2000, str(root/('clip%d.ts'%i)), False) for i in range(start,stop)], ended)
updates = iter([fragments(4,16), fragments(8,20), fragments(12,24,True), fragments(12,24,True)])
def refresh(url):
    if not (root/'retried').exists():
        (root/'retried').touch()
        raise TimeoutError('uplink')
    return next(updates)
rutube.media = refresh
def playlist(vid, height):
    if broadcast:
        if (root/'retried').exists():
            assert height == 360
        return dict(id=vid, title='Live', duration_s=0, channel=''), 160, 90, fragments(0,12)
    return dict(id=vid, title='Test', duration_s=66, channel=''), 160, 90, fragments(0,33,True)
rutube.playlist = playlist
rutube.read = lambda url, limit: (pathlib.Path(url).read_bytes(), url)
runpy.run_path = lambda path: vars(rutube)
sys.exit(ytfetch.main())
`, root, ...args], { cwd: path.join(__dirname, '..') });
async function until(test) {
    for (let i = 0; i < 300; i++) {
        if (test()) return;
        await new Promise(resolve => setTimeout(resolve, 10));
    }
    throw new Error(d.state + ' ' + d.ring.slice(-3));
}
(async () => {
    cp.execFileSync('ffmpeg', ['-loglevel', 'error', '-f', 'lavfi', '-i', 'color=s=160x90:r=25',
        '-f', 'lavfi', '-i', 'anullsrc=r=48000:cl=stereo', '-t', '66', '-c:v', 'libx264', '-g', '50',
        '-c:a', 'aac', '-f', 'hls', '-hls_time', '2', 'clip.m3u8'], { cwd: root });
    if (process.env.RU_TEST_CORE) {
        d.opts.core = path.resolve(process.env.RU_TEST_CORE);
        assert(d.canUseCore());
        d.spawnFetchUid = (cmd, args) => cp.spawn(cmd[0], args, { env: { RU_FIXTURES: root } });
        d.spawnJob = () => { throw Error('Rust required'); };
    }
    await d.play(id, '800x480');
    assert.strictEqual(d.state, 'playing', d.ring.join('\n'));
    for (const end of [2000, 32000, 62000, 66000]) {
        assert.strictEqual(d.cur.ru.end, end);
        d.onPlayerState('PLAYER_STATE_PLAY');
        d.onTime({ elapsed: 100, total: end - d.cur.ru.start });
        assert.strictEqual(d.elapsed, d.cur.ru.start + 100);
        assert.strictEqual(d.total, 66000);
        assert(clocks.at(-1).startsWith('clock 100 '));
        await d.seek(d.cur.ru.start + 500);
        assert.strictEqual(seeks.at(-1), 500);
        d.onTime({ elapsed: end - d.cur.ru.start - 100, total: end - d.cur.ru.start });
        d.onPlayerState('PLAYER_STATE_STOP');
        await until(() => end === 66000 ? !d.cur : d.ticking && d.cur.ru.start === end);
    }
    assert.deepStrictEqual(audio.map(f => path.relative(d.ram, f)), [0, 1, 0, 1].map(n => id + '/' + n + '/audio.m4a'));
    assert.deepStrictEqual(fs.readdirSync(d.ram), []);
    await d.play(id, '800x480');
    d.onTime({ elapsed: 100, total: 2000 });
    await d.seek(40500);
    assert.strictEqual(d.cur.ru.start, 40000);
    d.onTime({ elapsed: 100, total: 2000 });
    assert.strictEqual(seeks.at(-1), 500);
    await d.stop('idle');
    assert.deepStrictEqual(fs.readdirSync(d.ram), []);
    assert(!fs.existsSync(path.join(d.opts.cacheDir, id)));
    const events = [];
    d.emit = m => events.push(m);
    await d.play('b'.repeat(32), '800x480', false, 45000, 'auto');
    assert(d.cur.ruLive && d.cur.ru.start === 0, d.ring.join('\n'));
    const before = seeks.length;
    for (let n = 0; n < 5; n++) {
        assert.strictEqual(d.cur.ru.start, n*8000);
        d.onPlayerState('PLAYER_STATE_PLAY');
        d.onTime({ elapsed: 100, total: 8000 });
        await d.seek(24000);
        assert.strictEqual(seeks.length, before);
        assert.strictEqual(d.total, 0);
        d.onTime({ elapsed: 7900, total: 8000 });
        d.onPlayerState('PLAYER_STATE_STOP');
        await until(() => n === 4 ? !d.cur : d.ticking && d.cur.ru.start === (n+1)*8000);
    }
    assert(events.some(e => e.ev === 'state' && e.live && e.state === 'playing'));
    assert(events.some(e => e.ev === 'retry' && e.n === 1));
    assert.strictEqual(events.filter(e => e.state === 'ended').length, 1);
    assert.deepStrictEqual(fs.readdirSync(d.ram), []);
    console.log('RUTUBE stream + live OK');
})().catch(e => { console.error(e); process.exitCode = 1; }).finally(async () => {
    await d.stopFetch();
    fs.rmSync(root, { recursive: true, force: true });
});
