'use strict';
// SPDX-License-Identifier: GPL-3.0-or-later
// Тот же JSON-протокол. Ответы сети читаются с диска в обеих версиях.
const fs = require('fs'), path = require('path'), readline = require('readline');
const { Daemon } = require(path.resolve(process.argv[2], 'ytd.js'));
const dir = process.env.RU_FIXTURES;
const d = new Daemon({ noSetuid: true, cacheDir: dir, logDir: dir, stateDir: dir, log: () => {} });
if (process.argv[3]) {
    d.opts.core = process.argv[3];
    d.proxyEnv = () => ({ RU_FIXTURES: dir });
    d.proxySetting = () => null;
    if (!d.canUseCore()) throw Error('Нет тестового ядра');
}
d.fetch = async req => {
    const file = { '/': 'home', '/categories/': 'catalog', '/feeds/kids/': 'kids', '/feeds/live/': 'live' }[new URL(req.url).pathname];
    return { status: 200, body: fs.readFileSync(path.join(dir, file ? file + '.html' : 'search.json'), 'utf8') };
};
d.emit = o => {
    if (d.ruCore) o.workerPid = d.ruCore.pid;
    process.stdout.write(JSON.stringify(o) + '\n');
};
readline.createInterface({ input: process.stdin }).on('line', line => {
    const m = JSON.parse(line);
    if (m.cmd === 'hello') return d.emit({ ev: 'hello' });
    d.onLine(line);
});
