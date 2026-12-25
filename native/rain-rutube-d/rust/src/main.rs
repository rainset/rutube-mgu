// SPDX-License-Identifier: GPL-3.0-or-later
mod browse;
#[cfg(feature = "fixtures")]
mod fixtures;
mod media;
mod stream;
use serde_json::{json, Value};
use std::{
    io::{self, BufRead, Write},
    sync::{mpsc, Arc, Mutex},
    time::Duration,
};
use url::Url;
type Result<T> = std::result::Result<T, Box<dyn std::error::Error + Send + Sync>>;
fn text(v: &Value) -> &str {
    v.as_str().unwrap_or("").trim()
}
fn list(v: &Value) -> &[Value] {
    v.as_array().map(Vec::as_slice).unwrap_or_default()
}
fn id(s: &str) -> bool {
    s.len() == 32
        && s.bytes()
            .all(|b| b.is_ascii_hexdigit() && !b.is_ascii_uppercase())
}
fn checked(url: &Url) -> Result<()> {
    let host = url.host_str().unwrap_or("");
    if url.scheme() != "https"
        || url.port().is_some()
        || !url.username().is_empty()
        || url.password().is_some()
        || !["rutube.ru", "rtbcdn.ru"]
            .iter()
            .any(|d| host == *d || host.ends_with(&format!(".{d}")))
    {
        return Err("Недопустимый адрес CDN".into());
    }
    Ok(())
}
#[derive(Clone)]
struct Net(ureq::Agent);
impl Net {
    fn new() -> Self {
        let config = ureq::Agent::config_builder()
            .proxy(None)
            .timeout_global(Some(Duration::from_secs(15)))
            .max_redirects(0)
            .build();
        Self(config.into())
    }
    fn get(&self, mut url: Url, limit: u64) -> Result<(Vec<u8>, Url)> {
        for _ in 0..5 {
            checked(&url)?;
            #[cfg(feature = "fixtures")]
            if std::env::var_os("RU_FIXTURES").is_some() {
                return fixtures::fetch(&url);
            }
            let mut r = self
                .0
                .get(url.as_str())
                .header("User-Agent", "Mozilla/5.0")
                .header("Referer", "https://rutube.ru/")
                .call()?;
            if r.status().is_redirection() {
                url = url.join(r.headers().get("location").ok_or("redirect")?.to_str()?)?;
                continue;
            }
            if r.status() != 200 {
                return Err("HTTP".into());
            }
            return Ok((r.body_mut().with_config().limit(limit).read_to_vec()?, url));
        }
        Err("Слишком много перенаправлений".into())
    }
}
fn emit(v: Value) -> Result<()> {
    let mut out = io::stdout().lock();
    writeln!(out, "{v}")?;
    out.flush()?;
    Ok(())
}
fn run() -> Result<()> {
    let args: Vec<_> = std::env::args().skip(1).collect();
    let net = Net::new();
    #[cfg(target_os = "macos")]
    if args.as_slice() == ["preview-segment"] {
        if stream::preview_segment(&net).is_err() {
            std::process::exit(1);
        }
        return Ok(());
    }
    #[cfg(target_os = "macos")]
    if args.len() == 2 && args[0] == "preview" {
        if let Err(e) = stream::preview(&net, &args[1]) {
            eprintln!("{e}");
            std::process::exit(1)
        }
        return Ok(());
    }
    if args.first().map(String::as_str) == Some("stream") {
        return stream::play(&net, &args[1..]);
    }
    let core = Arc::new(browse::Core::new(net));
    // Очередь миниатюр не блокирует переходы между страницами.
    let mut queues = vec![];
    for count in [1, 3] {
        let (tx, rx) = mpsc::sync_channel::<Value>(96);
        queues.push(tx);
        let rx = Arc::new(Mutex::new(rx));
        for _ in 0..count {
            let core = core.clone();
            let rx = rx.clone();
            std::thread::spawn(move || loop {
                let job = rx.lock().unwrap().recv();
                let Ok(m) = job else { break };
                let event = match core.handle(&m) {
                    Ok(v) => v,
                    Err(e) => {
                        eprintln!("RuTube {}: {}", text(&m["cmd"]), e);
                        match text(&m["cmd"]) {
                            "feed" => {
                                json!({"ev":"feed","which":m["which"],"section":text(&m["section"]),"error":"Не удалось загрузить подборки RUTUBE"})
                            }
                            "catalog" => json!({"ev":"catalog","covers":[]}),
                            "thumb" => continue,
                            _ => json!({"ev":"error","msg":"RUTUBE: поиск недоступен"}),
                        }
                    }
                };
                if emit(event).is_err() {
                    break;
                }
            });
        }
    }
    let mut reader = io::stdin().lock();
    loop {
        let mut line = String::new();
        use std::io::Read;
        if reader.by_ref().take(16385).read_line(&mut line)? == 0 {
            break;
        }
        if line.len() > 16384 {
            break;
        }
        let Ok(m) = serde_json::from_str::<Value>(&line) else {
            continue;
        };
        if m["cmd"] == "hello" {
            emit(
                json!({"ev":"hello","service":env!("CARGO_PKG_VERSION"),"caps":["ru_diag","loop"]}),
            )?;
            continue;
        }
        if m["cmd"] == "ru_diag" {
            emit(
                json!({"ev":"ru_diag","version":env!("CARGO_PKG_VERSION"),"state":"idle","total":null,"available":null,"service":null,"fetcher":0,"decoder":0,"buffer":null,"limit":null,"cleared":m["clear"]==true,"logs":[m["logs"],[],[]]}),
            )?;
            continue;
        }
        let i = usize::from(m["cmd"] == "thumb");
        if i == 0 {
            queues[0].send(m)?
        } else {
            let _ = queues[i].try_send(m);
        }
    }
    Ok(())
}
fn main() {
    if let Err(e) = run() {
        eprintln!("{e}");
        let _ = emit(json!({"ev":"error","msg":"RUTUBE: поток недоступен"}));
        std::process::exit(1)
    }
}
