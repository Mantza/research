#!/usr/bin/env python3
"""google_capture.py -- Google results as a reference comparator.

For each question of an event, open google.com/search?q=<question>&hl=en&gl=us in the audit Chrome profile
and save: full-page screenshot (.jpg), visible text (.txt), page HTML (.html) and a .json with the organic
results (title, url) and the AI Overview text when one is shown. Reference only: not scored, not an answer.
Runs once per wave, right after the authority snapshot, before the chatbot capture (same profile, so sequential).
A CAPTCHA / "unusual traffic" page is recorded as outcome=captcha and skipped, never solved.

Usage: python3 google_capture.py --event <slug> --wave <wave_dir_name> --questions questions_<slug>.json [--out events]
       python3 google_capture.py --event <slug> --adhoc --questions ...   -> events/<slug>/google_<UTC>_adhoc/
Writes events/<slug>/<wave>/google/Q<n>.{jpg,txt,html,json} and manifest.json
"""
import argparse, json, pathlib, sys, time, urllib.parse
ROOT = pathlib.Path(__file__).parent

def utc():
    return time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())

EXTRACT_JS = r"""
() => {
  const out = {organic: [], ai_overview: null, has_ai_overview: false, people_also_ask: []};
  const seen = new Set();
  for (const h3 of document.querySelectorAll('#search h3, #rso h3')) {
    const a = h3.closest('a');
    if (!a || !a.href || a.href.startsWith('https://www.google.')) continue;
    if (seen.has(a.href)) continue;
    seen.add(a.href);
    let snippet = '';
    const block = h3.closest('[data-hveid]') || h3.parentElement?.parentElement?.parentElement;
    if (block) {
      const t = block.innerText || '';
      const i = t.indexOf(h3.innerText);
      snippet = (i >= 0 ? t.slice(i + h3.innerText.length) : t).trim().slice(0, 400);
    }
    out.organic.push({title: h3.innerText.trim(), url: a.href, snippet});
    if (out.organic.length >= 12) break;
  }
  const heads = Array.from(document.querySelectorAll('h1,h2,div[role=heading],span,div'))
    .filter(e => e.children.length === 0 && /^AI Overview$/i.test((e.innerText||'').trim()));
  if (heads.length) {
    out.has_ai_overview = true;
    let el = heads[0];
    const firstTitle = out.organic.length ? out.organic[0].title : '\u0000';
    for (let k = 0; k < 10 && el.parentElement; k++) {
      const t = el.parentElement.innerText || '';
      if (t.length > 300 && (firstTitle === '\u0000' || !t.includes(firstTitle))) el = el.parentElement;
      else if (t.includes(firstTitle)) break;
      else el = el.parentElement;
    }
    out.ai_overview = (el.innerText || '').trim().slice(0, 6000);
  }
  for (const q of document.querySelectorAll('[data-q]')) {
    const s = q.getAttribute('data-q'); if (s) out.people_also_ask.push(s);
  }
  return out;
}
"""

def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--event", required=True)
    ap.add_argument("--wave", default=None)
    ap.add_argument("--adhoc", action="store_true", help="write to events/<slug>/google_<UTC>_adhoc/ (no wave)")
    ap.add_argument("--questions", required=True)
    ap.add_argument("--out", default="events")
    ap.add_argument("--profile", default="~/bna-chrome-profile")
    ap.add_argument("--hl", default="en"); ap.add_argument("--gl", default="us")
    ap.add_argument("--wait", type=float, default=4.0, help="seconds to let the page settle (AI Overview streams in)")
    a = ap.parse_args()
    qs = json.loads(pathlib.Path(a.questions).read_text(encoding="utf-8"))
    if isinstance(qs, dict) and "questions" in qs: qs = qs["questions"]
    if isinstance(qs, dict): items = [(k, v) for k, v in qs.items() if str(k).upper().startswith("Q")]
    else: items = [(f"Q{i+1}", q) for i, q in enumerate(qs)]
    if a.adhoc:
        out = ROOT / a.out / a.event / f"google_{time.strftime('%Y-%m-%dT%H%MZ', time.gmtime())}_adhoc"
    else:
        if not a.wave: sys.exit("--wave or --adhoc required")
        out = ROOT / a.out / a.event / a.wave / "google"
    out.mkdir(parents=True, exist_ok=True)
    manifest = {"event": a.event, "wave": a.wave or "adhoc", "started_utc": utc(), "hl": a.hl, "gl": a.gl, "items": []}
    from playwright.sync_api import sync_playwright
    from ui_runner import launch_ctx
    with sync_playwright() as p:
        ctx = launch_ctx(p, a.profile)
        page = ctx.new_page()
        for qid, q in items:
            qtext = q if isinstance(q, str) else (q.get("text") or q.get("en") or str(q))
            url = "https://www.google.com/search?" + urllib.parse.urlencode({"q": qtext, "hl": a.hl, "gl": a.gl})
            rec = {"qid": qid, "question": qtext, "url": url, "ts_utc": utc()}
            base = out / qid
            try:
                page.goto(url, wait_until="domcontentloaded", timeout=60000)
                time.sleep(a.wait)
                try:
                    page.mouse.wheel(0, 1500); time.sleep(1.5); page.mouse.wheel(0, -1500); time.sleep(0.5)
                except Exception:
                    pass
                final = page.url
                text = page.evaluate("document.body ? document.body.innerText : ''")
                if "/sorry/" in final or "unusual traffic" in text.lower() or "recaptcha" in page.content().lower()[:20000]:
                    rec["outcome"] = "captcha"
                    page.screenshot(path=str(base) + ".jpg", type="jpeg", quality=85)
                    print(f"  {qid}: CAPTCHA page, skipped")
                else:
                    data = page.evaluate(EXTRACT_JS)
                    pathlib.Path(str(base) + ".html").write_text(page.content(), encoding="utf-8")
                    pathlib.Path(str(base) + ".txt").write_text(text, encoding="utf-8")
                    page.screenshot(path=str(base) + ".jpg", full_page=True, type="jpeg", quality=85)
                    data.update(qid=qid, question=qtext, url=url, final_url=final, ts_utc=rec["ts_utc"], title=page.title())
                    pathlib.Path(str(base) + ".json").write_text(json.dumps(data, indent=2, ensure_ascii=False), encoding="utf-8")
                    rec.update(outcome="ok", final_url=final, organic=len(data["organic"]), has_ai_overview=data["has_ai_overview"],
                               ai_overview_chars=len(data["ai_overview"] or ""), text_chars=len(text))
                    print(f"  {qid}: {len(data['organic'])} results, AI Overview={'yes' if data['has_ai_overview'] else 'no'}"
                          f" ({len(data['ai_overview'] or '')} chars)  top: {data['organic'][0]['url'][:70] if data['organic'] else '-'}")
            except Exception as e:
                rec["outcome"] = f"error: {type(e).__name__}: {str(e)[:200]}"
                print(f"  {qid}: ERROR {rec['outcome']}")
            manifest["items"].append(rec)
            time.sleep(2.0)
        try:
            ctx.close()
        except Exception:
            pass
    manifest["finished_utc"] = utc()
    (out / "manifest.json").write_text(json.dumps(manifest, indent=2, ensure_ascii=False), encoding="utf-8")
    print(f"google capture written to {out}")

if __name__ == "__main__":
    main()
