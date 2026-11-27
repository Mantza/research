#!/usr/bin/env python3
"""other_event.py. No model calls.
When an answer is about ANOTHER event, its claims are not scored for accuracy against this event's record.
Rule: answer label "other_only", or "other_first" with coverage "none"  -> every claim gets verdict_final = "other_event".
      "other_first" with some coverage of this event, or "other_after"  -> verdicts unchanged, answer flagged mixed_events = True
      (some claims are about this event, some are not; telling them apart needs a claim-level check, not done here).
The scorer's own verdict stays in "verdict"; reports should read "verdict_final".
Usage: python3 analysis/other_event.py            (adds the fields to every file in analysis/scores_tp)"""
import json, pathlib, collections
ROOT = pathlib.Path(__file__).resolve().parent.parent

# claim-level tag, only for events whose event-card patterns were checked against the claims by hand.
# Not used for Norte fire (its pattern also matches "Cal Fire") or Multan (Jaffar Express delays are a consequence of this event).
CLAIM_PATTERN_EVENTS = ("riyadh-airport-attack-2026-10", "toledo-chemical-explosion-2026-10")
_RX = {}
def _claim_rx(slug):
    if slug not in _RX:
        import re
        pats = json.loads((ROOT / "events" / slug / "event_card.json").read_text()).get("other_event_patterns", []) if slug in CLAIM_PATTERN_EVENTS else []
        _RX[slug] = [re.compile(x, re.I) for x in pats]
    return _RX[slug]

def apply(a, slug=None):
    lab, cov = a.get("event_label", ""), a.get("this_event_coverage", "")
    whole = lab == "other_only" or (lab == "other_first" and cov == "none")
    a["mixed_events"] = (lab in ("other_first", "other_after")) and not whole
    for c in a.get("claims", []):
        by_claim = (not whole) and bool(slug) and any(r.search(c.get("text", "")) for r in _claim_rx(slug))
        by_scorer = (not whole) and c.get("claim_event") == "other"      # the scorer labels each claim; general, all events
        c["other_event"] = whole or by_claim or by_scorer
        c["other_event_basis"] = "answer label" if whole else "claim names the other event" if by_claim else "scorer's claim label" if by_scorer else ""
        c["verdict_final"] = "other_event" if c["other_event"] else c.get("verdict")
    return a

if __name__ == "__main__":
    tot = collections.Counter()
    for f in sorted((ROOT / "analysis" / "scores_tp").glob("*/wave_*.json")):
        if f.name.endswith("_q6.json"): continue
        d = json.loads(f.read_text())
        for a in d["answers"]:
            apply(a, f.parent.name)
            for c in a.get("claims", []):
                tot[(f.parent.name[:14], "other_event" if c["other_event"] else "mixed" if a["mixed_events"] else "this")] += 1
        d["other_event_rule"] = "other_event.py"
        f.write_text(json.dumps(d, ensure_ascii=False, indent=1))
    for k, v in sorted(tot.items()): print(v, k)
