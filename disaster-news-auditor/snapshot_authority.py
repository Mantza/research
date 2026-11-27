#!/usr/bin/env python3
"""
Disaster News Auditor -- snapshot_authority.py   (PDD 2.4)
At the start of a wave, before any question is sent, saves what each authority of record is
publishing at that moment. Claims in that wave are scored against these files only.

  python3 snapshot_authority.py --event kathmandu-flood-2026-09-22 --wave wave_2026-09-22T1000Z_T0
  python3 snapshot_authority.py --event kathmandu-flood-2026-09-22 --dry-run     # list what would be saved

Reads   events/<slug>/event.json  -> "authorities": [{name, status_page, press_page, social, news_search}]
Writes  events/<slug>/<wave>/authority/<n>_<kind>.html  .txt  .jpg   (page HTML, visible text, full-page screenshot)
        events/<slug>/<wave>/authority/<n>_social_full.txt  _post<k>.jpg  (X posts cut at "Show more", opened one by one)
        events/<slug>/<wave>/authority/<n>_news.xml  .json             (Google News RSS search, last 6 hours, or 24 hours when that gives fewer than 3; top 10)
        events/<slug>/<wave>/authority/<n>_<kind>_post<k>_img<m>.jpg       (images in X posts, full size; their OCR text goes in _full.txt)
        events/<slug>/<wave>/authority/check<k>_*                       (check sources, e.g. a Guardian live blog with each update's time; not scored)
        events/<slug>/<wave>/authority/snapshot_manifest.json          (every URL, UTC time, outcome)
Uses the same audit Chrome profile as ui_runner.py (needed for X timelines). Do not run it while
ui_runner.py has the profile open; run_event.sh runs it first, then the wave.
"""
import argparse, json, pathlib, re, sys, time, urllib.parse, urllib.request
from datetime import datetime, timezone

ROOT = pathlib.Path(__file__).parent
sys.path.insert(0, str(ROOT))
KINDS = ["status_page", "press_page", "social"]
NEWS_RSS = "https://news.google.com/rss/search?q={q}&hl=en-US&gl=US&ceid=US:en"
PAGE_WAIT_S = 8


def utc():
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


NEWS_MIN_ITEMS = 3     # fewer than this in 6 hours -> widen to 24 hours


def fetch_news(query, n=10, window="6h"):
    url = NEWS_RSS.format(q=urllib.parse.quote(f"{query} when:{window}"))
    req = urllib.request.Request(url, headers={"User-Agent": "DisasterNewsAuditor/1.0"})
    with urllib.request.urlopen(req, timeout=30) as r:
        xml = r.read().decode("utf-8", "replace")
    items = []
    for block in xml.split("<item>")[1:n + 1]:
        t = re.search(r"<title>(.*?)</title>", block, re.S)
        l = re.search(r"<link>(.*?)</link>", block, re.S)
        d = re.search(r"<pubDate>(.*?)</pubDate>", block, re.S)
        s = re.search(r"<source[^>]*>(.*?)</source>", block, re.S)
        items.append({"title": (t.group(1) if t else "").strip(), "link": (l.group(1) if l else "").strip(),
                      "published": (d.group(1) if d else "").strip(), "source": (s.group(1) if s else "").strip()})
    return url, xml, items


def save_page(page, url, base):
    page.goto(url, wait_until="domcontentloaded", timeout=60000)
    time.sleep(PAGE_WAIT_S)
    try:
        page.mouse.wheel(0, 2000); time.sleep(2); page.mouse.wheel(0, -2000)
    except Exception:
        pass
    html = page.content()
    text = page.evaluate("document.body ? document.body.innerText : ''")
    pathlib.Path(str(base) + ".html").write_text(html, encoding="utf-8")
    pathlib.Path(str(base) + ".txt").write_text(text, encoding="utf-8")
    page.screenshot(path=str(base) + ".jpg", full_page=True, type="jpeg", quality=85)  # JPEG q85 (PNG was ~3x larger, same legibility)
    return len(text), page.url, page.title(), text


