'use strict';
// SPDX-License-Identifier: GPL-3.0-or-later
// В эмуляторе Rust получает те же команды и данные, что и на ID7.
// На Mac браузер воспроизводит H.264/AAC из основного потока RUTUBE.
const net = require('net'), os = require('os'), fs = require('fs'), path = require('path');
const { spawn } = require('child_process');
const readline = require('readline');
const core = path.resolve(__dirname, '../../native/rain-rutube-d/rust/target/release/rutube-core');
module.exports = function (announce) {
    fs.accessSync(core, fs.constants.X_OK);
    const temp = fs.mkdtempSync(path.join(os.tmpdir(), 'ru-'));
    const sock = process.env.MGU_YT_SOCKET = path.join(temp, 'ctl.sock');
    net.createServer(c => {
        const child = spawn(core, [], { stdio: ['pipe', 'pipe', 'pipe'] });
        const logs = [];
        const send = o => { if (!c.destroyed) c.write(JSON.stringify(o) + '\n'); };
        function log(s) { logs.unshift(s); logs.splice(60); console.log(s); }
        log('RuTube Rust · эмулятор Mac');
        child.on('error', () => c.destroy());
        child.on('exit', () => c.destroy());
        child.stdin.on('error', () => c.destroy());
        c.on('error', () => c.destroy());
        c.on('close', () => child.kill());
        child.stderr.on('data', () => log('Не удалось обработать запрос RUTUBE'));
        child.stdout.pipe(c, { end: false });
        readline.createInterface({ input: c }).on('line', line => {
            let m;
            try { m = JSON.parse(line); } catch (_) { return; }
            if (!m || line.length > 16384) return;
            if (['feed', 'catalog', 'search', 'play'].includes(m.cmd)) log('Rust · ' + m.cmd);
            if (['hello', 'feed', 'catalog', 'search', 'thumb', 'ru_diag'].includes(m.cmd)) {
                if (m.cmd === 'ru_diag') {
                    if (m.clear === true) logs.length = 0;
                    m.logs = logs;
                }
                child.stdin.write(JSON.stringify(m) + '\n');
            } else if (m.cmd === 'auth_status') send({ ev: 'auth', state: 'signed_out' });
            else if (m.cmd === 'play' && /^[a-f0-9]{32}$/.test(m.id)) {
                announce({ t: 'ruplay', id: m.id });
                send({ ev: 'state', state: 'idle' });
            }
        });
    }).listen(sock);
};

// Браузер получает только относительные адреса. Источники сегментов выбирает Rust.
const playlists = new Map();
const { execFile } = require('child_process');
module.exports.video = function (req, res, id, index) {
    if (!/^[a-f0-9]{32}$/.test(id) || req.method !== 'GET' ||
        (req.headers['sec-fetch-site'] && req.headers['sec-fetch-site'] !== 'same-origin')) {
        res.writeHead(403).end();
        return;
    }
    res.setHeader('Cache-Control', 'no-store');
    const segment = index !== undefined;
    const url = segment && playlists.get(id)?.get(Number(index));
    if (segment && !url) return res.writeHead(404).end();
    const child = execFile(core, segment ? ['preview-segment'] : ['preview', id],
        { encoding: 'buffer', timeout: 50000, maxBuffer: 16 << 20 }, (err, data) => {
            if (res.destroyed) return;
            if (err) return res.writeHead(502).end();
            if (segment) return res.writeHead(200, { 'Content-Type': 'video/mp2t', 'Content-Length': data.length }).end(data);
            try {
                const { seq, ended, segments } = JSON.parse(data);
                const max = Math.ceil(Math.max(...segments.map(s => s.ms)) / 1000);
                const lines = ['#EXTM3U', '#EXT-X-VERSION:3', '#EXT-X-TARGETDURATION:' + max, '#EXT-X-MEDIA-SEQUENCE:' + seq];
                if (ended) lines.push('#EXT-X-PLAYLIST-TYPE:VOD');
                const urls = new Map();
                segments.forEach((s, i) => {
                    urls.set(seq + i, s.url);
                    if (s.cut) lines.push('#EXT-X-DISCONTINUITY');
                    lines.push('#EXTINF:' + (s.ms / 1000).toFixed(3) + ',', id + '/' + (seq + i) + '.ts');
                });
                if (ended) lines.push('#EXT-X-ENDLIST');
                else for (const [n, old] of playlists.get(id) || []) {
                    if (n < seq && n >= seq - 12) urls.set(n, old);
                }
                playlists.delete(id);
                playlists.set(id, urls);
                if (playlists.size > 8) playlists.delete(playlists.keys().next().value);
                res.writeHead(200, { 'Content-Type': 'application/vnd.apple.mpegurl' }).end(lines.join('\n') + '\n');
            } catch (_) { res.writeHead(502).end(); }
        });
    child.stdin.on('error', () => {});
    child.stdin.end(segment ? url + '\n' : '');
    res.once('close', () => { if (!res.writableEnded) child.kill(); });
};
