'use strict';
// SPDX-License-Identifier: GPL-3.0-or-later
// В эмуляторе Rust получает те же команды и данные, что и на ID7.
// Картинку и звук на Mac выводит встроенный веб-плеер RUTUBE.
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