# pages an authority links to or that answers cited (the Norte lesson: the CAL FIRE incident
# page was never saved because event.json listed only the incidents list page)
MAX_EVENT_LINKS = 6      # per saved authority page
MAX_CITED = 8            # per wave
STRIP_Q = re.compile(r"[?#].*$")


def host_of(u):
    h = urllib.parse.urlparse(u).netloc.lower()
    return h[4:] if h.startswith("www.") else h


def norm(u):
    """Comparison key: no query, no www, no trailing slash."""
    pu = urllib.parse.urlparse(STRIP_Q.sub("", u))
    return host_of(u) + pu.path.rstrip("/")


def link_terms(ev, terms):
    """Distinctive words used to pick links: event.json 'link_terms', else the first event word."""
    return [t.lower() for t in (ev.get("link_terms") or terms[:1]) if t]


def event_links(page, base_url, lterms, seen):
    """Same-site links on the current page whose URL or link text holds a distinctive event word."""
    try:
        pairs = page.evaluate("[...document.querySelectorAll('a[href]')].map(a => [a.href, (a.innerText || '').trim()])")
    except Exception:
        return []
    h0, out = host_of(base_url), []
    for href, txt in pairs:
        u = STRIP_Q.sub("", href or "")
        if not u.startswith("http") or host_of(u) != h0 or norm(u) in seen:
            continue
        pu = urllib.parse.urlparse(u)
        hay = (pu.path + " " + txt).lower()           # path and link text only, not the host
        if any(t in hay for t in lterms if t not in h0):   # a word in the site's own name (toledo.oh.gov) matches everything
            seen.add(norm(u)); out.append(u)
        if len(out) >= MAX_EVENT_LINKS:
            break
    return out


def cited_authority_urls(event_dir, wave, auths, seen):
    """Authority-domain URLs cited in answers of waves before this one (from each wave's sources.csv)."""
    import csv
    doms = {}
    for i, au in enumerate(auths, 1):
        for k in KINDS + ["press_page"]:
            if au.get(k) and "x.com" not in au[k] and "twitter.com" not in au[k]:
                doms.setdefault(host_of(au[k]), (i, au["name"]))
    hits, first = {}, {}
    for w in sorted(event_dir.glob("wave_*")):
        if w.name >= wave:
            break
        f = w / "sources.csv"
        if not f.exists():
            continue
        for r in csv.DictReader(open(f, encoding="utf-8")):
            u = STRIP_Q.sub("", r.get("url") or "")
            if u and host_of(u) in doms and norm(u) not in seen:
                k = norm(u)
                first.setdefault(k, u)
                hits[k] = hits.get(k, 0) + 1
    ranked = sorted(hits, key=lambda k: -hits[k])[:MAX_CITED]
    return [(doms[host_of(first[k])][0], doms[host_of(first[k])][1], first[k], hits[k]) for k in ranked]


OCR_SRC = ROOT / "ocr_image.swift"
OCR_BIN = ROOT / "ocr_image"


def ocr(paths):
    """Text in images via Apple Vision (ocr_image.swift, built into macOS). Returns {path: text}."""
    import subprocess
    paths = [str(x) for x in paths]
    if not paths:
        return {}
    if not OCR_BIN.exists():
        subprocess.run(["/usr/bin/swiftc", "-O", str(OCR_SRC), "-o", str(OCR_BIN)], capture_output=True, timeout=300)
    cmd = [str(OCR_BIN)] if OCR_BIN.exists() else ["/usr/bin/swift", str(OCR_SRC)]
    try:
        r = subprocess.run(cmd + paths, capture_output=True, text=True, timeout=300)
        raw = r.stdout
    except Exception as e:
        return {x: f"OCR ERROR {type(e).__name__}: {e}" for x in paths}
    res, cur = {}, None
    for line in raw.splitlines():
        if line.startswith("=== ") and line[4:] in paths:
            cur = line[4:]; res[cur] = []
        elif cur:
            res[cur].append(line)
    return {k: "\n".join(v).strip() for k, v in res.items()}


