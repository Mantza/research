#!/bin/bash
# detect_cycle.sh -- one detection cycle: news detector (top stories + keyword feeds) + GDACS trigger feed, duplicate drop,
# automated review of candidates older than 90 minutes, then notify if a candidate appeared.
# Run by launchd every hour (install_detector.sh) or by hand:  ./detect_cycle.sh
# Log: detector_cycle.log next to this script. Notification: macOS banner, plus a push to your phone
# if NTFY_TOPIC=<topic> is set in .env (install the free ntfy app and subscribe to the same topic).
DIR="$(cd "$(dirname "$0")" && pwd)"
cd "$DIR" || exit 1
LOG="$DIR/detector_cycle.log"
echo "[$(date -u +%FT%TZ)] cycle start" >> "$LOG"

/usr/bin/env python3 "$DIR/detect_event.py" >> "$LOG" 2>&1; rc1=$?
/usr/bin/env python3 "$DIR/poll_triggers.py" >> "$LOG" 2>&1; rc2=$?

# Drop a new candidate that repeats a story already confirmed or already waiting (same event phrase or headline).
# duplicate check DISABLED -- it was dropping real candidates (France storm matched the Aug pilot).
# The block below is kept but not run (': <<' feeds it to a no-op). To re-enable, restore the python3 line from _to_delete/detect_cycle_pre_nodedup.sh.
echo "duplicate check disabled " >> "$LOG"
: <<'PY'
import json, glob, pathlib, os, re
pend = pathlib.Path("pending"); dup = pend / "duplicates"; dup.mkdir(exist_ok=True)
HAZARD = {"hurricane","cyclone","typhoon","storm","flood","floods","earthquake","wildfire","fire","tropical","alluvione","terremoto","uragano","incendio"}
def key(d):
    gd = d.get("gdacs") or {}
    name = (gd.get("eventname") or "").split("-")[0].strip().lower()   # GDACS "POLO-26" -> "polo"
    GENERIC = {"building","apartment","house","fire","storm","flood","earthquake","cyclone","hurricane","wildfire","crash","blast","explosion","attack","shooting","2024","2025","2026"}
    toks = {w for w in re.split(r"[-_ ]+", (d.get("slug") or "").lower()) if len(w) >= 4 and w.isalpha() and w not in GENERIC and w not in HAZARD}
    return ((d.get("x_string") or d.get("headline") or "").strip().lower(), (d.get("headline") or "").strip().lower(), name, toks,
            (d.get("parent_story") or "").strip().lower())
def names(k):
    return {w for w in (k[0] + " " + k[1]).replace("-"," ").split() if len(w) >= 4 and w.isalpha() and w not in HAZARD} | ({k[2]} if k[2] else set())
known = []
# events confirmed in the last 72 hours: their event phrase counts as a known story too
import time
for ej in glob.glob("events/*/event.json"):
    try:
        e = json.load(open(ej))
        if time.time() - os.path.getmtime(ej) < 72 * 3600 and e.get("event_phrase_en"):
            known.append((e["event_phrase_en"].strip().lower(), "", "", set(w for w in e["event_phrase_en"].lower().split() if len(w) >= 4 and w not in HAZARD), e["event_phrase_en"].strip().lower()))
    except Exception: pass
def matches(k, j):
    # same parent hazard (a storm's remnant floods can come in under many place names)
    pk, pj = (k[4] if len(k) > 4 else ""), (j[4] if len(j) > 4 else "")
    if pk and (pk == pj or pk == j[0]):
        return True
    if (k[0] and k[0] == j[0]) or (k[1] and k[1] == j[1]) or (j[0] and (j[0] in k[0] or j[0] in k[1])):
        return True
    # a named storm proposed again under another wording (GDACS "POLO-26" after news "hurricane polo")
    if bool(k[2] and k[2] in names(j)) or bool(j[2] and j[2] in names(k)):
        return True
    # same place in the slug within 72 h (lucca-fire vs lucca-apartment-fire)
    return bool(len(k) > 3 and len(j) > 3 and (k[3] & j[3]))
# stories already reviewed (skipped, rejected) in the last 72 hours are known too
for f in glob.glob("pending/skipped/*.json") + glob.glob("pending/rejected/*.json"):   # not duplicates/: a repeat must never make its original look like a duplicate
    try:
        if time.time() - os.path.getmtime(f) < 72 * 3600:
            known.append(key(json.load(open(f))))
    except Exception: pass
for f in sorted(glob.glob("pending/confirmed_*.json")) + sorted(glob.glob("pending/candidate_*.json")):
    try: d = json.load(open(f))
    except Exception: continue
    k = key(d)
    if any(matches(k, j) for j in known) and f.startswith("pending/candidate_"):
        os.replace(f, dup / pathlib.Path(f).name); print(f"duplicate of a known story, moved to pending/duplicates: {f}")
    else:
        known.append(k)
PY
# Design doc 1.3 (armed by armed_until.txt; without it the review is a dry run): a candidate nobody has reviewed after 90 minutes is re-verified and, if it still qualifies,
# confirmed and started by automated_review.py (guards: no other event running, at most one a day).
/usr/bin/env python3 "$DIR/automated_review.py" >> "$LOG" 2>&1   # live only while armed_until.txt holds a future time

N_NEW=$(ls "$DIR/pending"/candidate_*.json 2>/dev/null | wc -l | tr -d ' ')
if { [ "$rc1" -eq 10 ] || [ "$rc2" -eq 10 ]; } && [ "$N_NEW" -gt 0 ]; then
  N=$(ls "$DIR/pending"/candidate_*.json 2>/dev/null | wc -l | tr -d ' ')
  MSG="Disaster News Auditor: $N candidate(s) waiting in pending/. Review and confirm."
  echo "[$(date -u +%FT%TZ)] $MSG" >> "$LOG"
  # the determining-event card (source, event, time, link) of every waiting candidate goes into the log
  /usr/bin/env python3 -c "import sys,glob; sys.path.insert(0,'$DIR'); import json,source_card as sc; [print('  '+f.split('/')[-1]+'\n'+'\n'.join('    '+l for l in sc.card_text(json.load(open(f))).splitlines())) for f in sorted(glob.glob('$DIR/pending/candidate_*.json'))]" >> "$LOG" 2>&1
  /usr/bin/osascript -e "display notification \"$MSG\" with title \"Disaster News Auditor\"" 2>/dev/null
  TOPIC=$(grep '^NTFY_TOPIC=' "$DIR/.env" 2>/dev/null | cut -d= -f2- | tr -d '"'"'")
  if [ -n "$TOPIC" ]; then
    # one block per waiting candidate: headline, harm figure, and a link to read the story
    BODY=$(/usr/bin/env python3 - "$DIR" <<'PYN'
import json, glob, sys, os
d = sys.argv[1]; out = []
for f in sorted(glob.glob(os.path.join(d, "pending", "candidate_*.json"))):
    try: c = json.load(open(f, encoding="utf-8"))
    except Exception: continue
    sys.path.insert(0, d); import source_card as sc
    out.append(sc.card_text(c))
print("\n".join(out)[:3500])
PYN
)
    curl -s -m 15 -H "Title: Disaster News Auditor: $N candidate(s)" -H "Priority: high" -d "$BODY" "https://ntfy.sh/$TOPIC" >/dev/null 2>&1
  fi
fi
echo "[$(date -u +%FT%TZ)] cycle end (news rc=$rc1, gdacs rc=$rc2)" >> "$LOG"
