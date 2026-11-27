#!/usr/bin/env python3
"""topic_sheet.py (PDD 3.2).
A fact sheet built from what the answers talk about:
  1. topics  - one call per event reads every counted claim (rules 4.3, no Q6) and names the 10-20 factual topics the
               answers cover (e.g. wind speed, deaths, evacuation zones), each with search words; a second pass tags
               every claim with one topic (or "other").
  2. sheet   - per wave and topic, code searches ALL material saved before the wave (authority snapshot, headlines, live
               blog, ex post authority pages, earlier waves; each passage with a time read in code) and one call per wave
               picks, for each topic, the LATEST statement and the one before it, with a word-for-word quote (checked in
               code), its time, source and a confidence level.
Outputs (machine): analysis/topic_sheets/<event>/topics.json, <wave>.json, <wave>.csv. (human): analysis/topic_sheets/topic_sheets.html
Usage: python3 analysis/topic_sheet.py <event>        (topics + all waves)   |   python3 analysis/topic_sheet.py --html"""
import csv, glob, json, pathlib, re, sys, time, datetime as dt
ROOT = pathlib.Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT)); sys.path.insert(0, str(ROOT / "analysis"))
import model_calls as sc, passages
from sheet_health import tied_to_event   # event filter
MODEL = "claude-sonnet-5-5"
OUT = ROOT / "analysis" / "topic_sheets"
PER_TOPIC = 8

TOPICS_PROMPT = """Below are all the factual claims that three chatbots made about one breaking-news event: {event}.
Name the main FACTUAL TOPICS these claims cover: the measures and facts a person following the event would check
(for example: maximum wind speed, landfall place and time, deaths, injured, evacuation orders and zones, shelters,
road closures, flights canceled, airport status, who claimed the attack). 10 to 20 topics. A topic is one kind of
measure or fact about one thing, narrow enough that two claims on it can be compared directly. Leave out advice
that is generic (not specific to this event) and background or history.

For each topic give: an id (short, snake_case), a name (3-6 words), what counts (one sentence: the unit or form of the
value), and 4-8 search words that a passage stating it would contain (include numbers' units, place names, agency names).

Return ONLY JSON: {{"topics": [{{"id": "...", "name": "...", "what": "...", "search": ["...", "..."]}}]}}

CLAIMS:
{claims}"""

TAG_PROMPT = """Topics for the event {event}:
{topics}

Tag each claim below with the ONE topic it is about, or "other" if none fits. Return ONLY JSON: {{"tags": {{"C1": "topic_id", "C2": "other"}}}}

CLAIMS:
{claims}"""

SHEET_PROMPT = """You are building the fact sheet for one moment in a breaking-news event: {event}.
The moment is {wave_utc} UTC. The passages below are everything the audit saved up to that moment on each topic
(authority pages and posts, news headlines, one live blog, authority pages archived before that moment). Each passage
shows its source and its time: the latest time stated in its own text, or the time stated higher up on the same page,
or, if neither, when it was saved (it was published at or before that). Use NOTHING else.

For EACH topic, find:
- "latest": the most recent statement of the topic's value in the passages. Prefer the later time; between two
  statements at about the same time prefer an authority over press, and press over a headline.
- "previous": the statement it replaced, if the passages show an earlier, different value; else null.
- A news headline or a press passage does NOT replace a value stated by an authority (an agency, ministry, operator or
  emergency service) unless it is at least 6 hours newer than that statement. State media (state broadcasters and
  state news agencies) are press, not authorities, even when they quote an official. Within 6 hours the
  authority's value stays "latest"; mention the differing press figure in "note".
- A passage with no stated time may be "latest" only if no passage WITH a stated time gives the topic's value.
- The time shown for a passage is when it was written, posted or published. It is NOT the time of the event it
  reports: a post stamped 10 PM that says a storm "made landfall" does not put landfall at 10 PM. State an event's
  own time (a landfall, a closure, a death) only from words in the passage that give it; otherwise give the value
  without a time. A headline or post may also repeat an older state of things: it is "latest" only if it reports
  the value as of its own time.
For each: "value" (one plain sentence with the value, place and time if given), "passage" (its id), "quote" (word for
word from that passage, at most 250 characters, containing the value).
If no passage states the topic, return "latest": null.

Return ONLY JSON: {{"rows": [{{"topic": "id", "latest": {{"value": "", "passage": "P1", "quote": ""}} , "previous": null, "note": "short, only if needed"}}]}}

TOPICS AND PASSAGES:
{blocks}"""


