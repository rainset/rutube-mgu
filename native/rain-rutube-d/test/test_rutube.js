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
    for (const prefix of ['', 'ру', 'RU', 'rutube']) {
        const q = (prefix + ' тест & BMW').trim();
        const event = await service.search(q);
        assert.strictEqual(event.q, q);
        assert.deepStrictEqual(event.items, [{ id, title: 'BMW', channel: 'Автор', duration_s: 36, meta: ['RUTUBE'] }]);
    }
    assert.deepStrictEqual((await service.related(id)).items, []);
    const video = { id, title: 'Тест', duration: 31 };
    const page = (resources) => ({ status: 200, body: '<script>window.reduxState = ' +
        JSON.stringify({ feed: { resources } }) + ';</script>' });
    service.fetch = async () => page([
        { name: 'Подписки', extra_params: { authorized: true }, items: [video] },
        { name: 'Пусто', items: [] },
        { name: 'Shorts', items: [video, { id, is_adult: true, duration: 5 }] },
        { name: 'Кино', items: [{ ...video, duration: 2000 }] }
    ]);
    const home = await service.homeRu();
    assert.deepStrictEqual(home.shelves.map(x => x.title), ['Shorts', 'Кино']);
    assert.strictEqual(home.items.length, 2);
    assert(home.items[1].webOnly);
    assert.strictEqual((await service.homeRu('section', 'shorts')).items.length, 1);
    service.fetch = async (req) => {
        assert.strictEqual(req.url, 'https://rutube.ru/feeds/live/');
        return page([{ items: [{ tab_name: 'ТВ', childs: [{ id, is_livestream: true }] }] }]);
    };
    const tv = await service.homeRu('section', 'live');
    assert(tv.items[0].webOnly && tv.items[0].live);
    assert((await service.homeRu('section', '../test')).error);
    service.fetch = async () => ({ status: 503 });
    assert((await service.homeRu()).error);
    assert.strictEqual((await service.search('ru BMW')).ev, 'error');
    console.log('RUTUBE OK');
})().catch((err) => { console.error(err); process.exitCode = 1; });