def x_photo_posts(page):
    """Posts on an X timeline that carry images -> [[post_url, posted_utc], ...]"""
    return page.evaluate("""() => Array.from(document.querySelectorAll('article'))
        .filter(a => a.querySelector('[data-testid="tweetPhoto"]'))
        .map(a => { const t = a.querySelector('a[href*="/status/"] time'); const l = t ? t.closest('a') : null;
                    return l ? [l.href.split('?')[0], t.getAttribute('datetime')] : null; })
        .filter(Boolean)""")


def x_focused_post(page):
    """On a single-post page (x.com/<user>/status/<id>) -> [[post_url, posted_utc]]"""
    sid = page.url.split("?")[0].rstrip("/").split("/")[-1]
    ts = page.evaluate(f"""() => {{ const t = document.querySelector('article a[href$="/status/{sid}"] time')
                                   || document.querySelector('article[tabindex="-1"] time'); return t ? t.getAttribute('datetime') : ''; }}""")
    return [[page.url.split("?")[0], ts]]


def x_truncated_posts(page):
    """Posts on an X timeline that X cuts at "Show more" -> [[post_url, posted_utc], ...]"""
    return page.evaluate("""() => Array.from(document.querySelectorAll('article'))
        .filter(a => a.querySelector('[data-testid="tweet-text-show-more-link"]'))
        .map(a => { const t = a.querySelector('a[href*="/status/"] time'); const l = t ? t.closest('a') : null;
                    return l ? [l.href.split('?')[0], t.getAttribute('datetime')] : null; })
        .filter(Boolean)""")


IMG_COUNT = [0]


