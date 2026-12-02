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

# Repeats of a story already proposed are dropped inside detect_event.py (story_age.py, the 72-hour rule).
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
