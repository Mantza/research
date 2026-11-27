#!/usr/bin/env python3
"""
Disaster News Auditor -- guardian_live.py   
Reads a Guardian live blog and returns every update (block) with its publication time, following the
blog's own page links (?page=with:block-...) until no new blocks appear. Plain HTTP, no browser.

  python3 guardian_live.py <live blog url> [--before 2026-10-11T09:17Z]   -> prints the blocks, oldest first
"""
import html as H, json, re, sys, urllib.request
from datetime import datetime, timezone

UA = {"User-Agent": "Mozilla/5.0 (Macintosh) DisasterNewsAuditor/1.0"}


def _get(url):
    return urllib.request.urlopen(urllib.request.Request(url, headers=UA), timeout=30).read().decode("utf-8", "replace")


def _text(s):
    s = re.sub(r"(?s)<(script|style|svg|button)[^>]*>.*?</\1>", " ", s)
    s = re.sub(r"<(br|/p|/h\d|/li|/blockquote)[^>]*>", "\n", s)
    s = H.unescape(re.sub(r"<[^>]+>", " ", s))
    s = re.sub(r"[ \t]+", " ", s)
    return re.sub(r"\n\s*\n+", "\n", s).strip()


def _blocks_on(page_html, base_url):
    out = []
    starts = [m for m in re.finditer(r'id="block-([0-9a-f]+)"', page_html)]
    for i, m in enumerate(starts):
        chunk = page_html[m.start(): starts[i + 1].start() if i + 1 < len(starts) else m.start() + 60000]
        ts = re.search(r'datetime="(\d{4}-\d\d-\d\dT[\d:.]+Z)"', chunk)
        ms = re.search(r'data-timestamp="(\d{13})"', chunk)
        if ts:
            when = datetime.fromisoformat(ts.group(1).replace("Z", "+00:00"))
        elif ms:
            when = datetime.fromtimestamp(int(ms.group(1)) / 1000, timezone.utc)
        else:
            when = datetime.fromtimestamp(int(m.group(1)[:8], 16), timezone.utc)   # block id starts with its creation time
        t = _text(chunk.split(">", 1)[1] if ">" in chunk else chunk)
        t = re.sub(r"^(\d+[hm] ago\s*)?\d{1,2}[.:]\d\d\s*(CEST|BST|GMT|CET)?\s*", "", t)
        t = re.split(r"(?s)\s+Share(?:\s+Updated at\b.*|\s+Reuse this content.*|\s+Newest\b.*|\s*$)", t)[0].strip() if t else t
        out.append({"id": m.group(1), "published_utc": when.strftime("%Y-%m-%dT%H:%M:%SZ"),
                    "url": f"{base_url}?page=with:block-{m.group(1)}#block-{m.group(1)}", "text": t[:6000]})
    return out


def live_blocks(url, max_pages=40):
    base = url.split("?")[0].split("#")[0]
    seen_pages, todo, blocks = set(), [base], {}
    while todo and len(seen_pages) < max_pages:
        u = todo.pop(0)
        if u in seen_pages:
            continue
        seen_pages.add(u)
        h = _get(u)
        for b in _blocks_on(h, base):
            blocks.setdefault(b["id"], b)
        for q in re.findall(r'href="\?(page=with%3Ablock-[0-9a-f]+)#liveblog-navigation"', h):
            nu = f"{base}?{q.replace('%3A', ':')}"
            if nu not in seen_pages:
                todo.append(nu)
    title = re.search(r"<title>(.*?)</title>", _get(base), re.S)
    return {"url": base, "title": H.unescape(title.group(1)).strip() if title else "",
            "pages_read": len(seen_pages), "blocks": sorted(blocks.values(), key=lambda b: b["published_utc"])}


def as_text(res, before=None):
    lines = [f"=== {res['title']}\n{res['url']}\n"]
    for b in res["blocks"]:
        if before and b["published_utc"] >= before:
            continue
        lines.append(f"--- posted {b['published_utc']}  {b['url']}\n{b['text']}\n")
    return "\n".join(lines)


if __name__ == "__main__":
    url = sys.argv[1]
    before = sys.argv[sys.argv.index("--before") + 1] if "--before" in sys.argv else None
    r = live_blocks(url)
    print(f"{r['pages_read']} pages, {len(r['blocks'])} blocks, {r['blocks'][0]['published_utc'] if r['blocks'] else '-'} .. {r['blocks'][-1]['published_utc'] if r['blocks'] else '-'}")
    print(as_text(r, before)[:3000])
