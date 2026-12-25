# SPDX-License-Identifier: GPL-3.0-or-later
"""Сравнение обработки сохранённых ответов. Запуск из корня проекта на macOS."""
import json, os, subprocess as sp, time
from pathlib import Path
from statistics import median

d = Path(__file__).resolve().parents[1]
folder = Path("dist/rust-bench").resolve()
env = dict(os.environ, RU_FIXTURES=str(folder))
commands = [["node", d/"test/bench_browse.js", folder/"old/files"], [d/"rust/target/release/ru-test"],
            ["node", d/"test/bench_browse.js", d, d/"rust/target/release/ru-test"]]
cases = [dict(cmd="feed", which="home"), dict(cmd="catalog"),
         *[dict(cmd="feed", which="section", section=k) for k in ("shorts", "kids", "live")],
         dict(cmd="search", q="BMW")]
stats = [[], [], []]
reference = {}

def query(p, m):
    p.stdin.write(json.dumps(m).encode()+b"\n")
    p.stdin.flush()
    raw = p.stdout.readline()
    stop = time.perf_counter_ns()
    v = json.loads(raw)
    assert "error" not in v and v["ev"] != "error", v.get("msg")
    return stop, v

def run(i):
    start = time.perf_counter_ns()
    with sp.Popen(commands[i], env=env, stdin=sp.PIPE, stdout=sp.PIPE) as p:
        try:
            t, _ = query(p, {"cmd":"hello"})
            ms = [(t-start)/1e6]
            for m in cases:
                start = time.perf_counter_ns()
                stop, v = query(p, m)
                ms.append((stop-start)/1e6)
                ids = [x["id"] for x in v.get("items", v.get("covers", []))]
                assert ids and reference.setdefault(str(m), ids) == ids, (m,len(ids))
            rss = int(sp.check_output(["ps","-o","rss=","-p",str(p.pid)]))/1024
            if i == 2:
                rss += int(sp.check_output(["ps","-o","rss=","-p",str(v["workerPid"])]))/1024
            stats[i].append(ms+[sum(ms[1:]),rss])
        finally:
            p.terminate()
for j in range(12):
    for i in [(j+k)%3 for k in range(3)]:
        run(i)
for name, data in zip(["Node","Rust","Node+Rust"],stats):
    print(name, dict(zip(["start","home","catalog","shorts","kids","live","search","total_ms","rss_MiB"],[round(median(x),2) for x in zip(*data[1:])])))
print("IDs:", [len(v) for v in reference.values()])