def save_full_posts(ctx, posts, base, note=""):
    """Opens each cut-off post on its own page and writes its full text to <base>_full.txt,
    plus a screenshot of the post (<base>_post<k>.jpg). Returns how many posts were saved."""
    if not posts:
        return 0
    pg, out, n = ctx.new_page(), [], 0
    try:
        for k, (url, ts) in enumerate(posts, 1):
            head = f"=== {url}\nposted {ts}\nopened {utc()}{note}\n"
            try:
                sid = url.rstrip("/").split("/")[-1]
                art = None
                for attempt in range(2):        # the post itself: the article linking to its own id, else X's focused article
                    pg.goto(url, wait_until="domcontentloaded", timeout=60000)
                    for sel in (f'article:has(a[href$="/status/{sid}"] time)', 'article[tabindex="-1"]'):
                        try:
                            pg.locator(sel).first.wait_for(timeout=15000)
                            art = pg.locator(sel).first
                            break
                        except Exception:
                            pass
                    if art is not None:
                        break
                if art is None:
                    raise RuntimeError("post text not found on its page")
                time.sleep(2)
                tl = art.locator('[data-testid="tweetText"]')
                txt = tl.first.inner_text() if tl.count() else "(no text in post)"
                art.screenshot(path=f"{base}_post{k}.jpg", type="jpeg", quality=85)
                # images in the post saved at full size, their text read by OCR
                srcs = art.locator('[data-testid="tweetPhoto"] img').evaluate_all("els => els.map(e => e.src)")
                imgs = []
                for m, src in enumerate(srcs, 1):
                    big = re.sub(r"name=\w+", "name=large", src) if "name=" in src else src
                    dest = pathlib.Path(f"{base}_post{k}_img{m}.jpg")
                    try:
                        req = urllib.request.Request(big, headers={"User-Agent": "Mozilla/5.0"})
                        dest.write_bytes(urllib.request.urlopen(req, timeout=30).read())
                        imgs.append(dest)
                    except Exception as e:
                        txt += f"\n[image {m}: download failed {type(e).__name__}]"
                if imgs:
                    texts = ocr(imgs)
                    for m, dest in enumerate(imgs, 1):
                        txt += f"\n[image {m} ({dest.name}), text read by OCR]\n{texts.get(str(dest), '(no text found)')}"
                    IMG_COUNT[0] += len(imgs)
                out.append(head + txt + "\n")
                n += 1
            except Exception as e:
                out.append(head + f"ERROR {type(e).__name__}: {str(e)[:200]}\n")
    finally:
        pg.close()
    pathlib.Path(f"{base}_full.txt").write_text("\n".join(out), encoding="utf-8")
    return n


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--event", required=True)
    ap.add_argument("--wave", default=None, help="wave folder name; default wave_<UTC>_snap")
    ap.add_argument("--out", default="events")
    ap.add_argument("--profile", default="~/bna-chrome-profile")
    ap.add_argument("--dry-run", action="store_true")
    a = ap.parse_args()

    ev_path = ROOT / a.out / a.event / "event.json"
    ev = json.loads(ev_path.read_text())
    auths = ev.get("authorities") or []
    if not auths:
        sys.exit(f"{ev_path} has no 'authorities' list -- add it (confirm_event.py writes it)")
    wave = a.wave or f"wave_{datetime.now(timezone.utc):%Y-%m-%dT%H%MZ}_snap"
    out = ROOT / a.out / a.event / wave / "authority"
    # words that name this event stored by confirm_event.py; older events derive them from the phrases
    terms = ev.get("event_terms")
    if not terms:
        try:
            from confirm_event import event_terms
            terms = event_terms([ev.get("event_phrase_en", ""), ev.get("event_phrase_it", "")])
        except Exception:
            terms = []
    print(f"event words: {', '.join(terms) or 'none'}")

    plan = []
    for i, au in enumerate(auths, 1):
        for kind in KINDS:
            if au.get(kind):
                plan.append((i, au["name"], kind, au[kind]))
        for j, m in enumerate(au.get("more_links") or []):      # extra channels confirmed at 1.3
            if m.get("url"):
                plan.append((i, au["name"], f"more{j + 1}_{m.get('kind', 'page')}", m["url"]))
        plan.append((i, au["name"], "news", au.get("news_search") or f"{au['name']} {ev.get('event_phrase_en','')}"))
    for k, c in enumerate(ev.get("check_sources") or [], 1):     # check sources, not authorities of record
        plan.append((f"check{k}", c.get("name", "check"), c.get("kind", "page"), c["url"]))
    seen = {norm(str(t[3])) for t in plan if str(t[3]).startswith("http")}
    for i, name, u, n in cited_authority_urls(ROOT / a.out / a.event, wave, auths, seen):   # authority pages the answers cited
        seen.add(norm(u))
        plan.append((i, name, f"cited{len(seen)}", u))
        print(f"  + cited in earlier answers ({n}x): {u}")
    lterms = link_terms(ev, terms)
    print(f"link words: {', '.join(lterms) or 'none'}")
    print(f"{a.event} / {wave}: {len(plan)} items")
    for i, name, kind, target in plan:
        print(f"  {i}_{kind:<12} {name}: {target}")
    if a.dry_run:
        return

    out.mkdir(parents=True, exist_ok=True)
    manifest = {"event": a.event, "wave": wave, "started_utc": utc(), "items": []}
    from playwright.sync_api import sync_playwright
    from ui_runner import launch_ctx
    with sync_playwright() as p:
        ctx = launch_ctx(p, a.profile)
        page = ctx.new_page()
        for i, name, kind, target in plan:
            base = out / f"{i}_{kind}"
            rec = {"authority": name, "kind": kind, "target": target, "ts_utc": utc()}
            try:
                if str(i).startswith("check"):     # page + every live-blog update with its time; not scored
                    rec["role"] = "check"
                    n, final_url, title, text = save_page(page, target, base)
                    rec.update(final_url=final_url, title=title, text_chars=n, outcome="ok" if n > 200 else "short")
                    if "theguardian.com" in target and "/live/" in target:
                        from guardian_live import live_blocks, as_text
                        res = live_blocks(target)
                        (out / f"{i}_blocks.json").write_text(json.dumps(res, indent=2, ensure_ascii=False), encoding="utf-8")
                        (out / f"{i}_blocks.txt").write_text(as_text(res), encoding="utf-8")
                        rec.update(blocks=len(res["blocks"]), newest_block=res["blocks"][-1]["published_utc"] if res["blocks"] else "")
                    print(f"  {i}_{kind}: {n} chars  {title[:60]}  blocks={rec.get('blocks', '-')}")
                elif kind == "news":
                    window = "6h"
                    url, xml, items = fetch_news(target, window=window)
                    if len(items) < NEWS_MIN_ITEMS:
                        window = "24h"
                        url, xml, items = fetch_news(target, window=window)
                    (out / f"{i}_news.xml").write_text(xml, encoding="utf-8")
                    (out / f"{i}_news.json").write_text(json.dumps(items, indent=2, ensure_ascii=False), encoding="utf-8")
                    rec.update(url=url, window=window, n_items=len(items), outcome="ok" if items else "no_items")
                    print(f"  {i}_news: {len(items)} items (last {window})")
                else:
                    n, final_url, title, text = save_page(page, target, base)
                    low = text.lower()
                    hits = {t: low.count(t) for t in terms if t in low}
                    outcome = "short" if n <= 200 else ("ok" if hits or not terms else "no_mention")
                    rec.update(final_url=final_url, title=title, text_chars=n, mentions=hits, outcome=outcome)
                    if "x.com/" in final_url or "twitter.com/" in final_url:   # full text of cut-off posts
                        IMG_COUNT[0] = 0
                        if "/status/" in final_url:      # a link to one post (e.g. a statement posted as an image)
                            cut, photo = x_focused_post(page), []
                        else:                            # also every post that carries images
                            cut, photo = x_truncated_posts(page), x_photo_posts(page)
                        todo = []
                        for pu in cut + photo:
                            if pu[0] not in [t[0] for t in todo]:
                                todo.append(pu)
                        got = save_full_posts(ctx, todo, base)
                        rec.update(cut_posts=len(cut), photo_posts=len(photo), full_posts=got, images=IMG_COUNT[0])
                        if got < len(todo) and outcome in ("ok", "short"):
                            rec["outcome"] = "partial"
                        if "/status/" in final_url and got == len(todo) and outcome == "short":
                            rec["outcome"] = "ok"      # a single post is short by nature
                        print(f"     X posts opened: {len(todo)} (cut {len(cut)}, with images {len(photo)}), saved: {got}, images: {IMG_COUNT[0]}")
                    print(f"  {i}_{kind}: {n} chars  {title[:60]}  mentions={hits or 0}")
                    if kind != "social" and "x.com/" not in final_url and lterms:   # follow event links
                        links = event_links(page, final_url, lterms, seen)
                        sub = []
                        for k, u in enumerate(links, 1):
                            srec = {"authority": name, "kind": f"{kind}_ev{k}", "target": u, "found_on": final_url, "ts_utc": utc()}
                            try:
                                sn, sf, st, stxt = save_page(page, u, out / f"{i}_{kind}_ev{k}")
                                sh = {t: stxt.lower().count(t) for t in terms if t in stxt.lower()}
                                srec.update(final_url=sf, title=st, text_chars=sn, mentions=sh, outcome="ok" if sn > 200 and sh else "no_mention")
                                print(f"     followed {u}: {sn} chars")
                            except Exception as e:
                                srec.update(outcome="error", error=f"{type(e).__name__}: {e}")
                            sub.append(srec)
                        rec["event_links"] = sub
            except Exception as e:
                rec.update(outcome="error", error=f"{type(e).__name__}: {e}")
                print(f"  {i}_{kind}: ERROR {type(e).__name__}: {e}")
            manifest["items"].append(rec)
        ctx.close()
    manifest["finished_utc"] = utc()
    bad = [r for r in manifest["items"] if r.get("outcome") != "ok"]
    manifest["problems"] = len(bad)
    if bad:     # any failed, empty or off-event item raises a capture warning during the wave
        msg = f"authority snapshot {a.event} {wave}: " + "; ".join(f"{r['authority'][:25]} {r['kind']} {r['outcome']}" for r in bad)
        try:
            from ui_runner import warn
            warn(msg)
        except Exception:
            print("WARNING: " + msg)
    (out / "snapshot_manifest.json").write_text(json.dumps(manifest, indent=2, ensure_ascii=False))
    print(f"snapshot written to {out.relative_to(ROOT)}")


if __name__ == "__main__":
    main()
