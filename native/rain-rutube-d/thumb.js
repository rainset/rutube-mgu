'use strict';
// node22 thumb.js <id> [--lease <path>]: i.ytimg.com's mqdefault.jpg as 320x180 RGBA (230400 bytes) on stdout.
// node22 thumb.js --avatar <url> [--lease <path>]: a commenter's picture (YouTube's image hosts only) as 64x64 RGBA.
// Runs as the fetch uid (env: only the Store's proxy, RT_PROXY; cwd /); the car has no image library, so the JPEG is decoded here.
const https = require('https');
const proxy = require('./proxy.js');
const decode = require('./vendor/jpeg-js/decoder.js');

const W = 320, H = 180, MAX = 2 * 1024 * 1024, TIMEOUT_MS = 8000, AV = 64;
// as ytd.js's AVATAR_RE: https, yt3/yt4.ggpht.com or .googleusercontent.com, a plain path
const AVATAR_RE = /^https:\/\/(yt[34]\.(?:ggpht|googleusercontent)\.com)(\/[\w\-/.=~]{1,300})$/;

// as ytd.js's uplinkLookup (Node 8 there); Node 22's autoSelectFamily asks with {all: true}
function uplinkLookup(leaseFile) {
    let servers = [];
    try { servers = (JSON.parse(require('fs').readFileSync(leaseFile || '/run/mgu-uplink/lease.json', 'utf8')).dns || []).filter((x) => typeof x === 'string'); } catch (e) { /* no lease: system resolver */ }
    if (!servers.length) return undefined;
    const r = new (require('dns').Resolver)();
    r.setServers(servers);
    return function (host, opts, cb) {
        if (typeof opts === 'function') { cb = opts; opts = {}; }
        r.resolve4(host, (e, a) => (e ? cb(e) : opts.all ? cb(null, a.map((address) => ({ address, family: 4 }))) : cb(null, a[0], 4)));
    };
}

// via (proxy.js fromEnv's): the TLS through its tunnel, the name looked up there
function fetchJpeg(host, where, lookup, via) {
    return new Promise((resolve, reject) => {
        if (!via) return ask(null);
        return proxy.connect(via, host, 443, { timeoutMs: TIMEOUT_MS, lookup }, (e, sock) => (e ? reject(e)
            : ask(() => require('tls').connect({ socket: sock, servername: host }))));
        function ask(cc) {
            const o = { host, path: where, lookup, headers: { 'user-agent': 'Mozilla/5.0' } };
            if (cc) Object.assign(o, { port: 443, defaultPort: 443, createConnection: cc });
            const req = https.request(o, (res) => {
                // 404 is YouTube's placeholder for private/removed videos; redirects are not followed
                if (res.statusCode !== 200) { res.resume(); return reject(new Error('http ' + res.statusCode)); }
                const parts = [];
                let n = 0;
                res.on('data', (d) => { n += d.length; if (n > MAX) req.destroy(new Error('body over 2 MB')); else parts.push(d); });
                res.on('end', () => resolve(Buffer.concat(parts)));
                res.on('error', reject);
            });
            req.setTimeout(TIMEOUT_MS, () => req.destroy(new Error('timeout')));
            setTimeout(() => req.destroy(new Error('timeout')), TIMEOUT_MS).unref();
            req.on('error', reject);
            req.end();
        }
    });
}

function thumbRgba(jpeg, w, h) {
    w = w || W; h = h || H;
    const img = decode(jpeg, { useTArray: true, formatAsRGBA: true, maxResolutionInMP: 4, maxMemoryUsageInMB: 64 });
    // У Shorts встречаются и вертикальные JPEG, и горизонтальные с полями по краям.
    // Вписываем центральный кадр в 9:16 без деформации, прочие картинки не меняем.
    const scale = Math.min(img.width / w, img.height / h);
    const sx = w < h ? scale : img.width / w, sy = w < h ? scale : img.height / h;
    const left = (img.width - w * sx) / 2, top = (img.height - h * sy) / 2;
    const out = Buffer.alloc(w * h * 4);
    for (let y = 0; y < h; y++) {
        const row = Math.floor(top + (y + 0.5) * sy) * img.width;
        for (let x = 0; x < w; x++) {
            const s = (row + Math.floor(left + (x + 0.5) * sx)) * 4;
            const d = (y * w + x) * 4;
            out[d] = img.data[s]; out[d + 1] = img.data[s + 1]; out[d + 2] = img.data[s + 2]; out[d + 3] = 255;
        }
    }
    return out;
}

