'use strict';
const assert = require('assert');
const { Daemon } = require('../ytd');
const { Model } = require('../../../apps/rain_rutube/yt');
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
    assert(!home.items[1].webOnly);
    assert(!service.ruItems([{ ...video, is_licensed: true }], 1)[0].webOnly);
    const shorts = await service.homeRu('section', 'shorts');
    assert.strictEqual(shorts.items.length, 1);
    assert.strictEqual(shorts.shelves[0].shorts, true);
    const sent = [];
    const model = new Model((msg) => sent.push(msg));
    model.setConnected(true);
    model.onMsg(home);
    assert(model.feeds.home.shelves[0].shorts && !model.feeds.home.shelves[0].grid);
    assert(!model.feeds.home.shelves[1].shorts);
    model.feed('section', 'shorts');
    model.onMsg(shorts);
    assert(model.feeds.section.shelves[0].grid);
    const section = model.feeds.section;
    model.setConnected(false);
    model.setConnected(true);
    assert(!sent.some(m => m.cmd === 'auth_status'));
    assert.strictEqual(model.feeds.section, section);
    model.onMsg({ ev: 'auth', state: 'signed_out' });
    assert.strictEqual(model.feeds.section.items[0].id, id);
    assert(model.feeds.home.shelves.length);
    // У одного ролика в поиске и Shorts разные обложки, даже если длина RGBA одинакова.
    service.thumbData = async (key, portrait) => Buffer.alloc(230400, portrait ? 1 : 2);
    for (const portrait of [true, false]) {
        assert(model.wantThumb(id, portrait));
        const request = sent.pop();
        assert.strictEqual(!!request.portrait, portrait);
        model.onMsg(await service.thumb(request.id, request.portrait));
        assert(!model.wantThumb(id, portrait));
    }
    const tall = model.thumbs['shorts:' + id], wide = model.thumbs[id];
    assert.deepStrictEqual([tall.w, tall.h, tall.buf[0]], [180, 320, 1]);
    assert.deepStrictEqual([wide.w, wide.h, wide.buf[0]], [320, 180, 2]);
    assert.strictEqual(model.pending.size, 0);
    service.fetch = async (req) => {
        assert.strictEqual(req.url, 'https://rutube.ru/feeds/live/');
        return page([{ items: [{ tab_name: 'ТВ', childs: [{ id, is_livestream: true }] }] }]);
    };
    const tv = await service.homeRu('section', 'live');
    assert(!tv.items[0].webOnly && tv.items[0].live);
    model.onMsg({ ev: 'state', state: 'playing', id, live: true });
    assert(model.broadcast && !model.seekTo(5000));
    model.onMsg({ ev: 'state', state: 'playing', id });
    assert(!model.broadcast);
    assert((await service.homeRu('section', '../test')).error);
    service.fetch = async () => ({ status: 503 });
    assert((await service.homeRu()).error);
    assert.strictEqual((await service.search('ru BMW')).ev, 'error');
    console.log('RUTUBE OK');
})().catch((err) => { console.error(err); process.exitCode = 1; });
