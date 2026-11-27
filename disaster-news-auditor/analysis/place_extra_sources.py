#!/usr/bin/env python3
"""Unpacks bna_archive_texts.json (built in Chrome from Internet Archive captures, plus the Murasu live blog)
into events/<event>/<wave>/extra_sources/ for topic_sheet.py (see extra_sources.py for the file format).
Rules: live blog = longest of the two latest archive captures before the wave (Murasu: live entries
timed before the wave); ex post authority page = latest capture before the wave, only for pages that passed the
content check. Usage: python3 analysis/place_extra_sources.py <json>"""
import base64, csv, json, pathlib, re, subprocess, sys, tempfile
from datetime import datetime, timezone
ROOT = pathlib.Path(__file__).resolve().parent.parent
EV = {"isaias": "hurricane-isaias-2026-10-09", "riyadh": "riyadh-airport-attack-2026-10", "norte": "norte-fire-2026-10",
      "toledo": "toledo-chemical-explosion-2026-10", "nairobi": "nairobi-building-collapse-2026-10",
      "arnab": "cyclone-arnab-india-2026-10", "murasu": "cyclone-murasu-india-2026-11"}
LABEL = {"isaias": "Fox Weather live blog", "riyadh": "The Guardian live blog", "norte": "ABC7 Los Angeles live updates",
         "toledo": "13abc live blog", "nairobi": "The Eastleigh Voice live blog", "arnab": "Hindustan Times live blog",
         "murasu": "Hindustan Times live blog (blog 2)"}
PASSED = {2, 3, 9, 13, 14, 15, 16, 17, 18, 19, 21, 22, 23, 24, 25, 26, 27, 28, 30, 33, 34, 36, 37, 41, 42}
SKIP = {(3, "T0"), (3, "T1")}          # Kolkata sb.pdf: that capture predates the storm

def iso(ts): return f"{ts[:4]}-{ts[4:6]}-{ts[6:8]}T{ts[8:10]}:{ts[10:12]}:{ts[12:14] or '00'}Z"
def waves(ev):
    d = ROOT / "events" / EV[ev]
    return {w.name.split("_")[-1]: (w, w.name.split("_")[1].replace("-", "").replace("T", "").replace("Z", "") + "00")
            for w in sorted(d.glob("wave_*")) if w.is_dir()}
def write(wdir, stem, meta, body):
    d = wdir / "extra_sources"; d.mkdir(exist_ok=True)
    (d / f"{stem}.txt").write_text(json.dumps(meta, ensure_ascii=False) + "\n" + body, encoding="utf-8")

data = json.loads(pathlib.Path(sys.argv[1]).read_text())
cand = {r["url"].rstrip("/"): r for r in csv.DictReader(open(ROOT / "analysis/authority_backfill/candidates.csv"))}
check = {int(r["idx"]): r for r in csv.DictReader(open(ROOT / "analysis/authority_backfill/archive_check_1110.tsv"), delimiter="\t")}
texts = {(c["i"], c["ts"][:12]): c for c in data["expost"]}
n = {"expost": 0, "lb": 0}
for idx in sorted(PASSED):
    r = check[idx]; ev = r["event"]; url = r["url"]
    c0 = cand.get(url.rstrip("/"), {})
    found_by = "cited" if int(c0.get("cited") or 0) and not int(c0.get("linked") or 0) else ("linked" if int(c0.get("linked") or 0) else "cited")
    for w, (wdir, wts) in waves(ev).items():
        ts = r.get(w, "").strip()
        if not ts or (idx, w) in SKIP: continue
        c = texts.get((idx, ts[:12]))
        if not c: print("missing text", idx, ts); continue
        if c.get("pdf_b64"):
            with tempfile.NamedTemporaryFile(suffix=".pdf") as tf:
                tf.write(base64.b64decode(c["pdf_b64"])); tf.flush()
                body = subprocess.run(["pdftotext", "-layout", tf.name, "-"], capture_output=True, text=True).stdout
        else:
            body = c.get("text", "")
        if len(body) < 200: print("short", idx, w, len(body)); continue
        write(wdir, f"expost_{idx}", {"kind": "ex_post_authority", "label": c0.get("authority", ""), "url": url,
              "capture_utc": iso(ts), "found_by": found_by, "archived": True}, body); n["expost"] += 1
for ev in EV:
    if ev == "murasu": continue
    caps = [c for c in data["liveblogs"] if c["ev"] == ev and c.get("text")]
    for c in caps:   # the capture actually served (fuzzy redirects) is in the final URL
        m = re.search(r"/web/(\d{14})", c.get("final", "") or "")
        c["real"] = m.group(1) if m else c["ts"]
    for w, (wdir, wts) in waves(ev).items():
        before = sorted([c for c in caps if c["real"] < wts], key=lambda c: c["real"])[-2:]
        if not before: continue
        best = max(before, key=lambda c: len(c["text"]))
        write(wdir, f"lb_{ev}", {"kind": "live_blog", "label": LABEL[ev], "url": data["blog_urls"].get(ev, ""),
              "capture_utc": iso(best["real"]), "archived": True}, best["text"]); n["lb"] += 1
for w, (wdir, wts) in waves("murasu").items():
    cut = datetime.strptime(wts, "%Y%m%d%H%M%S").replace(tzinfo=timezone.utc)
    ents = [e for e in data["murasu"] if datetime.fromisoformat(e["t"]) < cut]
    if not ents: continue
    body = "\n\n".join(f"[{datetime.fromisoformat(e['t']).astimezone(timezone.utc):%d %b %H:%M} UTC] {e['h']}\n{e['b']}" for e in reversed(ents))
    write(wdir, "lb_murasu", {"kind": "live_blog", "label": LABEL["murasu"], "url": data["blog_urls"].get("murasu", ""),
          "capture_utc": "", "archived": False}, body); n["lb"] += 1
print(n)
