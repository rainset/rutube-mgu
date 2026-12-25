'use strict';
// Показываем изменения серии один раз после обновления.
const NOTES = {
    '0.1': ['Search videos'],
    '0.2': ['Video while driving'],
};
const TITLE = 'What\'s new in RuTube {version}';

const series = (v) => String(v).split('.').slice(0, 2).join('.');
/**
 * What to show at this start: { show: series with notes, or null; seen: the series to remember }. seen: the series
 * remembered last time (undefined: none yet); existed: the app had saved settings before this start (an update).
 */
function due(seen, existed, version) {
    const now = series(version);
    if (seen === now || (seen === undefined && !existed)) return { show: null, seen: now };
    return { show: NOTES[now] ? now : null, seen: now };
}

module.exports = { NOTES, TITLE, series, due };
