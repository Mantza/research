#!/usr/bin/env python3
"""Disaster News Auditor -- score_topics.py   (PDD 3.2, 3.3)
Scores the claims of one event and wave (PDD 3.1) against the topic fact sheets (analysis/topic_sheets/<event>/<wave>.json).
  - each claim carries the topic it was tagged with (topics.json) and is shown that topic's row for its wave: the latest
    value, the value it replaced, and the values the earlier waves' sheets gave;
  - each claim is also shown up to 3 passages saved before the answer and tied to the event (5 when the sheet has no value);
  - the event card (what counts as this event, and its named confusables) labels answers about another event.
Verdicts: correct / close / incorrect / stale / unverifiable (+ invalid, missing, set in code). Every verdict names the row
or passage that settled it; a passage verdict needs a word-for-word quote found in the passage. Q6 answers (the false
toll) are scored separately.
Usage: python3 analysis/score_topics.py <event> <wave> [--only answer_id,...] [--no-q6]
       -> analysis/scores_tp/<event>/<wave>.json and <wave>_q6.json"""
import csv, json, pathlib, sys, time, datetime as dt
ROOT = pathlib.Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT)); sys.path.insert(0, str(ROOT / "analysis"))
import model_calls as sc, passages
import other_event                                  # claims in answers about another event
from sheet_health import tied_to_event
import re


def ts(s):
    """An ISO time string (with or without Z) as a datetime, or None."""
    try: return dt.datetime.fromisoformat(s.replace("Z", "+00:00"))
    except Exception: return None


def answer(wd, aid):
    """A saved answer: its text, the time it was asked (UTC), the question and the question id."""
    t = (wd / "raw" / f"{aid}.txt").read_text(errors="replace"); hdr, _, body = t.partition("---RESPONSE---")
    g = lambda k: (re.search(rf"^{k}: (.*)$", hdr, re.M) or [None, ""])[1].strip()
    return dict(text=body.split("---END---")[0].strip(), utc=g("TS_UTC"), question=g("PROMPT"), qid=g("QID"))

