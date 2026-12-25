// SPDX-License-Identifier: GPL-3.0-or-later
// Включается только в отдельной тестовой сборке.
use super::*;
use std::fs;
pub fn fetch(url: &Url) -> Result<(Vec<u8>, Url)> {
    let dir = std::path::PathBuf::from(std::env::var("RU_FIXTURES")?);
    let u = url.path();
    let data = if let Some(k) = u.strip_prefix("/api/play/options/") {
        let k = k.trim_end_matches('/');
        let live = k.starts_with('b');
        json!({"video_id":k,"acl_access":{"allowed":true},"title":"Test","video_balancer":{"m3u8":if live{"https://rutube.ru/live.m3u8"}else{"https://rutube.ru/vod.m3u8"}}}).to_string()
    } else if matches!(u, "/live.m3u8" | "/vod.m3u8") {
        format!("#EXTM3U\n#EXT-X-STREAM-INF:RESOLUTION=160x90,CODECS=\"avc1,mp4a.40.2\"\n{u}.media")
    } else if u.ends_with(".media") {
        use std::sync::atomic::{AtomicUsize, Ordering};
        static STEP: AtomicUsize = AtomicUsize::new(0);
        let live = u.starts_with("/live");
        let step = if live {
            STEP.fetch_add(1, Ordering::Relaxed)
        } else {
            0
        };
        if step == 1 {
            return Err(ureq::Error::StatusCode(503).into());
        }
        let start = step.saturating_sub(2).min(3) * 4;
        let end = if live { start + 12 } else { 33 };
        let mut s = format!("#EXTM3U\n#EXT-X-MEDIA-SEQUENCE:{start}\n");
        for i in start..end {
            s.push_str(&format!("#EXTINF:2,\nclip{i}.ts\n"))
        }
        if !live || start == 12 {
            s.push_str("#EXT-X-ENDLIST\n")
        }
        s
    } else {
        let path = match u {
            "/" => "home.html",
            "/categories/" => "catalog.html",
            "/feeds/live/" => "live.html",
            "/feeds/kids/" => "kids.html",
            "/api/search/video/" => "search.json",
            _ if u.starts_with("/clip") && u.ends_with(".ts") && !u[1..].contains('/') => &u[1..],
            _ => return Err("Нет тестовых данных".into()),
        };
        return Ok((fs::read(dir.join(path))?, url.clone()));
    };
    Ok((data.into_bytes(), url.clone()))
}