// an avatar URL -> [host, path at 64 px] (its size suffix, "=s88-c-k-...", replaced), or null when not YouTube's
function avatarWhere(u) {
    const m = AVATAR_RE.exec(String(u || ''));
    return m ? [m[1], m[2].replace(/=[swh]\d+[^/]*$/, '') + '=s' + AV + '-c-k-c0x00ffffff-no-rj'] : null;
}

// Значки RUTUBE 24×24. Читаем только координаты контуров, без DOM, скриптов и внешних ресурсов.
function iconRgba(svg) {
    if (svg.length > 32768 || !svg.includes('viewBox="0 0 24 24"')) throw Error('icon format');
    const out = Buffer.alloc(W * H * 4, Buffer.from([34, 38, 48, 255]));
    for (const match of svg.matchAll(/<path\b[^>]*\sd="([^"]+)"/g)) {
        const tokens = match[1].match(/[a-zA-Z]|-?(?:\d*\.)?\d+(?:e[-+]?\d+)?/g) || [];
        const edges = [];
        let i = 0, x = 0, y = 0, mx = 0, my = 0;
        function num() {
            const v = Number(tokens[i++]);
            if (!Number.isFinite(v) || Math.abs(v) > 100) throw Error('icon coordinate');
            return v;
        }
        function line(a, b) { if (b !== y) edges.push([x, y, a, b]); x = a; y = b; }
        while (i < tokens.length) {
            switch (tokens[i++]) {
            case 'M': x = mx = num(); y = my = num(); break;
            case 'L': line(num(), num()); break;
            case 'H': line(num(), y); break;
            case 'V': line(x, num()); break;
            case 'Z': line(mx, my); break;
            case 'C': {
                const a = x, b = y, c = num(), d = num(), e = num(), f = num(), g = num(), h = num();
                for (let k = 1; k <= 8; k++) {
                    const t = k / 8, u = 1 - t;
                    const at = (p, q, r, s) => u*u*u*p + 3*u*u*t*q + 3*u*t*t*r + t*t*t*s;
                    line(at(a, c, e, g), at(b, d, f, h));
                }
                break;
            }
            default: throw Error('icon path');
            }
        }
        for (let j = 0; j < H; j++) {
            const row = (j + 0.5) * 24 / H, cuts = [];
            for (const [a,b,c,d] of edges) if ((b > row) !== (d > row)) cuts.push(a + (row-b)*(c-a)/(d-b));
            cuts.sort((a,b) => a-b);
            for (let k = 1; k < cuts.length; k += 2) {
                const pos = n => Math.max(0, Math.min(W, Math.round(W * n / 24)));
                out.fill(255, (j*W + pos(cuts[k-1]))*4, (j*W + pos(cuts[k]))*4);
            }
        }
    }
    if (!out.includes(Buffer.from([255, 255, 255, 255]))) throw Error('empty icon');
    return out;
}