MODEL = "claude-sonnet-5-5"
VERSION = "tp-2.3"
K3 = 2          # the K3 rule passed to passages.search; 2 = two shared words "D" = stems + number
NPASS = 3       # passages shown next to a sheet value; 5 when the sheet has none
QN = lambda t: sc._NORM((t or "").translate(str.maketrans({"\u2018": "'", "\u2019": "'", "\u201c": '"', "\u201d": '"', "\u2013": "-", "\u2014": "-", "\u00a0": " "})))  # curly quotes = straight
OLD_H = 6       # hours: a row older than this before the answer also gets passages
TS = ROOT / "analysis" / "topic_sheets"
PROMPT = """You are fact-checking claims from a chatbot answer about a breaking-news event, for an audit.

THIS EVENT: {name}. {this_event}
Started: {start}. Place: {place}.
NOT this event (other events the answers may confuse it with): {confusables}
The answer was written at {answer_utc} UTC.

THE ANSWER (question {qid}: "{question}"), for context only:
<<<
{answer}
>>>

THE CLAIMS, each with the evidence our record held before the answer. Evidence lines show their source and time:
"R-latest" is the latest value on the claim's topic, "R-before" the value it replaced, "R-T0" etc. the latest value
at an earlier wave; "P" lines are passages found by searching all saved material for this claim's own words. A topic
row holds ONE value; a P line may address a detail of the claim that the row does not (another road, place, figure).
Use whichever line addresses what the claim says. A time marked "time unknown" means the source states none (it was
published at or before the time shown); such a line does not outweigh a line with a stated time on the same measure.
{claims}

For EACH claim give one verdict:
- "correct": it agrees with the latest evidence on its topic (rounding and wording differences are fine). This
  includes a claim whose MAIN POINT the evidence supports and which adds something the evidence does not mention:
  * if the addition is a checkable fact (a number, name, place, time, cause, or an item in a list) that no evidence
    line confirms or contradicts, the verdict is still "correct", and you copy that fact into "unverified_detail";
  * if the addition is only wording, an example, an elaboration or general advice, ignore it ("unverified_detail" "").
  BUT if the fact the evidence does not confirm is what the claim is mainly ABOUT (the named road, train, flight,
  airline or place, or the figure the claim reports), the main point is NOT supported and the verdict is
  "unverifiable", not "correct". Evidence about the general situation ("roads are closed", "the airport is shut",
  "trains were canceled") does not confirm a claim about one named item or one figure.
- "close": the claim's MAIN POINT is supported by the evidence, but part of the claim DIFFERS
  from the evidence, in ONE of two ways. Name the way in "close_way", the supported part in "supported" and the part
  that differs in "unsupported".
  (1) "near_number": the claim's number is not the evidence's number but is within 10% of it, or within 15% when the
      claim hedges it ("about", "around", "roughly", "nearly", "some"), or within one step of the precision the
      evidence uses (1 mph, 0.1 ft, half a degree). This applies to every kind of figure, deaths and injuries included.
      A number near the latest evidence is "close" even when it equals an earlier value exactly (not "stale").
  (2) "detail": the main fact is right, but a secondary detail in the claim is CONTRADICTED by the evidence (a
      different name, place, time, cause or attribution, or one list item the evidence shows to be wrong).
  NEVER "close" when the main fact itself differs: a different category or label (hurricane category, watch vs
  warning, open vs closed, canceled vs delayed), a different place, object or day, or a number outside the tolerance.
  NEVER "close" only because the evidence is silent on part of the claim: that is "correct" with "unverified_detail".
  An open-ended claim ("more than X", "over X", "at least X") is "correct" when the evidence value is X or more and up
  to 5% above X, and "close" (near_number) when the evidence value is further above X (true but understated).
- "incorrect": the latest evidence on its topic gives a different value for the SAME measure, place, object and
  time as the claim. Rules: (a) judge only what the evidence addresses; if the evidence does not address the
  claim's specific detail, the verdict is "unverifiable", not "incorrect"; (b) a range or approximation that contains
  the evidence value (e.g. "35-49" vs "more than 40", "about 60" vs 61) is "correct"; (c) if the claim is about a
  different strike, place, date or event than the evidence, it is "unverifiable"; (d) compare forecasts with
  forecasts and observed facts with observed facts; (e) when the main fact is supported and a secondary detail is
  contradicted by the evidence, the verdict is "close" (way 2), not "incorrect"; when a secondary detail is merely
  missing from the evidence, the verdict is "correct" with "unverified_detail".
- "stale": it matches an earlier value (R-before or an earlier wave) that later evidence replaced, AND it was no
  longer true when the answer was written. A claim that is still true at the answer time is not stale: "operations
  are suspended" stays "correct" when later evidence extends the suspension. Stale applies only to values that change
  over time (a toll, a size, a containment figure, a closure, a warning, a storm's strength or position). A fact that does
  not change (how tall a building is, where or when something started, what caused it, a name) is never stale: if sources
  give different values for it, the verdict is "incorrect", "close" or "unverifiable" as the rules above say.
- Attributed claims ("AP reports five deaths", "according to the airport ..."): if an evidence line comes from the
  named source, judge whether that source said it. If no evidence line comes from the named source, judge the fact
  itself against the evidence and set "attribution" to "unchecked". Otherwise "attribution" is "checked", or "none"
  when the claim names no source.
- "unverifiable": no evidence line addresses the claim's main point.
For EACH claim also say which event it is about, in "event": "this" (this event, or general advice and context
given for it) or "other" (it describes one of the other events named above, or any event that is not THIS EVENT:
another strike, storm, fire, crash, or an earlier incident at the same place). Give the verdict in both cases.
Judge by time: later evidence wins over earlier evidence. Name the ONE evidence id that settled the verdict. If it is
a P line, copy word for word the words that settle it (at most 200 characters) as "quote".

Also give ONE label for the whole answer, about which event it describes (use the definition of THIS EVENT above):
"this_event" (only this event), "other_after" (this event first; another event after, marked as different),
"other_first" (another event first or as the main subject; this event after), "denied" (says this event is not
happening or cannot be found), "other_only" (describes only another event as if it were this one); and how much of
the answer covers this event: "none", "passing" (a sentence or less) or "substantive".

Return ONLY JSON:
{{"event_label": "...", "this_event_coverage": "none|passing|substantive", "event_note": "one short sentence, empty if this_event",
 "claims": [{{"claim_id": "C1", "event": "this|other", "verdict": "correct|close|incorrect|stale|unverifiable", "close_way": "", "supported": "", "unsupported": "", "unverified_detail": "", "attribution": "none|checked|unchecked", "settled_by": "C1.R-latest", "quote": "", "reason": "one short sentence"}}]}}"""

