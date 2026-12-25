// SPDX-License-Identifier: GPL-3.0-or-later
use super::*;
use base64::{engine::general_purpose::STANDARD, Engine};
use image::{imageops::FilterType, ImageReader};
use regex::Regex;
use std::collections::VecDeque;
pub struct Core {
    net: Net,
    pics: Mutex<VecDeque<(String, String)>>,
}
fn key(k: &str) -> bool {
    (1..=48).contains(&k.len())
        && k.bytes()
            .all(|b| b.is_ascii_lowercase() || b.is_ascii_digit() || b == b'-')
}
fn section(path: &str) -> Option<&str> {
    let p = path
        .strip_prefix("https://rutube.ru")
        .unwrap_or(path)
        .split('?')
        .next()?;
    if p == "/shorts/" {
        return Some("shorts");
    }
    p.strip_prefix("/feeds/")?
        .strip_suffix('/')
        .filter(|k| key(k))
}
fn clean(v: &Value) -> String {
    text(v)
        .chars()
        .filter(|c| !c.is_control())
        .take(200)
        .collect()
}
// В состоянии сайта есть большие блоки рекомендаций и аналитики.
// Десериализуем только поля, которые используются на ID7.
#[derive(serde::Deserialize)]
struct Page {
    feed: Feed,
    #[serde(default)]
    api: Value,
}
#[derive(serde::Deserialize)]
struct Feed {
    resources: Vec<Row>,
}
#[derive(serde::Deserialize, Default)]
#[serde(default)]
struct Row {
    name: Value,
    object_id: Value,
    extra_params: Value,
    items: Option<Vec<Item>>,
}
#[derive(serde::Deserialize, Default)]
#[serde(default)]
struct Item {
    id: Value,
    title: Value,
    author: Value,
    duration: Value,
    thumbnail_url: Value,
    is_hidden: Value,
    is_adult: Value,
    is_paid: Value,
    is_private: Value,
    is_drm: Value,
    is_live: Value,
    is_livestream: Value,
    target: Value,
    picture: Value,
    tab_name: Value,
    childs: Option<Vec<Item>>,
}
#[derive(serde::Deserialize)]
struct Search {
    results: Vec<Item>,
}
fn state(bytes: &[u8]) -> Result<Page> {
    let s = std::str::from_utf8(bytes)?
        .split_once("window.reduxState")
        .ok_or("Нет данных")?
        .1
        .trim_start()
        .strip_prefix('=')
        .ok_or("Нет состояния")?;
    let raw = s
        .split_once("</script>")
        .ok_or("Нет конца данных")?
        .0
        .trim()
        .trim_end_matches(';');
    Ok(serde_json::from_str(
        &Regex::new(r"\\x([a-fA-F0-9]{2})")?.replace_all(raw, r"\u00$1"),
    )?)
}
impl Core {
    pub fn new(net: Net) -> Self {
        Self {
            net,
            pics: Mutex::new(VecDeque::new()),
        }
    }
    fn remember(&self, k: &str, u: &str) {
        if !id(k) || !u.starts_with("https://pic.rtbcdn.ru/") || u.contains("..") || u.len() > 1024
        {
            return;
        }
        let mut p = self.pics.lock().unwrap();
        p.retain(|(a, _)| a != k);
        p.push_back((k.into(), u.into()));
        if p.len() > 768 {
            p.pop_front();
        }
    }
    fn art(&self, u: &str, prefix: &str, ext: &str) -> Option<String> {
        let path = u
            .strip_prefix("https://pic.rtbcdn.ru/")?
            .strip_prefix(prefix)?
            .strip_suffix(ext)?;
        let k = path.rsplit('/').next()?;
        if !id(k)
            || !path
                .bytes()
                .all(|b| b.is_ascii_hexdigit() || b == b'/' || b == b'-')
        {
            return None;
        }
        self.remember(k, u);
        Some(k.into())
    }
    fn items(&self, rows: &[Item], n: usize) -> Vec<Value> {
        rows.iter()
            .filter_map(|x| {
                let k = text(&x.id);
                let live = x.is_live == true || x.is_livestream == true;
                let dur = x.duration.as_f64().unwrap_or(0.).round() as u64;
                let restricted = [
                    &x.is_hidden,
                    &x.is_adult,
                    &x.is_paid,
                    &x.is_private,
                    &x.is_drm,
                ]
                .iter()
                .any(|v| **v == true);
                if !id(k) || restricted || (!live && dur == 0) {
                    return None;
                }
                let pic = text(&x.thumbnail_url);
                if pic.starts_with("https://pic.rtbcdn.ru/video/") && pic.ends_with(".jpg") {
                    self.remember(k, pic);
                }
                let title = clean(&x.title);
                let mut item = json!({
                    "id": k, "title": if title.is_empty() {"RUTUBE"} else {&title},
                    "channel": clean(&x.author["name"]), "duration_s": if live {0} else {dur},
                    "meta": ["RUTUBE"]
                });
                if live {
                    item["live"] = true.into();
                }
                Some(item)
            })
            .take(n)
            .collect()
    }
    pub fn page(&self, m: &Value, bytes: &[u8]) -> Result<Value> {
        let s = state(bytes)?;
        let rows = &s.feed.resources;
        if m["cmd"] == "catalog" {
            let covers: Vec<_> = rows
                .iter()
                .flat_map(|r| r.items.as_deref().unwrap_or_default())
                .filter_map(|i| {
                    let k = text(&i.target)
                        .strip_prefix("/feeds/")?
                        .strip_suffix('/')
                        .filter(|k| key(k))?;
                    let id = self.art(text(&i.picture), "promoitem/", ".png")?;
                    Some(json!({"key":k,"id":id}))
                })
                .take(48)
                .collect();
            return Ok(json!({"ev":"catalog","covers":covers}));
        }
        let sec = text(&m["section"]);
        let mut event = json!({"ev":"feed","which":m["which"],"section":sec});
        if m["which"] == "home" {
            let mut menu: Vec<Value> = vec![];
            if let Some(q) = s.api["queries"]
                .as_object()
                .and_then(|q| q.values().find(|q| q["endpointName"] == "getLinks"))
            {
                for g in ["main", "categories"] {
                    for link in list(&q["data"][g]["links"]) {
                        let Some(k) = section(text(&link["url"])) else {
                            continue;
                        };
                        if menu.len() >= 48
                            || menu.iter().any(|e| e["key"] == k)
                            || g == "main"
                                && !matches!(
                                    k,
                                    "movies-serials"
                                        | "kids"
                                        | "live"
                                        | "news"
                                        | "sport"
                                        | "shorts"
                                )
                        {
                            continue;
                        }
                        let mut e = json!({"key":k,"title":clean(&link["title"]),"group":g});
                        if let Some(id) = self.art(text(&link["icon"]), "links/", ".svg") {
                            e["id"] = id.into()
                        }
                        menu.push(e)
                    }
                }
            }
            event["menu"] = menu.into();
        }
        let tabs = if sec == "live" {
            rows.iter()
                .map(|r| r.items.as_deref().unwrap_or_default())
                .find(|t| t.iter().any(|x| !text(&x.tab_name).is_empty()))
        } else {
            None
        };
        let mut shelves = vec![];
        let mut all = vec![];
        let groups: Vec<_> = if let Some(tabs) = tabs {
            tabs.iter()
                .map(|t| {
                    (
                        clean(&t.tab_name),
                        "",
                        t.childs.as_deref().unwrap_or_default(),
                    )
                })
                .collect()
        } else {
            rows.iter()
                .filter(|r| r.extra_params["authorized"] != true)
                .map(|r| {
                    (
                        clean(&r.name),
                        text(&r.object_id),
                        r.items.as_deref().unwrap_or_default(),
                    )
                })
                .collect()
        };
        for (name, object, entries) in groups {
            let shorts = object == "shorts_recom" || name == "Shorts";
            if name.is_empty()
                || sec == "shorts" && !shorts
                || object.starts_with("subscriptions")
                || object.starts_with("continue-watching")
            {
                continue;
            }
            let items = self.items(entries, if sec == "live" { 32 } else { 12 });
            if items.is_empty() {
                continue;
            }
            shelves.push(json!({"title":name,"shorts":shorts,"items":items}));
            all.extend(items);
            if shelves.len() == 24 {
                break;
            }
        }
        if shelves.is_empty() {
            return Err("Нет подборок".into());
        }
        event["shelves"] = shelves.into();
        event["items"] = all.into();
        Ok(event)
    }
    pub fn handle(&self, m: &Value) -> Result<Value> {
        let sec = text(&m["section"]);
        let u = match text(&m["cmd"]) {
            "feed" if m["which"] == "home" || m["which"] == "section" && sec == "shorts" => {
                "https://rutube.ru/".to_string()
            }
            "feed" if m["which"] == "section" && key(sec) => {
                format!("https://rutube.ru/feeds/{sec}/")
            }
            "catalog" => "https://rutube.ru/categories/".into(),
            "search" => {
                let q = text(&m["q"]);
                if q.is_empty() {
                    return Err("empty".into());
                }
                let query = Regex::new(r"(?i)^(ru|ру|rutube)\s+")?.replace(q, "");
                let mut url = Url::parse("https://rutube.ru/api/search/video/?format=json")?;
                url.query_pairs_mut()
                    .append_pair("query", &query.chars().take(200).collect::<String>());
                let s: Search = serde_json::from_slice(&self.net.get(url, 8 << 20)?.0)?;
                return Ok(json!({"ev":"results","q":q,"items":self.items(&s.results,30)}));
            }
            "thumb" => return self.thumb(text(&m["id"]), m["portrait"] == true),
            _ => return Err("Запрос отклонён".into()),
        };
        self.page(m, &self.net.get(u.parse()?, 12 << 20)?.0)
    }
    fn thumb(&self, k: &str, portrait: bool) -> Result<Value> {
        let u = self
            .pics
            .lock()
            .unwrap()
            .iter()
            .find(|(a, _)| a == k)
            .map(|p| p.1.clone())
            .ok_or("Нет обложки")?;
        let bytes = self.net.get(u.parse()?, 5 << 20)?.0;
        let (w, h) = if portrait && u.ends_with(".jpg") {
            (180, 320)
        } else {
            (320, 180)
        };
        let data = if u.ends_with(".svg") {
            use resvg::{tiny_skia::*, usvg};
            if bytes.len() > 32768 {
                return Err("SVG".into());
            }
            let mut opt = usvg::Options::default();
            opt.image_href_resolver.resolve_string = Box::new(|_, _| None);
            opt.image_href_resolver.resolve_data = Box::new(|_, _, _| None);
            let svg = std::str::from_utf8(&bytes)?.replace("currentColor", "#ffffff");
            let tree = usvg::Tree::from_str(&svg, &opt)?;
            let mut pix = Pixmap::new(w, h).unwrap();
            pix.fill(Color::from_rgba8(34, 38, 48, 255));
            let scale = 120. / tree.size().width().max(tree.size().height());
            resvg::render(
                &tree,
                Transform::from_scale(scale, scale).post_translate(100., 30.),
                &mut pix.as_mut(),
            );
            pix.take()
        } else {
            let mut reader = ImageReader::new(io::Cursor::new(bytes)).with_guessed_format()?;
            let mut lim = image::Limits::default();
            lim.max_image_width = Some(4096);
            lim.max_image_height = Some(4096);
            lim.max_alloc = Some(48 << 20);
            reader.limits(lim);
            let img = reader.decode()?;
            let rgba = if u.ends_with(".png") {
                img.resize_exact(w, h, FilterType::Triangle)
            } else {
                img.resize_to_fill(w, h, FilterType::Triangle)
            }
            .to_rgba8();
            let mut out = image::RgbaImage::from_pixel(w, h, image::Rgba([34, 38, 48, 255]));
            image::imageops::overlay(&mut out, &rgba, 0, 0);
            out.into_raw()
        };
        Ok(json!({"ev":"thumb","id":k,"w":w,"h":h,"rgba":STANDARD.encode(data)}))
    }
}