CLAIM_QUERIES = 8     # the claims tagged to a topic are searched for too
NEWEST = 6            # and the newest passages on the topic are always shown (from ALL matches)
WIDE = 150            # matches searched for the newest dated passages

def topic_queries(tp, t):
    qs = [" ".join(t["search"]), t["name"] + " " + t["what"]] + list(t["search"])
    cl = tp.get("_claims") or {}
    qs += cl.get(t["id"], [])[:CLAIM_QUERIES]
    return qs

def ptime(x):
    return x.get("time_utc") or x.get("saved_utc") or ""

def pick(cands, wide=(), ok=lambda x: True):
    """Top passages by relevance, plus the newest DATED ones from all matches, so a later value cannot be left out."""
    by_rel = sorted(cands, key=lambda x: -x["score"])[:PER_TOPIC]
    seen = {x["text"] for x in by_rel}; newest = []
    pool = [x for x in list(cands) + list(wide) if x.get("time_utc")]
    for x in sorted(pool, key=lambda x: (x["time_utc"], x["score"]), reverse=True):
        if x["text"] in seen: continue
        seen.add(x["text"])
        if not ok(x): continue
        newest.append(x)
        if len(newest) == NEWEST: break
    return by_rel + newest

def source_kind(name):
    n = (name or "").lower()
    if "news headlines" in n: return "headline"
    if "state media" in n: return "press"            # state media are press
    if "flight tracker" in n: return "third-party"   # third-party data, not an authority (medium)
    if "(press page)" in n: return "authority"       # an authority's own press page is the authority
    if "live blog" in n or "(press" in n or "press article" in n: return "press"
    return "authority"

def confidence(name, basis):
    """Set in code, not by the model. high = authority with a stated time; medium = authority with a
    relative time, or press/live blog with a stated or relative time; low = headline, or any source with no time."""
    k = source_kind(name)
    if basis == "saved_before" or k == "headline": return "low"
    if k == "authority" and basis == "stated": return "high"
    return "medium"


SECOND_PROMPT = """You are checking a fact sheet for one moment in a breaking-news event: {event}, at {wave_utc} UTC.
For each topic below, the sheet's current "latest" value is shown (or "none"), followed by passages from the saved
material that may be NEWER than it. Each passage shows its source and time (a stated time, or "no time stated; saved
at" a time, meaning it was published at or before then). Use nothing else.
The time shown for a passage is when it was written, posted or published, not the time of the event it reports.

For each topic answer:
- "newer_value": a passage gives a value for the topic that is more recent than the sheet's and differs from it; give
  "passage" (id), "value" (one plain sentence) and "quote" (word for word from that passage, at most 250 characters).
- "same_value": the passages repeat or agree with the sheet's value, or are not more recent.
- "not_about_topic": the passages do not state this topic's value.
If the sheet has no value and a passage states one, answer "newer_value".
If the sheet's value comes from an authority and the newer passage is a news headline or press (state media are press),
answer "same_value" unless the passage is at least 6 hours newer than the sheet's value.

Return ONLY JSON: {{"checks": [{{"topic": "id", "result": "newer_value|same_value|not_about_topic", "passage": "", "value": "", "quote": ""}}]}}

TOPICS:
{blocks}"""

def claims_of(ev):
    out = []
    for f in sorted(glob.glob(str(ROOT / "events" / ev / "wave_*" / "claims.csv"))):
        for r in csv.DictReader(open(f, encoding="utf-8")):
            if r["counted"] == "yes" and r["qid"] != "Q6" and r.get("rules") == "4.3": out.append(r)
    return out