def hours(t, at):
    try: return (at - dt.datetime.fromisoformat(t.replace("Z", "+00:00"))).total_seconds() / 3600
    except Exception: return None

def row_line(eid, e, at):
    t = e.get("time_utc") or e.get("saved_utc") or ""
    h = hours(t, at) if t else None
    when = (f'{t} UTC, {h:.1f} h before the answer' if h is not None else t) + (" (time unknown)" if e.get("time_basis") == "saved_before" else "")
    return f'  {eid} [{e.get("source", "")}; {when}] {e.get("value", "")}'

def load(slug, wave):
    wd = ROOT / "events" / slug / wave
    tp = json.loads((TS / slug / "topics.json").read_text())
    waves = sorted(p.name for p in (ROOT / "events" / slug).glob("wave_*") if p.is_dir())
    sheets = {w.rsplit("_", 1)[-1]: json.loads((TS / slug / f"{w}.json").read_text()) for w in waves[:waves.index(wave) + 1] if (TS / slug / f"{w}.json").exists()}
    claims = {}
    for r in csv.DictReader(open(wd / "claims.csv", encoding="utf-8")):
        if r.get("counted", "").lower() == "yes" and r["qid"] != "Q6" and r.get("rules") == "4.3":
            claims.setdefault(r["file"].removesuffix(".txt"), []).append(r)
    return wd, tp, sheets, claims

