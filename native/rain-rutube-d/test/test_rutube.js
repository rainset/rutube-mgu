'use strict';
const assert = require('assert');
const { Daemon } = require('../ytd');
const id = 'ab'.repeat(16);
const service = Object.create(Daemon.prototype);
service.log = () => {};
service.emit = (event) => event;
service.fetch = async (req) => {
    assert.strictEqual(req.headers.Authorization, undefined);
    assert.strictEqual(new URL(req.url).searchParams.get('query'), 'тест & BMW');
    return { status: 200, body: JSON.stringify({ results: [
        { id, title: 'BMW', duration: 36, author: { name: 'Автор' } },
        { id, is_adult: true, duration: 20 }, { id: '../test', duration: 20 }, { id, duration: 0 }
    ] }) };
};
(async () => {
    for (const prefix of ['ру', 'RU', 'rutube']) {
        const q = prefix + ' тест & BMW';
        const event = await service.search(q);
        assert.strictEqual(event.q, q);
        assert.deepStrictEqual(event.items, [{ id, title: 'BMW', channel: 'Автор', duration_s: 36, meta: ['RUTUBE'] }]);
    }
    assert.deepStrictEqual((await service.related(id)).items, []);
    service.fetch = async () => ({ status: 503 });
    assert.strictEqual((await service.search('ru BMW')).ev, 'error');
    console.log('RUTUBE OK');
})().catch((err) => { console.error(err); process.exitCode = 1; });