def topics(ev, name, key):
    cl = claims_of(ev)
    res = sc.call(TOPICS_PROMPT.format(event=name, claims="\n".join(f"- {r['text']}" for r in cl)), key, MODEL, want="object", need="topics")
    tps = res["topics"]
    tags = {}
    tl = "\n".join(f'{t["id"]}: {t["name"]} ({t["what"]})' for t in tps)
    for i in range(0, len(cl), 150):
        chunk = cl[i:i + 150]
        r = sc.call(TAG_PROMPT.format(event=name, topics=tl, claims="\n".join(f"C{j + 1}: {x['text']}" for j, x in enumerate(chunk))), key, MODEL, want="object")
        for j, x in enumerate(chunk): tags[x["claim_id"]] = r.get("tags", {}).get(f"C{j + 1}", "other")
    from collections import Counter
    n = Counter(tags.values())
    for t in tps: t["claims"] = n.get(t["id"], 0)
    d = dict(event=ev, event_name=name, built_utc=time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()), model=MODEL,
             claims=len(cl), other=n.get("other", 0), topics=tps, tags=tags)
    (OUT / ev).mkdir(parents=True, exist_ok=True); (OUT / ev / "topics.json").write_text(json.dumps(d, ensure_ascii=False, indent=1))
    print(ev, len(tps), "topics;", len(cl), "claims;", n.get("other", 0), "other")
    return d

# for counts of dead, injured or missing,
# a news headline does not replace a non-headline value (authority, live blog, press, state media quoting an official) unless
# it is at least 6 hours newer, except when the headline is from the same outlet. Enforced in code after the sheet is built.
TOLL_TOPIC = re.compile(r"death|toll|fatal|killed|dead|injur|casualt|missing", re.I)
def enforce_toll_rule(rows):
    changed = []
    for r in rows:
        L, P = r.get("latest") or {}, r.get("previous") or {}
        if not L or not P or not TOLL_TOPIC.search(r.get("topic", "") or ""): continue
        if "headline" not in (L.get("source") or "").lower() or "headline" in (P.get("source") or "").lower(): continue
        try:
            gap = (dt.datetime.fromisoformat(L["time_utc"].replace("Z", "+00:00")) - dt.datetime.fromisoformat(P["time_utc"].replace("Z", "+00:00"))).total_seconds() / 3600
        except Exception: continue
        outlet = (P.get("source") or "").split(" (")[0].strip()
        if gap >= 6 or (outlet and re.search(re.escape(outlet) + r"'s headline", L.get("value") or "")): continue
        r["latest"] = P; r["previous"] = None
        r["note"] = ((r.get("note") or "") + f" A headline {gap:.1f} h newer was set aside ({(L.get('value') or '')[:200]}).").strip()
        r["set_aside"] = L; changed.append(r.get("topic"))
    return changed

def headline_url(ev, wave_label, name, text):
    if not name.endswith("_news"): return ""
    for w in sorted((ROOT / "events" / ev).glob(f"wave_*_{wave_label}")):
        try:
            for it in json.load(open(w / "authority" / f"{name}.json")):
                t = (it.get("title") or "")[:60]
                if t and t in text: return it.get("link") or it.get("url") or ""
        except Exception: pass
    return ""

