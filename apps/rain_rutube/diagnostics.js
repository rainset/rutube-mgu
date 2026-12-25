'use strict';

module.exports = function diagnostics(o) {
    const { C, model, fit, W, H } = o;
    const text = { literal: true }, bold = { literal: true, font: 'bold' };
    let data = null, tab = 0, page = 0, confirm = false, updated = 0;
    const request = clear => {
        if (model.can('ru_diag')) model.send({ cmd: 'ru_diag', clear: !!clear });
    };
    const reset = () => { data = null; tab = page = updated = 0; confirm = false; };
    const mb = n => !Number.isFinite(n) ? '—' : (n / 1048576).toFixed(n && n < 10485760 ? 1 : 0) + ' МиБ';
    const states = { idle: 'Ожидание', playing: 'Воспроизведение', preparing: 'Подготовка', paused: 'Пауза', error: 'Ошибка', ended: 'Завершено' };
    function draw(cv) {
        if (!model.connected) return o.say(cv, 'Нет связи с сервисом RuTube');
        if (!model.can('ru_diag')) return o.say(cv, 'Обновите RuTube service', 'Для диагностики нужна версия 0.1.2 или новее');
        if (!data) return o.say(cv, 'Получаем данные…');
        const x = o.X0, y = o.TOP, bottom = H + (cv.own ? cv.extra : 0) - 16;
        const left = x + 468, right = W - 28, width = right - left;
        const button = (key, label, bx, by, w, run, active, danger) => {
            const id = 'diag:' + key, focus = o.focus() === id;
            cv.roundRect(bx, by, w, 56, 14, danger ? '#9a1933' : active ? '#394557' : C.card);
            if (focus) cv.strokeRoundRect(bx, by, w, 56, 14, 3, '#ffffff');
            cv.text(label, bx+w/2, by+36, 22, active ? C.cyan : C.text, { literal: true, align: 'center', font: 'bold' });
            if (cv.own) cv.target(bx, by, w, 56, run, id, 14);
        };
        cv.text('Диагностика', x, y+39, 32, C.text, bold);
        cv.text('Журналы', left, y+39, 30, C.text, bold);
        cv.text('RuTube ' + o.version + '   /   Сервис ' + data.version, right, y+37, 21, C.dim, { literal: true, align: 'right' });
        cv.roundRect(x, y+66, 438, bottom-y-66, 18, '#1b1f28');
        const stats = [['Память Linux', mb(data.total)], ['Доступно', mb(data.available)], ['Сервис RSS', mb(data.service)],
            ['Загрузчик RSS', mb(data.fetcher)], ['Декодер RSS', mb(data.decoder)],
            ['Буфер', data.limit ? mb(data.buffer) + ' / ' + mb(data.limit) : 'Недоступен'], ['Плеер', states[data.state] || '—']];
        const pitch = (bottom-y-86) / stats.length;
        stats.forEach(([label, value], i) => {
            const cy = y+84+pitch*(i+0.5);
            cv.text(label, x+20, cy, 22, C.dim, text);
            cv.text(value, x+418, cy, 22, i === 1 ? C.cyan : C.text, { literal: true, align: 'right', font: 'bold' });
        });
        if (confirm) {
            cv.text('Очистить все журналы RuTube?', left, y+155, 30, C.text, bold);
            cv.text('Записи сервиса, декодера и звука будут удалены.', left, y+210, 23, C.dim, text);
            button('cancel', 'Отмена', left, y+266, 192, () => { confirm = false; });
            button('confirm', 'Удалить записи', left+210, y+266, 240, () => { confirm = false; request(true); }, false, true);
            return;
        }
        ['Сервис', 'Декодер', 'Звук'].forEach((label, i) => button('tab'+i, label, left+i*168, y+66, 156,
            () => { tab = i; page = 0; request(); }, tab === i));
        button('clear', 'Очистить логи', right-212, y+66, 212, () => { confirm = true; });
        const rows = data.logs[tab], count = Math.max(1, Math.floor((bottom-y-210)/36));
        const pages = Math.max(1, Math.ceil(rows.length/count));
        page = Math.min(page, pages-1);
        rows.slice(page*count, (page+1)*count).forEach((line, i) => {
            const s = line.replace(/^\d{4}-\d\d-\d\dT(\d\d:\d\d:\d\d)\.\d+Z /, '$1  ');
            cv.text(fit(cv, s, 21, width, text), left, y+162+i*36, 21, /error|fail|ошиб/i.test(s) ? '#ff98a7' : C.text, text);
        });
        if (!rows.length) cv.text('Журнал пуст', left, y+176, 24, C.dim, text);
        const status = data.error || (Date.now()-updated > 8000 ? 'Данные устарели' : 'Обновление каждые 3 с');
        cv.text(status, left, bottom-19, 20, data.error ? C.amber : C.dim, text);
        if (pages > 1) {
            if (page) button('new', 'Новее', right-398, bottom-56, 138, () => { page--; });
            cv.text((page+1)+' / '+pages, right-234, bottom-19, 21, C.dim, text);
            if (page+1 < pages) button('old', 'Старее', right-142, bottom-56, 142, () => { page++; });
        }
    }
    return { draw, reset, request, back() { if (!confirm) return false; confirm = false; return true; },
        receive(m) {
            if (m.cleared) { page = 0; o.flash('Журналы RuTube очищены'); }
            if (data && page && !m.cleared) m.logs = data.logs;
            data = m; updated = Date.now();
        } };
};