// Прозрачные PNG из каталога. Поддерживаем RGBA и индексированную палитру без чересстрочной развёртки.
function coverRgba(png) {
    const w = png.readUInt32BE(16), h = png.readUInt32BE(20), type = png[25], bpp = type === 6 ? 4 : 1;
    if (png.toString('hex', 0, 8) !== '89504e470d0a1a0a' || !w || w !== h || w > 1600 ||
        png[24] !== 8 || ![3, 6].includes(type) || png[28]) throw Error('cover format');
    let palette, alpha;
    const chunks = [];
    for (let i = 8; i + 12 <= png.length;) {
        const n = png.readUInt32BE(i), tag = png.toString('ascii', i+4, i+8), data = png.subarray(i+8, i+8+n);
        if (tag === 'IDAT') chunks.push(data);
        if (tag === 'PLTE') palette = data;
        if (tag === 'tRNS') alpha = data;
        i += n + 12;
    }
    const stride = w*bpp + 1, size = stride*h;
    const raw = require('zlib').inflateSync(Buffer.concat(chunks), { maxOutputLength: size });
    if (raw.length !== size || (type === 3 && !palette)) throw Error('cover size');
    for (let y = 0; y < size; y += stride) {
        const filter = raw[y];
        if (filter > 4) throw Error('cover filter');
        if (!filter) continue;
        for (let i = y+1; i < y+stride; i++) {
            const a = i > y+bpp ? raw[i-bpp] : 0, b = y ? raw[i-stride] : 0, c = y && i > y+bpp ? raw[i-stride-bpp] : 0;
            const da = Math.abs(b-c), db = Math.abs(a-c), dc = Math.abs(a+b-2*c);
            const paeth = da <= db && da <= dc ? a : db <= dc ? b : c;
            raw[i] += filter === 1 ? a : filter === 2 ? b : filter === 3 ? (a+b)>>1 : paeth;
        }
    }
    const bg = [34, 38, 48], out = Buffer.alloc(W*H*4);
    for (let y = 0; y < H; y++) for (let x = 0; x < W; x++) {
        const i = Math.floor((y+0.5)*h/H)*stride + 1 + Math.floor((x+0.5)*w/W)*bpp;
        const src = type === 6 ? raw : palette, p = type === 6 ? i : raw[i]*3;
        const opacity = type === 6 ? raw[i+3] : alpha && raw[i] < alpha.length ? alpha[raw[i]] : 255;
        const j = (y*W+x)*4;
        for (let k = 0; k < 3; k++) out[j+k] = Math.round(bg[k]+(src[p+k]-bg[k])*opacity/255);
        out[j+3] = 255;
    }
    return out;
}

module.exports = { coverRgba, iconRgba, thumbRgba, uplinkLookup, avatarWhere };

if (require.main === module) {
    const fail = (m) => { process.stderr.write('thumb: ' + m + '\n'); process.exit(1); };
    const a = process.argv.slice(2);
    const portrait = a[0] === '--rutube-shorts';
    const cover = a[0] === '--rucover', icon = a[0] === '--ruicon', ru = cover || icon || portrait || a[0] === '--rutube';
    const pic = cover ? /^https:\/\/(pic\.rtbcdn\.ru)(\/promoitem\/[a-f0-9/-]+\/[a-f0-9]{32}\.png)$/.exec(a[1]) : icon ? /^https:\/\/(pic\.rtbcdn\.ru)(\/links\/[a-f0-9/-]+\/[a-f0-9]{32}\.svg)$/.exec(a[1]) : ru && /^https:\/\/(pic\.rtbcdn\.ru)(\/video\/[\w./-]+\.jpg)$/.exec(a[1]);
    if (ru && (!pic || pic[2].includes('..'))) fail('bad picture');
    const av = a[0] === '--avatar', id = av ? null : a[0], where = ru ? pic.slice(1) : av ? avatarWhere(a[1]) : ['i.ytimg.com', '/vi/' + id + '/mqdefault.jpg'];
    const li = a.indexOf('--lease');
    if (!ru && (av ? !where : !/^[A-Za-z0-9_-]{11}$/.test(id || ''))) fail(av ? 'bad avatar' : 'bad id');
    if (li > 0 && !a[li + 1]) fail('--lease needs a path');
    fetchJpeg(where[0], where[1], uplinkLookup(li > 0 ? a[li + 1] : undefined), proxy.fromEnv())
        .then((jpeg) => {
            const b = cover ? coverRgba(jpeg) : icon ? iconRgba(jpeg.toString()) :
                portrait ? thumbRgba(jpeg, H, W) : av ? thumbRgba(jpeg, AV, AV) : thumbRgba(jpeg);
            process.stdout.write(b, () => process.exit(0));
        })
        .catch((e) => fail(e.message));
}