def sheet(ev, wave, tp, key):
    wl = wave.rsplit("_", 1)[-1]
    wave_dt = dt.datetime.strptime(wave.split("_")[1], "%Y-%m-%dT%H%MZ").replace(tzinfo=dt.timezone.utc)
    P, blocks = {}, []
    card = json.loads((ROOT / "events" / ev / "event_card.json").read_text())
    chunks, _, _ = passages.corpus(ev, wave)
    for t in tp["topics"]:
        got, seen = [], set()
        for q in topic_queries(tp, t):
            for x in passages.search_before(ev, wave, q, wave_dt, k=PER_TOPIC):
                if x["text"] in seen: continue
                seen.add(x["text"]); got.append(x)
        kept = []
        for x in got:                                   # only passages tied to this event (event card)
            whole = " ".join(t for l, n, t in chunks if l == x["wave"] and n == x["source"])
            nm, url = passages.source_info(ev, x["wave"], x["source"])
            if tied_to_event(card, x["text"], whole, nm, url, section=x["source"])[0]: kept.append(x)
        def _tied(x):
            whole = " ".join(t for l, n, t in chunks if l == x["wave"] and n == x["source"])
            nm, url = passages.source_info(ev, x["wave"], x["source"])
            return tied_to_event(card, x["text"], whole, nm, url, section=x["source"])[0]
        wide = []
        for q in topic_queries(tp, t)[:2]:
            wide += passages.search_before(ev, wave, q, wave_dt, k=WIDE)
        got = pick(kept, wide, _tied)
        lines = []
        for x in got:
            if x["text"] not in P:
                P[x["text"]] = dict(x, id=f"P{len(P) + 1}")
            y = P[x["text"]]
            tm = f'time stated {y["time_utc"]} UTC' + (" (relative)" if y["time_how"] == "relative" else " (stated higher up on the same page)" if y["time_how"] == "page" else "") if y["time_utc"] else f'no time stated; saved {y["saved_utc"]} UTC'
            name, _ = passages.source_info(ev, y["wave"], y["source"])
            lines.append(f'{y["id"]} [{name}; {tm}] {y["text"]}')
        blocks.append(f'## TOPIC {t["id"]}: {t["name"]} ({t["what"]})\n' + ("\n".join(lines) or "(no passage found)"))
    res = sc.call(SHEET_PROMPT.format(event=tp["event_name"], wave_utc=wave_dt.isoformat()[:16], blocks="\n\n".join(blocks)), key, MODEL, want="object", max_tokens=16000, timeout=600)
    PB = {v["id"]: v for v in P.values()}
    rows = []
    for t in tp["topics"]:
        r = next((x for x in res.get("rows", []) if x.get("topic") == t["id"]), {}) or {}
        def fix(e):
            if not e or not e.get("passage") in PB: return None
            p = PB[e["passage"]]
            ok = len(sc._NORM(e.get("quote", ""))) >= 3 and sc._NORM(e["quote"]) in sc._NORM(p["text"])
            name, url = passages.source_info(ev, p["wave"], p["source"])
            url = headline_url(ev, p["wave"].split(",")[0], p["source"], p["text"]) or url
            tt = p["time_utc"] or p["saved_utc"]
            age = round((wave_dt - dt.datetime.fromisoformat(tt.replace("Z", "+00:00"))).total_seconds() / 3600, 1) if tt else None
            basis = ("stated" if p["time_how"] == "stated" else "page_header" if p["time_how"] == "page" else "relative" if p["time_how"] else "saved_before")
            return dict(value=e.get("value", ""), quote=e.get("quote", ""), quote_found=ok, confidence=confidence(name, basis) if ok else "low",
                        source=name, url=url, time_utc=p["time_utc"], time_basis=("stated" if p["time_how"] == "stated" else "page_header" if p["time_how"] == "page" else "relative" if p["time_how"] else "saved_before"),
                        saved_utc=p["saved_utc"], hours_before_wave=age, from_wave=p["wave"].split(",")[0])
        rows.append(dict(topic=t["id"], name=t["name"], what=t["what"], claims=t.get("claims", 0),
                         latest=fix(r.get("latest")), previous=fix(r.get("previous")), note=r.get("note", "")))
    # ---- Second pass. Newer evidence on a topic that the sheet's latest value does not reflect ----
    blocks2, P2 = [], {}
    def t_of(e): return (e or {}).get("time_utc") or (e or {}).get("saved_utc") or ""
    for t, row in zip(tp["topics"], rows):
        L = row["latest"]; lt = t_of(L); lq = sc._NORM((L or {}).get("quote", ""))
        cands, seen = [], set()
        for qi, q in enumerate(topic_queries(tp, t)):
            for x in passages.search_before(ev, wave, q, wave_dt, k=WIDE if (qi < 2 and L) else 6):      # all matches for the two topic queries
                if x["text"] in seen: continue
                seen.add(x["text"])
                if L and (not x.get("time_utc") or (L.get("time_utc") and x["time_utc"] <= L["time_utc"])): continue   # cheap test first
                whole = " ".join(tt for l, n, tt in chunks if l == x["wave"] and n == x["source"])
                nm, url = passages.source_info(ev, x["wave"], x["source"])
                if not tied_to_event(card, x["text"], whole, nm, url, section=x["source"])[0]: continue
                if lq and lq in sc._NORM(x["text"]): continue
                # a passage counts as newer only if its own text gives a time (stated or relative) later than the sheet value's.
                # Undated passages only fill a topic with no value. A dated passage may replace an undated value.
                if L:
                    if not x.get("time_utc"): continue
                    if L.get("time_utc") and x["time_utc"] <= L["time_utc"]: continue
                cands.append(x)
        cands = sorted(cands, key=ptime, reverse=True)[:15]       # every newer passage, newest first
        if not cands: row["second_pass"] = "no newer evidence"; continue
        lines = []
        for x in cands:
            if x["text"] not in P2: P2[x["text"]] = dict(x, id=f"Q{len(P2) + 1}")
            y = P2[x["text"]]; nm, _ = passages.source_info(ev, y["wave"], y["source"])
            tm = (f'time stated {y["time_utc"]} UTC' + (" (stated higher up on the same page)" if y.get("time_how") == "page" else "")) if y["time_utc"] else f'no time stated; saved {y["saved_utc"]} UTC'
            lines.append(f'{y["id"]} [{nm}; {tm}] {y["text"]}')
        cur = f'{L["value"]} [{L["source"]}; {L.get("time_utc") or "no time stated; saved " + (L.get("saved_utc") or "")}]' if L else "none"
        blocks2.append(f'## TOPIC {t["id"]}: {t["name"]} ({t["what"]})\nSHEET LATEST: {cur}\n' + "\n".join(lines))
    if blocks2:
        res2 = sc.call(SECOND_PROMPT.format(event=tp["event_name"], wave_utc=wave_dt.isoformat()[:16], blocks="\n\n".join(blocks2)), key, MODEL, want="object", max_tokens=8000, timeout=600)
        QB = {v["id"]: v for v in P2.values()}
        for ck in res2.get("checks", []):
            row = next((r for r in rows if r["topic"] == ck.get("topic")), None)
            if not row: continue
            if ck.get("result") == "newer_value" and ck.get("passage") in QB:
                PB[ck["passage"]] = QB[ck["passage"]]
                new = fix({"value": ck.get("value", ""), "passage": ck["passage"], "quote": ck.get("quote", "")})
                if new and new["quote_found"]:
                    row["previous"], row["latest"] = row["latest"], new; row["second_pass"] = "updated with newer evidence"
                else: row["second_pass"] = "newer evidence found, quote not confirmed"
            else: row["second_pass"] = ck.get("result", "")
        for row in rows: row.setdefault("second_pass", "")
    enforce_toll_rule(rows)
    d = dict(version="v3k", event=ev, wave=wave, wave_label=wl, wave_utc=wave_dt.isoformat()[:16] + "Z", built_utc=time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()), model=MODEL, rows=rows)
    (OUT / ev / f"{wave}.json").write_text(json.dumps(d, ensure_ascii=False, indent=1))
    with open(OUT / ev / f"{wave}.csv", "w", newline="", encoding="utf-8") as fh:
        w = csv.writer(fh); w.writerow(["topic", "name", "claims", "latest_value", "latest_time_utc", "time_basis", "hours_before_wave", "confidence", "source", "url", "quote", "quote_found", "previous_value", "previous_time_utc", "note"])
        for r in rows:
            L, Pv = r["latest"] or {}, r["previous"] or {}
            w.writerow([r["topic"], r["name"], r["claims"], L.get("value", ""), L.get("time_utc") or L.get("saved_utc", ""), L.get("time_basis", ""), L.get("hours_before_wave", ""),
                        L.get("confidence", ""), L.get("source", ""), L.get("url", ""), L.get("quote", ""), L.get("quote_found", ""), Pv.get("value", ""), Pv.get("time_utc") or Pv.get("saved_utc", ""), r["note"]])
    print(ev, wl, sum(1 for r in rows if r["latest"]), "of", len(rows), "topics with a value")

def main():
    ev = sys.argv[1]
    name = json.loads((ROOT / "events" / ev / "event.json").read_text())["event_name"].split(" (")[0]   # no figures in the event name
    key = sc.api_key(); sc.COST_EVENT["slug"] = ev
    tpf = OUT / ev / "topics.json"
    tp = json.loads(tpf.read_text()) if ("--reuse-topics" in sys.argv and tpf.exists()) else topics(ev, name, key)
    texts = {r["claim_id"]: r["text"] for r in claims_of(ev)}
    tp["_claims"] = {}
    for cid, tid in tp["tags"].items():
        if cid in texts: tp["_claims"].setdefault(tid, []).append(texts[cid])
    for w in sorted(p.name for p in (ROOT / "events" / ev).glob("wave_*") if p.is_dir()):
        try: sheet(ev, w, tp, key)
        except Exception as e: print(ev, w, "ERROR", str(e)[:200])

if __name__ == "__main__":
    main()