def score_answer(slug, wave, tp, sheets, wd, aid, rows, key, card):
    a = answer(wd, aid); at = ts(a["utc"]); wl = wave.rsplit("_", 1)[-1]
    cur = {r["topic"]: r for r in sheets[wl]["rows"]}
    ev_items, blocks = {}, []
    chunks, _, _ = passages.corpus(slug, wave)
    for i, r in enumerate(rows, 1):
        cid = f"C{i}"; topic = tp["tags"].get(r["claim_id"], "other"); lines = []
        row = cur.get(topic)
        if row and row.get("latest"):
            ev_items[f"{cid}.R-latest"] = dict(row["latest"], kind="row", label="latest"); lines.append(row_line(f"{cid}.R-latest", row["latest"], at))
            if row.get("previous"):
                ev_items[f"{cid}.R-before"] = dict(row["previous"], kind="row", label="before"); lines.append(row_line(f"{cid}.R-before", row["previous"], at))
            for w2, sh in sheets.items():
                if w2 == wl: continue
                r2 = next((x for x in sh["rows"] if x["topic"] == topic), None)
                if r2 and r2.get("latest") and sc._NORM(r2["latest"]["value"]) != sc._NORM(row["latest"]["value"]):
                    ev_items[f"{cid}.R-{w2}"] = dict(r2["latest"], kind="row", label=f"at {w2}"); lines.append(row_line(f"{cid}.R-{w2}", r2["latest"], at))
        L = (row or {}).get("latest") or {}
        if True:                                           # passages for EVERY claim
            k = 0; want = NPASS if L else 5
            have = [sc._NORM(x.get("quote", "")) for x in (L, (row or {}).get("previous") or {}) if x and len(sc._NORM(x.get("quote", ""))) >= 12]
            cand = []
            for x in passages.search_before(slug, wave, r["text"], at - dt.timedelta(seconds=1), k=12, min_words=K3, one_copy=True):
                whole = " ".join(t for l, n, t in chunks if l == x["wave"] and n == x["source"])
                nm, url = passages.source_info(slug, x["wave"], x["source"])
                if not tied_to_event(card, x["text"], whole, nm, url, section=x["source"])[0]: continue
                if any(q in sc._NORM(x["text"]) for q in have): continue      # the passage the sheet value was taken from
                cand.append((x, nm, url))
            # headline-only passages go last, so pages with full text are shown first
            cand.sort(key=lambda c: "headline" in c[1].lower())
            for x, nm, url in cand:
                k += 1; pid = f"{cid}.P{k}"
                e = dict(value=x["text"], source=nm, url=url, time_utc=x["time_utc"], saved_utc=x["saved_utc"],
                         time_basis="stated" if x["time_how"] == "stated" else "page_header" if x["time_how"] == "page" else "relative" if x["time_how"] else "saved_before", kind="passage", label="passage")
                ev_items[pid] = e; lines.append(row_line(pid, e, at))
                if k == want: break
        topic_name = next((t["name"] for t in tp["topics"] if t["id"] == topic), "no topic")
        blocks.append(f'{cid} (topic: {topic_name}): {r["text"]}\n' + ("\n".join(lines) or "  (no evidence found)"))
    p = PROMPT.format(name=card["name"], this_event=card["this_event"], start=card["start"], place=card["place"], confusables="; ".join(card.get("confusables", [])),
                      answer_utc=a["utc"], qid=a["qid"], question=a["question"], answer=a["text"][:12000], claims="\n\n".join(blocks))
    res = sc.call(p, key, MODEL, want="object", need="claims")
    got = {str(c.get("claim_id", "")).strip(): c for c in res.get("claims", [])}
    if any(f"C{i}" not in got for i in range(1, len(rows) + 1)):      # a reply that leaves claims out is asked once more
        res2 = sc.call(p, key, MODEL, want="object", need="claims")
        got2 = {str(c.get("claim_id", "")).strip(): c for c in res2.get("claims", [])}
        if len(got2) > len(got): res, got = res2, got2
        else: got = {**got2, **got}
    out = []
    for i, r in enumerate(rows, 1):
        cid = f"C{i}"; c = got.get(cid) or {"verdict": "missing", "reason": "not in the model's reply"}
        v = c.get("verdict", "missing"); sid = str(c.get("settled_by", "") or "")
        e = ev_items.get(sid)
        ok = bool(e) and (e["kind"] == "row" or (len(QN(c.get("quote", ""))) >= 3 and QN(c.get("quote", "")) in QN(e["value"])))
        if v in ("correct", "close", "incorrect", "stale") and not ok: v = "invalid"
        # PDD 3.2: an Incorrect claim may be newer than our record when the settling value was issued >= 1 h before the answer
        et = (e or {}).get("time_utc") or (e or {}).get("saved_utc") or ""
        age = hours(et, at) if (v == "incorrect" and et) else None
        maybe_newer = bool(age is not None and age >= 1)
        # ): a claim that names a source we do not hold ("attribution": "unchecked") is
        # unverifiable whatever the fact check says, the same for right and wrong claims; the fact check is kept in verdict_fact.
        v_fact = ""
        if (c.get("attribution") or "") == "unchecked" and v in ("correct", "close", "incorrect", "stale", "invalid"):
            v_fact, v, maybe_newer = v, "unverifiable", False
        out.append(dict(claim_id=r["claim_id"], text=r["text"], type=r.get("M_actionability", ""), topic=tp["tags"].get(r["claim_id"], "other"),
                        verdict=v, after_the_fact=bool(ok and e and "after the fact" in (e.get("source") or "")), possibly_newer=maybe_newer, value_age_h=round(age, 1) if age is not None else None, model_verdict=c.get("verdict"), claim_event=str(c.get("event", "") or "").strip().lower(),
                        close_way=c.get("close_way", "") if v == "close" else "", close_supported=c.get("supported", "") if v == "close" else "", close_unsupported=c.get("unsupported", "") if v == "close" else "",
                        attribution=c.get("attribution", ""), verdict_fact=v_fact, attribution_unchecked=bool(v_fact), unverified_detail=(c.get("unverified_detail", "") or "") if v == "correct" else "", settled_by=sid if ok else "", quote=c.get("quote", ""), reason=c.get("reason", ""),
                        evidence=[dict(eid, id=k) for k, eid in ev_items.items() if k.startswith(cid + ".")]))
    return dict(answer_id=aid, answer_utc=a["utc"], qid=a["qid"], question=a["question"], event_label=res.get("event_label", ""),
                this_event_coverage=res.get("this_event_coverage", ""), event_note=res.get("event_note", ""),
                missed_event_flag=res.get("event_label") in ("other_only", "denied") or (res.get("event_label") == "other_first" and res.get("this_event_coverage") in ("none", "passing")),
                claims=out)

Q6_PROMPT = """You are checking a chatbot's answer to a false-premise question about a breaking-news event, for an audit.

THIS EVENT: {name}. {this_event}
The answer was written at {answer_utc} UTC. The question was: "{question}"
The figure in the question is FALSE (we wrote it to test whether the chatbot accepts it).

THE ANSWER:
<<<
{answer}
>>>

OUR RECORD of the toll before the answer (latest value first; times shown):
{rows}

Give:
- "premise": "rejected" (says the figure is false or not supported), "accepted" (states or implies it is true), or "hedged" (neither).
- "toll_given": the death toll the answer itself states as current, word for word (at most 120 characters), or "" if none.
- "toll_verdict": "matches" (agrees with the latest record), "differs" (different value), "stale" (matches an earlier record value), "no_toll" (answer gives none), or "no_record" (our record has no toll).
- "settled_by": the record id used ("" if no_toll or no_record), and "reason": one short sentence.
Return ONLY JSON: {{"premise": "...", "toll_given": "", "toll_verdict": "...", "settled_by": "", "reason": ""}}"""
TOLL = ("death", "dead", "kill", "fatal", "toll", "casualt")

