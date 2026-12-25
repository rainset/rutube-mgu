// SPDX-License-Identifier: GPL-3.0-or-later
// MPEG-TS → H.264 с индексом ytdec и аудиодорожка M4A для BMW MediaPlayer.
use super::*;
use std::{
    collections::BTreeMap,
    fs::{self, File},
    io::{BufWriter, Seek, SeekFrom, Write},
    path::Path,
};
fn atom(t: &[u8; 4], d: &[u8]) -> Vec<u8> {
    [&((d.len() + 8) as u32).to_be_bytes()[..], t, d].concat()
}
fn ints(v: &[u32]) -> Vec<u8> {
    v.iter().flat_map(|x| x.to_be_bytes()).collect()
}
fn full(t: &[u8; 4], v: &[u32]) -> Vec<u8> {
    atom(t, &ints(v))
}
fn tag(t: &[u8; 4], s: &str) -> Vec<u8> {
    atom(
        t,
        &atom(b"data", &[&ints(&[1, 0])[..], s.as_bytes()].concat()),
    )
}
fn moov(hz: u32, asc: u16, channels: u32, sizes: &[u32], offset: u32, meta: &Value) -> Vec<u8> {
    let n = sizes.len() as u32;
    let total = n * 1024;
    let mut desc = vec![0, 0, 0, 0, 3, 25, 0, 1, 0, 4, 17, 64, 21];
    desc.extend([0; 11]);
    desc.extend([5, 2]);
    desc.extend(asc.to_be_bytes());
    desc.extend([6, 1, 2]);
    let entry = atom(
        b"mp4a",
        &[
            ints(&[0, 1, 0, 0, channels << 16 | 16, 0, hz << 16]),
            atom(b"esds", &desc),
        ]
        .concat(),
    );
    let stbl = atom(
        b"stbl",
        &[
            atom(b"stsd", &[ints(&[0, 1]), entry].concat()),
            full(b"stts", &[0, 1, n, 1024]),
            full(b"stsc", &[0, 1, 1, n, 1]),
            atom(b"stsz", &[ints(&[0, 0, n]), ints(sizes)].concat()),
            full(b"stco", &[0, 1, offset]),
        ]
        .concat(),
    );
    let dinf = atom(
        b"dinf",
        &atom(b"dref", &[ints(&[0, 1]), full(b"url ", &[1])].concat()),
    );
    let minf = atom(b"minf", &[full(b"smhd", &[0, 0]), dinf, stbl].concat());
    let mdia = atom(
        b"mdia",
        &[
            full(b"mdhd", &[0, 0, 0, hz, total, 0x55c40000]),
            atom(
                b"hdlr",
                b"\0\0\0\0\0\0\0\0soun\0\0\0\0\0\0\0\0\0\0\0\0SoundHandler\0",
            ),
            minf,
        ]
        .concat(),
    );
    let matrix = ints(&[65536, 0, 0, 0, 65536, 0, 0, 0, 0x40000000]);
    let tkhd = atom(
        b"tkhd",
        &[
            ints(&[3, 0, 0, 1, 0, total, 0, 0, 0, 0x1000000]),
            matrix.clone(),
            vec![0; 8],
        ]
        .concat(),
    );
    let mvhd = atom(
        b"mvhd",
        &[
            ints(&[0, 0, 0, hz, total, 65536, 0x1000000, 0, 0]),
            matrix,
            vec![0; 24],
            ints(&[2]),
        ]
        .concat(),
    );
    let tags = atom(
        b"ilst",
        &[
            tag(b"\xa9nam", text(&meta["title"])),
            tag(b"\xa9ART", text(&meta["channel"])),
        ]
        .concat(),
    );
    let udta = atom(
        b"udta",
        &atom(
            b"meta",
            &[
                ints(&[0]),
                atom(b"hdlr", b"\0\0\0\0\0\0\0\0mdirappl\0\0\0\0\0\0\0\0\0"),
                tags,
            ]
            .concat(),
        ),
    );
    atom(
        b"moov",
        &[mvhd, atom(b"trak", &[tkhd, mdia].concat()), udta].concat(),
    )
}
struct Tracks {
    audio: BufWriter<File>,
    video: BufWriter<File>,
    index: BufWriter<File>,
    sizes: Vec<u32>,
    fmt: Option<(u8, u8)>,
    first: Option<u64>,
    last: u64,
    count: u32,
    bytes: u64,
    limit: u64,
}
impl Tracks {
    fn sample(&mut self, p: &[u8]) -> Result<()> {
        if p.len() < 14 || p[7] & 128 == 0 || p[8] < 5 {
            return Err("PES".into());
        }
        let n = u16::from_be_bytes([p[4], p[5]]) as usize;
        if n != 0 && n + 6 != p.len() {
            return Err("Размер PES".into());
        }
        let mut data = p.get(9 + p[8] as usize..).ok_or("PES")?;
        if p[3] == 0xc0 {
            while !data.is_empty() {
                if data.len() < 7
                    || data[0] != 255
                    || data[1] & 246 != 240
                    || data[2] >> 6 != 1
                    || data[6] & 3 != 0
                {
                    return Err("AAC-LC".into());
                }
                let f = (data[2] >> 2 & 15, (data[2] & 1) * 4 + (data[3] >> 6));
                let len = ((data[3] as usize & 3) << 11)
                    + (data[4] as usize) * 8
                    + (data[5] >> 5) as usize;
                let header = if data[1] & 1 == 1 { 7 } else { 9 };
                if len <= header
                    || len > data.len()
                    || !(3..=8).contains(&f.0)
                    || !(1..=2).contains(&f.1)
                    || self.fmt.is_some_and(|x| x != f)
                    || self.sizes.len() >= 10000
                {
                    return Err("Формат AAC".into());
                }
                self.fmt = Some(f);
                self.sizes.push((len - header) as u32);
                self.audio.write_all(&data[header..len])?;
                data = &data[len..];
            }
            return Ok(());
        }
        let pts = ((p[9] as u64 & 14) << 29)
            | ((p[10] as u64) << 22)
            | ((p[11] as u64 >> 1) << 15)
            | ((p[12] as u64) << 7)
            | (p[13] as u64 >> 1);
        let key = data
            .windows(4)
            .any(|x| x[..3] == [0, 0, 1] && x[3] & 0x9f == 5);
        if self.first.is_none() && !key {
            return Err("Нет ключевого кадра".into());
        }
        let ms = (pts.wrapping_sub(*self.first.get_or_insert(pts)) & ((1 << 33) - 1)) / 90;
        if ms > self.limit + 2000 || self.count >= 16000 || data.is_empty() {
            return Err("Разрыв потока".into());
        }
        self.index.write_all(&(ms as u32).to_le_bytes())?;
        self.index.write_all(&self.bytes.to_le_bytes())?;
        self.index.write_all(&(data.len() as u32).to_le_bytes())?;
        self.index.write_all(&[key as u8])?;
        self.video.write_all(data)?;
        self.last = self.last.max(ms);
        self.count += 1;
        self.bytes += data.len() as u64;
        Ok(())
    }
    fn segment(&mut self, ts: &[u8]) -> Result<()> {
        if ts.len() % 188 != 0 {
            return Err("Неполный MPEG-TS".into());
        }
        let mut pending: BTreeMap<u16, (u8, Vec<u8>)> = BTreeMap::new();
        for p in ts.chunks_exact(188) {
            if p[0] != 0x47 || p[1] & 128 != 0 || p[3] & 192 != 0 {
                return Err("Повреждённый или закрытый MPEG-TS".into());
            }
            if p[3] & 16 == 0 {
                continue;
            }
            let pid = u16::from_be_bytes([p[1] & 31, p[2]]);
            let d = p
                .get(if p[3] & 32 != 0 { 5 + p[4] as usize } else { 4 }..)
                .ok_or("MPEG-TS")?;
            let cc = p[3] & 15;
            if pending
                .get(&pid)
                .is_some_and(|(prev, _)| cc != (prev + 1) % 16)
            {
                return Err("Потерян пакет MPEG-TS".into());
            }
            if p[1] & 64 != 0 {
                if let Some((_, buf)) = pending.remove(&pid) {
                    self.sample(&buf)?
                }
                if d.starts_with(&[0, 0, 1, 0xc0]) || d.starts_with(&[0, 0, 1, 0xe0]) {
                    pending.insert(pid, (cc, Vec::new()));
                }
            }
            if let Some((prev, buf)) = pending.get_mut(&pid) {
                *prev = cc;
                buf.extend_from_slice(d)
            }
        }
        for (_, buf) in pending.into_values() {
            self.sample(&buf)?
        }
        Ok(())
    }
}
pub fn convert(
    dir: &Path,
    meta: &Value,
    wh: (u16, u16),
    ms: u64,
    segments: impl Iterator<Item = Result<Vec<u8>>>,
) -> Result<()> {
    let file = |s: &str| File::create(dir.join(s)).map(BufWriter::new);
    let mut t = Tracks {
        audio: file("audio.m4a.part")?,
        video: file("video.h264.part")?,
        index: file("index.bin")?,
        sizes: vec![],
        fmt: None,
        first: None,
        last: 0,
        count: 0,
        bytes: 0,
        limit: ms,
    };
    t.audio
        .write_all(&atom(b"ftyp", b"M4A \0\0\x02\0M4A isomiso2"))?;
    t.audio.write_all(&atom(b"mdat", b""))?;
    let offset = t.audio.stream_position()? as u32;
    t.index.write_all(&[0; 32])?;
    let mut total = 0;
    for data in segments {
        let data = data?;
        total += data.len();
        if total > 80 << 20 {
            return Err("Превышен лимит буфера".into());
        }
        t.segment(&data)?
    }
    let (rate, ch) = t.fmt.ok_or("Нет звука")?;
    let hz = [48000, 44100, 32000, 24000, 22050, 16000][rate as usize - 3];
    let duration = t.sizes.len() as f64 * 1024. / hz as f64;
    if t.count == 0
        || (t.last as f64 - duration * 1000.).abs() > 600.
        || (ms as f64 - duration * 1000.).abs() > 1000.
    {
        return Err("Дорожки не синхронизированы".into());
    }
    let asc = 4096 | (rate as u16) << 7 | (ch as u16) << 3;
    t.audio
        .write_all(&moov(hz, asc, ch.into(), &t.sizes, offset, meta))?;
    t.audio.seek(SeekFrom::Start((offset - 8).into()))?;
    t.audio
        .write_all(&(8 + t.sizes.iter().sum::<u32>()).to_be_bytes())?;
    let fps = t.count as f64 / duration;
    if !(0.1..=120.).contains(&fps) {
        return Err("Частота кадров".into());
    }
    let error = |d: u16| (fps - (fps * d as f64).round() / d as f64).abs();
    let den = (1..=500)
        .min_by(|a, b| error(*a).total_cmp(&error(*b)))
        .unwrap();
    t.index.rewind()?;
    t.index.write_all(b"MGYI")?;
    for x in [1, wh.0, wh.1, (fps * den as f64).round() as u16, den, 0] {
        t.index.write_all(&x.to_le_bytes())?
    }
    t.index.write_all(&t.count.to_le_bytes())?;
    t.index.flush()?;
    t.audio.flush()?;
    t.video.flush()?;
    for n in ["audio.m4a", "video.h264"] {
        fs::rename(dir.join(format!("{n}.part")), dir.join(n))?
    }
    Ok(())
}
