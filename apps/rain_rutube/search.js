'use strict';
// История хранится на устройстве. Строки поиска не участвуют в сетке видео.
const fs = require('fs');

const MAX = 10;

module.exports = function searchPage(o) {
    const { settings, model, t } = o;
    const clean = (a) => (Array.isArray(a) ? a.filter((s) => typeof s === 'string' && s.trim()).slice(0, MAX) : null);
    // first run with this version: the list 0.4 kept in recent.json (data dir), once
    let list = clean(settings.get('recent'));
    if (!list) {
        try { list = clean(JSON.parse(fs.readFileSync(o.legacy, 'utf8'))); } catch (e) { list = null; }
        list = list || [];
        if (list.length) settings.set('recent', list);
        try { fs.unlinkSync(o.legacy); } catch (e) { /* none */ }   // (no old searches left behind a Clear)
    }
    const save = () => settings.set('recent', list.slice());
    function add(q) {
        list = [q].concat(list.filter((s) => s.toLowerCase() !== q.toLowerCase())).slice(0, MAX);
        save();
    }
    function clear() { list = []; save(); }

    function sections(shown, landing) {
        const type = { id: '::type', title: t('Type a search'), sub: o.moving() ? t('Typing works only while parked') : t('Opens the keyboard'), act: o.type };
        const menu = { id: '::menu', title: t('Menu'), act: o.menu };
        const out = [{ searchRow: 'bar', items: [type, menu] }];
        if (landing || !model.q) {
            if (list.length) {
                out.push({ searchRow: 'history', items: [{ id: '::clear', title: 'Очистить историю', act: () => { clear(); o.changed(); } }] });
                list.forEach((q, i) => out.push({ searchRow: 'recent', items: [{ id: '::recent' + i, title: q, act: () => o.run(q) }] }));
            } else out.push({ searchRow: 'empty', items: [] });
            return out;
        }
        const q = model.q;
        if (model.searching) out.push({ title: o.message('Searching "{query}"...', { query: q }), items: [] });
        else if (model.searchError) out.push({ title: t('Search: ') + o.whole(model.searchError), sub: t('Try again from Search'), items: [] });
        else if (q && !model.results.length) out.push({ title: o.message('Nothing found for "{query}"', { query: q }), sub: t('Try other words'), items: [] });
        else if (q) out.push({ title: o.message('Results for “{query}”', { query: q }), items: shown(model.results), grid: true });
        return out;
    }
    return { add, clear, sections, list: () => list, MAX };
};