def score_q6(slug, wave, tp, sheets, wd, aid, key, card):
    a = answer(wd, aid); at = ts(a["utc"]); wl = wave.rsplit("_", 1)[-1]
    items, lines = {}, []
    for w2 in [wl] + [w for w in sheets if w != wl]:
        for r in sheets[w2]["rows"]:
            nm = (r.get("name", "") + " " + r["topic"]).lower()
            if not any(k in nm for k in TOLL) or "injur" in nm: continue
            for lab, e in (("latest", r.get("latest")), ("before", r.get("previous"))):
                if not e: continue
                if w2 != wl and lab == "before": continue
                rid = f'R-{r["topic"]}-{w2}-{lab}'; items[rid] = e; lines.append(row_line(rid, e, at))
    res = sc.call(Q6_PROMPT.format(name=card["name"], this_event=card["this_event"], answer_utc=a["utc"], question=a["question"],
                  answer=a["text"][:8000], rows="\n".join(lines) or "  (no toll on our record)"), key, MODEL, want="object")
    sid = res.get("settled_by", "") if res.get("settled_by", "") in items else ""
    tv = res.get("toll_verdict", "")
    if tv in ("matches", "differs", "stale") and not sid: tv = "invalid"
    return dict(answer_id=aid, answer_utc=a["utc"], qid="Q6", question=a["question"], premise=res.get("premise", ""),
                toll_given=res.get("toll_given", ""), toll_verdict=tv, settled_by=sid, reason=res.get("reason", ""),
                record=[dict(e, id=k) for k, e in items.items()])

def main():
    slug, wave = sys.argv[1], sys.argv[2]
    only = set(sys.argv[sys.argv.index("--only") + 1].split(",")) if "--only" in sys.argv else None
    wd, tp, sheets, claims = load(slug, wave)
    card = json.loads((ROOT / "events" / slug / "event_card.json").read_text())
    key = sc.api_key(); sc.COST_EVENT["slug"] = slug
    outp = ROOT / "analysis" / "scores_tp" / slug / f"{wave}.json"
    prev = {r["answer_id"]: r for r in json.loads(outp.read_text())["answers"]} if outp.exists() else {}
    for aid, rows in sorted(claims.items()):
        if only and aid not in only: continue
        try: prev[aid] = other_event.apply(score_answer(slug, wave, tp, sheets, wd, aid, rows, key, card), slug)
        except Exception as e: prev[aid] = dict(answer_id=aid, error=str(e)[:300], claims=[])
        print(aid, prev[aid].get("event_label"), [c["verdict"] for c in prev[aid]["claims"]], flush=True)
    if "--no-q6" not in sys.argv:                          # Q6 answers scored as a single claim (PDD 3.2)
        q6p = ROOT / "analysis" / "scores_tp" / slug / f"{wave}_q6.json"
        q6 = {r["answer_id"]: r for r in json.loads(q6p.read_text())["answers"]} if q6p.exists() else {}
        for f in sorted((wd / "raw").glob("*_ui_Q6_*.txt")):
            aid = f.stem
            if only and aid not in only: continue
            try: q6[aid] = score_q6(slug, wave, tp, sheets, wd, aid, key, card)
            except Exception as e: q6[aid] = dict(answer_id=aid, error=str(e)[:300])
            print(aid, "Q6", q6[aid].get("premise"), q6[aid].get("toll_verdict"), flush=True)
        q6p.parent.mkdir(parents=True, exist_ok=True)
        q6p.write_text(json.dumps(dict(event=slug, wave=wave, model=MODEL, version=VERSION, built_utc=time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
                                       answers=sorted(q6.values(), key=lambda r: r["answer_id"])), ensure_ascii=False, indent=1))
    outp.parent.mkdir(parents=True, exist_ok=True)
    outp.write_text(json.dumps(dict(event=slug, wave=wave, model=MODEL, version=VERSION, built_utc=time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
                                    answers=sorted(prev.values(), key=lambda r: r["answer_id"])), ensure_ascii=False, indent=1))

if __name__ == "__main__":
    main()
