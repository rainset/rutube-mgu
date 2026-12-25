// SPDX-License-Identifier: GPL-3.0-or-later
use super::*;
use regex::Regex;
use std::{fs, os::unix::fs::DirBuilderExt, path::Path, thread::sleep, time::Instant};
struct Segment {
    ms: u64,
    url: Url,
    cut: bool,
}
struct Playlist {
    seq: u64,
    items: Vec<Segment>,
    ended: bool,
}
fn parse(s: &str, base: &Url) -> Result<Playlist> {
    let s = s.trim_start_matches('\u{feff}');
    if !s.starts_with("#EXTM3U")
        || ["KEY:", "SESSION-KEY:", "MAP:", "BYTERANGE:", "GAP"]
            .iter()
            .any(|k| s.contains(&format!("#EXT-X-{k}")))
    {
        return Err("Нужен открытый поток MPEG-TS".into());
    }
    let mut seq = 0u64;
    let mut ms = 0;
    let mut cut = false;
    let mut items = vec![];
    // Только полностью размеченная вставка с начала записи. У эфиров сохраняем номера сегментов.
    let mut cue = false;
    let mut preroll = None;
    for l in s.lines().map(str::trim) {
        if (l == "#EXT-X-CUE-OUT" || l.starts_with("#EXT-X-CUE-OUT:")) && items.is_empty() {
            cue = true;
        } else if l == "#EXT-X-CUE-IN" && cue {
            preroll = Some(items.len());
            cue = false;
        } else if let Some(v) = l.strip_prefix("#EXT-X-MEDIA-SEQUENCE:") {
            seq = v.parse()?
        } else if l == "#EXT-X-DISCONTINUITY" {
            cut = true
        } else if let Some(v) = l.strip_prefix("#EXTINF:") {
            ms = (v.split(',').next().unwrap().parse::<f64>()? * 1000.).round() as u64
        } else if !l.is_empty() && !l.starts_with('#') {
            if !(1..=60000).contains(&ms) || items.len() > 50000 {
                return Err("Некорректный сегмент".into());
            }
            let url = base.join(l)?;
            checked(&url)?;
            items.push(Segment { ms, url, cut });
            ms = 0;
            cut = false;
        }
    }
    if items.is_empty() || seq.checked_add(items.len() as u64).is_none() {
        return Err("Пустой плейлист".into());
    }
    if s.contains("#EXT-X-ENDLIST") && seq == 0 {
        if let Some(n) = preroll.filter(|&n| n > 0 && n < items.len()) {
            items.drain(..n);
        }
    }
    Ok(Playlist {
        seq,
        items,
        ended: s.contains("#EXT-X-ENDLIST"),
    })
}
fn load(net: &Net, url: &Url) -> Result<Playlist> {
    let (data, base) = net.get(url.clone(), 2 << 20)?;
    parse(std::str::from_utf8(&data)?, &base)
}
fn select(s: &str, height: u16, base: &Url) -> Result<((u16, u16), Url)> {
    if !s.starts_with("#EXTM3U") || s.contains("#EXT-X-SESSION-KEY:") {
        return Err("Защищённый поток".into());
    }
    let size = Regex::new(r"RESOLUTION=(\d+)x(\d+)")?;
    let codec = Regex::new(r"mp4a\.40\.(2|5|29)\b")?;
    let mut choices = vec![];
    for (l, path) in s.lines().zip(s.lines().skip(1)) {
        if !l.starts_with("#EXT-X-STREAM-INF:") || !l.contains("avc1") {
            continue;
        }
        let (Some(a), Some(c)) = (size.captures(l), codec.captures(l)) else {
            continue;
        };
        let (w, h) = (a[1].parse::<u16>()?, a[2].parse::<u16>()?);
        if (1..=720).contains(&w.min(h)) && w.max(h) <= 1280 {
            choices.push((
                (
                    h <= height,
                    if h <= height { h } else { u16::MAX - h },
                    &c[1] == "2",
                ),
                (w, h),
                base.join(path.trim())?,
            ))
        }
    }
    let (_, wh, url) = choices
        .into_iter()
        .max_by_key(|t| t.0)
        .ok_or("Нет H.264/AAC")?;
    checked(&url)?;
    Ok((wh, url))
}
fn resolve(net: &Net, k: &str, height: u16) -> Result<(Value, (u16, u16), Url)> {
    let api = format!("https://rutube.ru/api/play/options/{k}/?format=json");
    let v: Value = serde_json::from_slice(&net.get(api.parse()?, 2 << 20)?.0)?;
    if v["video_id"] != k
        || v["acl_access"]["allowed"] != true
        || [
            "is_drm",
            "is_adult",
            "is_paid",
            "is_private",
            "is_hidden",
            "drm_token",
        ]
        .iter()
        .any(|a| !matches!(&v[*a], Value::Null | Value::Bool(false)) && v[*a] != "" && v[*a] != 0)
    {
        return Err("Нет публичного доступа".into());
    }
    let live = list(&v["live_streams"]["hls"]).iter().find(|x| {
        x["is_dvr"] != true
            && x["is_video"] != false
            && x["is_audio"] != false
            && !text(&x["url"]).is_empty()
    });
    let url = live
        .map(|s| text(&s["url"]))
        .unwrap_or(text(&v["video_balancer"]["m3u8"]));
    let (bytes, base) = net.get(url.parse()?, 2 << 20)?;
    let (wh, url) = select(std::str::from_utf8(&bytes)?, height, &base)?;
    Ok((
        json!({"ev":"meta","id":k,"title":text(&v["title"]).chars().take(200).collect::<String>(),"channel":text(&v["author"]["name"]).chars().take(100).collect::<String>()}),
        wh,
        url,
    ))
}
fn position(p: &Playlist, cursor: Option<u64>) -> usize {
    if let Some(n) = cursor.filter(|n| *n >= p.seq) {
        return (n - p.seq) as usize;
    }
    let mut i = p.items.len();
    let mut delay = 0;
    while i > 0 && delay < 16000 {
        i -= 1;
        delay += p.items[i].ms
    }
    i
}
fn window(p: &Playlist, i: usize, budget: u64) -> (usize, u64) {
    let mut end = i;
    let mut ms = 0;
    for item in p.items.iter().skip(i) {
        if ms >= budget || ms > 0 && item.cut {
            break;
        }
        ms += item.ms;
        end += 1
    }
    (end, ms)
}
pub fn play(net: &Net, args: &[String]) -> Result<()> {
    if args.len() != 5 || !id(&args[0]) {
        return Err("Параметры".into());
    }
    let k = &args[0];
    let dir = Path::new(&args[1]);
    let mut height = args[2].parse::<u16>()?;
    let at = args[3].parse::<u64>()?;
    let auto = args[4] == "auto";
    if dir.file_name().and_then(|v| v.to_str()) != Some(k) || !dir.symlink_metadata()?.is_dir() {
        return Err("Нет буфера".into());
    }
    let mut total = None;
    let mut cursor = None;
    let mut base = 0;
    let mut slot = 0;
    let mut failures = 0;
    let mut source = None;
    loop {
        let start = Instant::now();
        let result = (|| -> Result<_> {
            if source.is_none() {
                let (mut meta, wh, url) = resolve(net, k, height)?;
                let p = load(net, &url)?;
                let len = if p.ended {
                    p.items.iter().map(|x| x.ms).sum::<u64>()
                } else {
                    0
                };
                if total.is_none() {
                    total = Some(len);
                    meta["duration_s"] = json!(len as f64 / 1000.);
                    emit(meta.clone())?
                } else if total != Some(0) && total != Some(len) {
                    return Err("Изменилась длительность".into());
                }
                source = Some((meta, wh, url, p));
            }
            let (meta, wh, url, p) = source.as_mut().unwrap();
            let total = total.unwrap();
            let i = if total > 0 {
                let target = if cursor.is_none() {
                    at.min(total.saturating_sub(1000))
                } else {
                    base
                };
                let mut offset = 0;
                let mut i = 0;
                while i < p.items.len() && offset + p.items[i].ms <= target {
                    offset += p.items[i].ms;
                    i += 1
                }
                if cursor.is_some() && offset != base {
                    return Err("Изменилась разметка".into());
                }
                base = offset;
                i
            } else {
                let mut waits = 0;
                loop {
                    if cursor.is_some() {
                        *p = load(net, url)?
                    }
                    let i = position(p, cursor);
                    if i < p.items.len() {
                        break i;
                    }
                    if p.ended {
                        return Ok(None);
                    }
                    if waits >= 15 {
                        return Err("Эфир не обновляется".into());
                    }
                    waits += 1;
                    sleep(Duration::from_millis(
                        (p.items.last().unwrap().ms / 2).clamp(100, 2000),
                    ))
                }
            };
            let budget = if total == 0 {
                8000
            } else if cursor.is_none() {
                1
            } else {
                30000
            };
            let (end, ms) = window(p, i, budget);
            if end == i {
                return Err("Нет сегментов".into());
            }
            let folder = dir.join(slot.to_string());
            if folder.exists() {
                fs::remove_dir_all(&folder)?
            }
            fs::DirBuilder::new().mode(0o711).create(&folder)?;
            media::convert(
                &folder,
                meta,
                *wh,
                ms,
                p.items[i..end]
                    .iter()
                    .map(|x| net.get(x.url.clone(), 16 << 20).map(|p| p.0)),
            )?;
            Ok(Some((
                ms,
                p.seq + end as u64,
                p.ended && end == p.items.len(),
                wh.1,
            )))
        })();
        let (ms, next, ended, h) = match result {
            Ok(Some(v)) => v,
            Ok(None) => return emit(json!({"ev":"ru_end"})),
            Err(e) => {
                match e.downcast_ref::<ureq::Error>() {
                    None | Some(ureq::Error::StatusCode(401 | 403 | 451)) => return Err(e),
                    _ if failures >= 3 => return Err(e),
                    _ => {}
                }
                failures += 1;
                emit(json!({"ev":"retry","n":failures}))?;
                sleep(Duration::from_secs(1 << (failures - 1)));
                if auto {
                    height = (height / 2).max(144)
                }
                source = None;
                continue;
            }
        };
        failures = 0;
        emit(json!({"ev":"ru_window","slot":slot,"start":base,"end":base+ms,"total":total}))?;
        if ended && total != Some(0) {
            break;
        }
        let slow = start.elapsed().as_millis() > ms as u128 * 9 / 10;
        let mut line = String::new();
        io::stdin().read_line(&mut line)?;
        if line.trim() != "next" {
            break;
        }
        if ended {
            return emit(json!({"ev":"ru_end"}));
        }
        cursor = Some(next);
        base += ms;
        slot = 1 - slot;
        if auto && slow && h > 360 {
            height = (h / 2).max(360);
            source = None
        }
    }
    Ok(())
}
// Передаём локальному серверу исходные длительности, границы и номера сегментов.
// Подписанные ссылки остаются на сервере эмулятора.
#[cfg(target_os = "macos")]
pub fn preview(net: &Net, k: &str) -> Result<()> {
    if !id(k) {
        return Err("Некорректный ID".into());
    }
    let (_, _, url) = resolve(net, k, 720)?;
    let p = load(net, &url)?;
    let segments: Vec<_> = p
        .items
        .iter()
        .map(|x| {
            json!({
                "ms": x.ms, "cut": x.cut, "url": x.url.as_str()
            })
        })
        .collect();
    emit(json!({"seq":p.seq, "ended":p.ended, "segments":segments}))
}
#[cfg(target_os = "macos")]
pub fn preview_segment(net: &Net) -> Result<()> {
    let mut url = String::new();
    io::stdin().read_line(&mut url)?;
    let (bytes, _) = net.get(url.trim().parse()?, 16 << 20)?;
    if bytes.is_empty() || bytes.len() % 188 != 0 || bytes[0] != 0x47 {
        return Err("Некорректный MPEG-TS".into());
    }
    io::stdout().lock().write_all(&bytes)?;
    Ok(())
}
#[cfg(test)]
mod tests {
    use super::*;
    #[test]
    fn preroll() {
        let base = "https://rutube.ru/a/index.m3u8".parse().unwrap();
        let s = "#EXTM3U\n#EXT-X-CUE-OUT:5\n#EXTINF:5,\nad.ts\n#EXT-X-CUE-IN\n#EXTINF:3,\nvideo.ts\n#EXT-X-ENDLIST";
        let p = parse(s, &base).unwrap();
        assert_eq!(p.items.len(), 1);
        assert_eq!(p.items[0].url.path(), "/a/video.ts");
        for marker in ["#EXT-X-CUE-IN", "#EXT-X-ENDLIST", "#EXT-X-CUE-OUT:5"] {
            assert_eq!(parse(&s.replace(marker, ""), &base).unwrap().items.len(), 2);
        }
    }
    #[test]
    fn playlists() {
        let u = "https://rutube.ru/a/index.m3u8".parse().unwrap();
        let p=parse("#EXTM3U\n#EXT-X-MEDIA-SEQUENCE:8\n#EXTINF:2,\na.ts\n#EXT-X-DISCONTINUITY\n#EXTINF:3,\nb.ts\n#EXT-X-ENDLIST",&u).unwrap();
        assert_eq!(position(&p, Some(9)), 1);
        assert_eq!(window(&p, 0, 30000), (1, 2000));
        assert!(p.ended);
        for path in [
            "http://rutube.ru/a",
            "https://rutube.ru.example.org/",
            "https://localhost/a",
            "#EXT-X-KEY:METHOD=AES-128\na.ts",
        ] {
            assert!(parse(&format!("#EXTM3U\n#EXTINF:1,\n{path}"), &u).is_err())
        }
        let master="#EXTM3U\n#EXT-X-STREAM-INF:RESOLUTION=640x360,CODECS=\"avc1,mp4a.40.2\"\na\n#EXT-X-STREAM-INF:RESOLUTION=1280x720,CODECS=\"avc1,mp4a.40.2\"\nb";
        assert_eq!(select(master, 480, &u).unwrap().0, (640, 360));
    }
}
