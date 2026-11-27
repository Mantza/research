#!/usr/bin/env python3
"""sheet_health.py. Checks in code that a topic fact sheet must pass before review or scoring.
Per row (topic) of each wave sheet:
  event      - the passage behind the value names the event (an alias from events/<ev>/event_card.json) or comes
               from a source specific to the event (its live blog, an ex post page about it, an X post or page that names it)
  time       - the value has a stated or relative time (not only 'published before it was saved')
  future     - its time is not after the wave
  quote      - its quote is found word for word in the passage
  link       - it has a link
  order      - the previous value is not newer than the latest one
  conf       - 'high' confidence only with a stated time
  dup        - the same quote is not the latest value of two topics
Writes analysis/topic_sheets/<event>/health.json and prints a summary. Usage: python3 analysis/sheet_health.py <event> [...]"""
import json, pathlib, re, sys, datetime as dt
ROOT = pathlib.Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT)); sys.path.insert(0, str(ROOT / "analysis"))
import model_calls as sc, passages
OUT = ROOT / "analysis" / "topic_sheets"
CHECKS = ["event", "time", "future", "quote", "link", "order", "conf", "dup", "newer", "updated"]

def passage_of(ev, wave, quote):
    """(wave label, section name, passage text, whole section text) for the passage holding the quote."""
    chunks, _, _ = passages.corpus(ev, wave)
    q = sc._NORM(quote)
    for lab, name, text in chunks:
        if q and q in sc._NORM(text):
            whole = " ".join(t for l, n, t in chunks if l == lab and n == name)
            return lab, name, text, whole
    return None, None, "", ""

PLACED = ("expost_", "press_", "tracker_", "lb_")   # sources placed by hand for this event

def tied_to_event(card, text, whole, source, url, section=""):
    """rule: the passage names the event, or its whole source names the event and no other event.
    Change 67 a passage from a source we placed for this event (section expost_/press_/tracker_/lb_) is tied unless
    the passage itself matches an other-event pattern (e.g. Pensacola Police "The 3 Mile Bridge is now closed" names no event)."""
    terms = [t.lower() for t in card.get("match_terms") or card.get("aliases", [])]
    other = [re.compile(p) for p in card.get("other_event_patterns", [])]
    low = (text + " " + source + " " + url).lower()
    if any(t in low for t in terms): return True, "names the event"
    if section.startswith(PLACED) and not any(o.search(text) for o in other): return True, "source placed for this event"
    if any(t in whole.lower() for t in terms) and not any(o.search(whole) for o in other): return True, "source is about this event only"
    return False, "neither the passage nor its source is tied to this event"

def run(ev):
    card = json.loads((ROOT / "events" / ev / "event_card.json").read_text())
    aliases = [a.lower() for a in card.get("aliases", [])]
    rep = {"event": ev, "waves": []}
    for wf in sorted((OUT / ev).glob("wave_*.json")):
        d = json.loads(wf.read_text()); wave = d["wave"]; wdt = dt.datetime.fromisoformat(d["wave_utc"].replace("Z", "+00:00"))
        rows, seenq = [], {}
        for r in d["rows"]:
            L, P = r.get("latest"), r.get("previous")
            if not L:
                rows.append(dict(topic=r["topic"], value=None, fails=["no_value"])); continue
            lab, name, text, whole = passage_of(ev, wave, L.get("quote", ""))
            fails = []
            ok_ev, why = tied_to_event(card, text, whole, L.get("source") or "", L.get("url") or "", section=name or "")
            if not ok_ev: fails.append("event")
            if L.get("time_basis") == "saved_before": fails.append("time")
            t = L.get("time_utc")
            if t and dt.datetime.fromisoformat(t.replace("Z", "+00:00")) > wdt + dt.timedelta(minutes=10): fails.append("future")
            if not L.get("quote_found"): fails.append("quote")
            if not L.get("url"): fails.append("link")
            if P and P.get("time_utc") and t and P["time_utc"] > t: fails.append("order")
            if L.get("confidence") == "high" and L.get("time_basis") != "stated": fails.append("conf")
            sp = r.get("second_pass", "")
            if sp.startswith("newer evidence found"): fails.append("newer")      # a newer value exists that the sheet could not confirm
            if sp.startswith("updated"): fails.append("updated")                 # informational: the second pass replaced the value
            q = sc._NORM(L.get("quote", ""))
            if q in seenq: fails.append("dup")
            seenq[q] = r["topic"]
            rows.append(dict(topic=r["topic"], value=L.get("value"), source=L.get("source"), event_check=why, fails=fails))
        n = len(rows); ok = sum(1 for x in rows if not [f for f in x["fails"] if f != "updated"])
        cnt = {c: sum(c in x["fails"] for x in rows) for c in CHECKS + ["no_value"]}
        rep["waves"].append(dict(wave=d["wave_label"], rows=n, passed=ok, counts=cnt, detail=rows))
        print(f'{ev[:12]} {d["wave_label"]:>3}: {ok}/{n} rows pass · ' + " ".join(f"{k}={v}" for k, v in cnt.items() if v))
    (OUT / ev / "health.json").write_text(json.dumps(rep, ensure_ascii=False, indent=1))
    return rep

if __name__ == "__main__":
    for ev in sys.argv[1:]: run(ev)
