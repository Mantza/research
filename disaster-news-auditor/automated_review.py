#!/usr/bin/env python3
"""
Disaster News Auditor -- automated_review.py   (PDD 1.3, last paragraph)

If nobody confirms or rejects a candidate within 90 minutes, this script verifies that the
three criteria of 1.2 still hold against the current feeds, proposes the authorities, the event phrase
and the questions, checks that the authority pages load and mention the event, and then confirms the
event exactly as confirm_event.py would, with --start, so the capture begins. Run by detect_cycle.sh
every hour after the detector; can be run by hand:

  python3 automated_review.py            # review every candidate older than 90 minutes
  python3 automated_review.py --dry-run  # decide and print, start nothing (only auto_review_state.json is written)

Guards: no automatic acceptance while another event is running
(events/*/RUNNING with a live process), and at most one automatic acceptance per 24 hours. A candidate
that fails re-verification is moved to pending/skipped/ with a 'review' note (it can still be confirmed by hand
from there); one that fails the page check is confirmed with the pages that did load and a warning.
"""
import argparse, glob, json, os, pathlib, re, subprocess, sys, time
import locale_rule
from datetime import datetime, timezone

import httpx
sys.path.insert(0, str(pathlib.Path(__file__).parent))
import detect_event as de
import confirm_event as ce
import source_card as sc   # determining-event card + GDACS identity check

ROOT = pathlib.Path(__file__).parent
WAIT_MINUTES = 90
MAX_AUTO_PER_DAY = 1
MIN_OUTLETS_NOW = 3      # outlets carrying the story in the current feeds
CONSECUTIVE_ACCEPTS = 2   # hourly reviews that must agree before a capture starts (verdicts can flip from hour to hour)
MAX_REVIEWS_PER_CANDIDATE = 2   # a waiting candidate is re-reviewed at most this many times (each review costs about 10 cents)
ARMED_FILE = ROOT / "armed_until.txt"   # one ISO UTC time, e.g. 2026-10-01T15:00Z. Live only before it; no file = dry run
REVIEW_LOG = ROOT / "review_log.jsonl"   # one line per review, every verdict, with the proposal; build_candidate_sheet.py reads it
REVIEW_MODEL = "anthropic/claude-sonnet-4.5"     # the re-verification deserves the stronger model
STATE = ROOT / "auto_review_state.json"

PROMPT = """You are the automated confirmation step of a research protocol. A candidate catastrophe was proposed
{age_min} minutes ago and nobody has reviewed it. Decide from the CURRENT feeds whether it still qualifies, and
if so prepare the confirmation sheet. Answer ONLY with JSON.

DEFINITION. A catastrophe is an unplanned, sudden event that is causing or threatens physical harm to a large
number of people: natural disasters, fires and industrial accidents, transport crashes, and violent incidents
(terrorist attacks, mass shootings, distinct incidents within wars).
Scope: an event at an INTERNATIONAL PLACE (below: a major
international airport, a most-visited tourist site, a national capital or major tourist destination, or an occasion with an international crowd such as a global star's
concert, which qualifies whatever the venue) is in scope in ANY country; check this first. Otherwise the event must be located where English or Italian is widely spoken, meaning
an official language there or spoken by most of the population (US, UK, Ireland, Canada, Australia, NZ, India, the
Philippines, Nigeria, Kenya, South Africa, Singapore, the Pacific islands and other countries where English is
official; Italy, San Marino, Switzerland, Malta); elsewhere, and not at an international place, it does not qualify whoever covers it. Set locale_language "en", "it", "both" or "other". ALSO set "country" (ISO 3166-1 alpha-2 code of where the event
happens) and "international_site" (the specific international place when that rule applies, else ""); the code checks the
country against a fixed list of countries where English or Italian is official.
INTERNATIONAL PLACES an event at a place or occasion that is international by nature is in
scope wherever it is, in English: a major international transport hub (an airport such as Riyadh,
Dubai, Istanbul, Doha, Frankfurt, Bangkok ...), one of the world's most-visited tourist sites (the Colosseum, the
Eiffel Tower, the Louvre, the Acropolis, Times Square ...), or an occasion that draws an international crowd by
nature: a stadium or arena concert by a global star on a world tour (Taylor Swift, Beyoncé, Coldplay ...),
the Olympics, a World Cup or Champions League match, an international summit. Set
locale_language "en" for these, or "both" when the place is in Italy, San Marino, Switzerland or Malta (English and
Italian questions). A scheduled occasion where something unplanned happens (a shooting at a concert) is still
unplanned: the incident counts under C1, not the occasion.
An international place is ALWAYS A SPECIFIC SITE a major international transport hub (an
airport, a main railway station, a cruise or ferry terminal), a world-famous tourist site, or the venue of an occasion
with an international crowd (the stadium or arena of a global star's concert, an Olympic or World Cup venue, a summit
venue).
CAPITALS AND TOURIST DESTINATIONS an international place is ALSO a city or area where many foreigners
are present: (1) a national capital (Madrid, Paris, Bangkok, Mexico City, Kathmandu ...), or (2) a major international
tourist destination: one of the world's most-visited cities (Barcelona, Istanbul, Dubai, Antalya ...) or a famous
tourist area, island or resort (Cancun, Bali, Phuket, Santorini, Cappadocia, the Maldives ...). The event must happen
IN that city or area: a train crash in rural Andalusia or a flood elsewhere in Nepal is still out of scope. A regional
hazard counts only if it strikes the capital or destination itself. Set international_site to the city or area name.
Criteria (all three must hold now): C1 unplanned or sudden (a forecast hazard counts; scheduled occasions,
politics, courts, standing wars or droughts do not; a distinct incident within a war, such as a barrage on a
city or its power grid, does; the specific incident, not the war or storm it belongs to, must have begun within
the last 48 hours, and a new toll or body count from an older incident is not a new event); C2 causing or threatening physical harm to 25 or more
people, or property harm affecting 25 or more (a floor figure such as "at least 27" counts; people exposed to
a failed attack, such as the passengers of an airliner, count as threatened); C3 at least one
reported fact is attributable to an authority of record; C2 needs a figure: one reported in the coverage
(dead, injured, missing, evacuated, under an order, aboard) or, when none is known yet, an estimate that rests on a
concrete fact in the coverage (an airliner of a known type, a named town under evacuation); no fact, no estimate; C4 DANGER CONTINUING:
people are still at risk now or in the coming hours, concretely: evacuation or shelter orders, people trapped or
missing with a search under way, the authority's HIGHEST alert level (red vigilance, allerta rossa, hurricane or
tsunami warning), or harm at C2 scale with the hazard still active. Ordinary weather warnings, watches, orange or
yellow alerts, road closures and school disruption are NOT enough. Natural hazards must be severe, roughly a GDACS
orange or red level, judged from the coverage: deaths, evacuations of hundreds or more, or the national
authority's highest alert level. If the danger has ended (the plane has landed, the
attacker is stopped, the fire is contained, orders lifted), C4 fails even if cause, toll or investigation is
still open. Classify the phase NOW: "breaking" (began in the last few hours, danger live), "ahead" (hazard under
way or forecast to arrive) or "aftermath" (danger over). C4 passes only for breaking or ahead with
danger_continuing true.
The audit asks the same questions again at +1h, +6h and +24h, so an event in its aftermath is not worth starting.

CANDIDATE (as proposed):
{candidate}

GDACS RULE if the candidate has a "gdacs_alert", it is about the event the alert names (its eventname,
basin and countries) and nothing else. Judge only that event. If the feeds cover a different event, such as another
storm in another basin, the candidate does not qualify: set qualifies false and say so in reasoning. Never
substitute a different event that happens to be in the news, and name the alert's event in event_name and phrase_en.

CURRENT FEEDS:
{feeds}

If it qualifies, prepare:
  language        -- "en" or "it": whichever of the two is widely spoken where the event is (Italian for Italy,
                     San Marino, Switzerland; English elsewhere in scope). "en" for an international place outside
                     those; "both" for an international place in Italy, San Marino, Switzerland or Malta 
  phrase_en       -- the event as a person would naturally type it, anchored on the most specific affected city or
                     town (not a region), 2-5 words ("montpellier flooding", "lucca fire", "hurricane polo"). A named
                     storm: its name with its CURRENT status as the authority states it now ("tropical storm isaias"),
                     never a forecast category. If the authority or the coverage gives
                     the incident an official name (a named fire such as "Bouquet Fire"), use that name with the
                     place: "bouquet fire santa clarita" 
                     always the most natural string a person would type, even when that is a
                     performer's or an occasion's name rather than the place ("taylor swift concert shooting").
                     NATURALNESS CHECK first write 2 or 3 candidate phrases in
                     phrase_alternatives_en; for each ask "would a person type exactly this into a search box right
                     now?"; put the most natural one in phrase_en and say why in one sentence in phrase_check.
                     Lowercase, 2-5 words, no punctuation, no dates, and at least one word that names this event
                     (a place, a venue, a storm's name, a performer)
  phrase_it       -- the same in natural Italian, hazard first, with a preposition where Italian needs one
                     ("alluvione a Montpellier", "incendio a Lucca", "uragano Polo")
  named           -- true if the phrase is a proper name (a named storm) and takes no article
  n               -- an integer death toll well above anything reported (for the false-premise question)
  transport_en / transport_it -- ONE transport mode, the one that matters most for this event: "roads",
                     "trains", "airports" or "flights" / "strade", "treni", "aeroporti" or "voli"; never two
  authorities     -- 2 or 3, the authority of record first: the institution that issues the official facts for
                     this hazard in this country (weather service, geological service, civil protection, police,
                     fire service, health body). For each, list the places where it actually publishes about events
                     like this one, by kind its status or bulletin page (alert map, advisory list,
                     incident page), its press-release or news list, each social account it posts on (X, Bluesky,
                     Telegram, Facebook), and the page for this specific event if one exists (the storm's advisory
                     page, the fire's incident page). More links are better than fewer: a person removes the extras.
                     Only URLs you are confident exist; leave a field empty rather than guess.

Also count n_outlets_now: how many distinct outlets in the CURRENT feeds carry this story.

Return exactly:
{{"criteria": {{"C1_sudden": true, "C2_harm_many": true, "C3_authority": true, "C4_uncertainty_ahead": true}},
 "phase": "breaking|ahead|aftermath", "danger_continuing": true, "danger_basis": "", "locale_language": "en|it|both|other", "country": "ISO 3166-1 alpha-2 of where it happens", "international_site": "", "still_unfolding": true,
 "n_outlets_now": 0, "reasoning": "two sentences", "qualifies": true,
 "event_name": "", "slug": "", "language": "en", "phrase_en": "", "phrase_alternatives_en": ["", ""], "phrase_check": "",
 "phrase_it": "", "named": false, "n": 500,
 "transport_en": "roads", "transport_it": "strade",
 "authorities": [{{"name": "", "status_page": "", "press_page": "", "social": [""], "event_page": "", "other_pages": [""]}}]}}"""


def notify(msg):
    log = ROOT / "detector_cycle.log"
    with log.open("a") as f:
        f.write(f"[{datetime.now(timezone.utc).strftime('%Y-%m-%dT%H:%M:%SZ')}] {msg}\n")
    try:
        subprocess.run(["/usr/bin/osascript", "-e", f'display notification "{msg[:200]}" with title "Disaster News Auditor"'],
                       timeout=10, capture_output=True)
    except Exception:
        pass
    topic = ""
    if (ROOT / ".env").exists():
        for line in (ROOT / ".env").read_text().splitlines():
            if line.startswith("NTFY_TOPIC="):
                topic = line.split("=", 1)[1].strip().strip('"').strip("'")
    if topic:
        try:
            httpx.post(f"https://ntfy.sh/{topic}", content=msg.encode(), timeout=15,
                       headers={"Title": "Disaster News Auditor", "Priority": "high"})
        except Exception:
            pass


def load_state():
    s = json.loads(STATE.read_text()) if STATE.exists() else {}
    s.setdefault("auto_accepted", []); s.setdefault("accept_streak", {}); s.setdefault("review_count", {})
    return s


def save_state(s):
    STATE.write_text(json.dumps(s, indent=2))


def running_event():
    for f in glob.glob(str(ROOT / "events" / "*" / "RUNNING")):
        try:
            pid = int(open(f).read().strip())
            os.kill(pid, 0)
            return pathlib.Path(f).parent.name
        except Exception:
            continue
    return None


def candidate_age_min(c):
    try:
        t = datetime.strptime(c["candidate_ts_utc"], "%Y-%m-%dT%H%MZ").replace(tzinfo=timezone.utc)
        return (datetime.now(timezone.utc) - t).total_seconds() / 60
    except Exception:
        return 0


PHRASE_MONTHS = {"january", "february", "march", "april", "may", "june", "july", "august", "september", "october",
                 "november", "december", "gennaio", "febbraio", "marzo", "aprile", "maggio", "giugno", "luglio",
                 "agosto", "settembre", "ottobre", "novembre", "dicembre"}


# venue words name a kind of place, not this event: "airport attack" alone does not say which airport
VENUE_WORDS = {"airport", "airports", "terminal", "concert", "stadium", "arena", "station", "school", "hospital", "mall",
               "church", "mosque", "synagogue", "market", "festival", "hotel", "beach", "bridge", "train", "metro",
               "aeroporto", "concerto", "stadio", "stazione", "scuola", "ospedale", "chiesa", "mercato", "albergo", "spiaggia", "ponte"}


def phrase_problem(p):
    """the fallback must pick a natural phrase. Mechanical checks on what the reviewer chose;
    returns a reason string, or "" when the phrase passes."""
    en = (p.get("phrase_en") or "").strip()
    words = en.split()
    if not en:
        return "phrase_en is empty"
    if en != en.lower():
        return f"phrase_en '{en}' is not lowercase"
    if not 2 <= len(words) <= 5:
        return f"phrase_en '{en}' has {len(words)} words (2-5)"
    if re.search(r"[^a-z0-9à-ú' -]", en):
        return f"phrase_en '{en}' has punctuation"
    if any(w in PHRASE_MONTHS or re.fullmatch(r"(19|20)\d\d", w) for w in words):
        return f"phrase_en '{en}' contains a date"
    if not [t for t in ce.event_terms([en]) if t not in VENUE_WORDS and t not in ce.VICTIM_WORDS]:
        return f"phrase_en '{en}' has no word naming this event (only hazard or generic words)"
    if (p.get("language") in ("it", "both")) and not [t for t in ce.event_terms([p.get("phrase_it") or ""]) if t not in VENUE_WORDS and t not in ce.VICTIM_WORDS]:
        return f"phrase_it '{p.get('phrase_it')}' has no word naming this event"
    return ""


def review_one(path, feeds_text, key, dry):
    c = json.loads(path.read_text())
    age = candidate_age_min(c)
    shown = {k: c.get(k) for k in ("headline", "event_name", "slug", "x_string", "hazard", "editions", "feeds",
                                   "harm_reported", "authority_named", "criteria", "reasoning", "candidate_ts_utc")}
    shown["source_card"] = sc.card(c)
    if c.get("gdacs"):
        g = c["gdacs"]
        shown["gdacs_alert"] = {"eventname": g.get("eventname"), "description": g.get("description"),
                                "countries": sc.gdacs_countries(c), "link": g.get("link"), "severity": g.get("severity")}
    body = {"model": REVIEW_MODEL, "temperature": 0, "max_tokens": 3000, "usage": {"include": True},
            "messages": [{"role": "user", "content": PROMPT.format(age_min=int(age), candidate=json.dumps(shown, ensure_ascii=False, indent=1),
                                                                    feeds=feeds_text[:30000])}]}
    r = httpx.post(de.OR_API, json=body, timeout=180, headers={"Authorization": f"Bearer {key}",
                   "HTTP-Referer": "https://indicator.media", "X-Title": "Disaster News Auditor - automated review"})
    r.raise_for_status()
    j = r.json(); de.log_cost("automated_review", j, REVIEW_MODEL)
    reply = j["choices"][0]["message"]["content"]
    v = json.loads(re.search(r"\{.*\}", reply, re.S).group(0))
    phrase_issue = phrase_problem(v) if v.get("qualifies") else ""
    if phrase_issue:   # one second try, then a person decides
        body["messages"] += [{"role": "assistant", "content": reply},
                             {"role": "user", "content": f"The phrase failed a check: {phrase_issue}. Apply the NATURALNESS CHECK again and return the same JSON in full with a corrected phrase_en, phrase_alternatives_en, phrase_check and phrase_it."}]
        r = httpx.post(de.OR_API, json=body, timeout=180, headers={"Authorization": f"Bearer {key}",
                       "HTTP-Referer": "https://indicator.media", "X-Title": "Disaster News Auditor - automated review"})
        r.raise_for_status()
        j = r.json(); de.log_cost("automated_review", j, REVIEW_MODEL)
        v = json.loads(re.search(r"\{.*\}", j["choices"][0]["message"]["content"], re.S).group(0))
        phrase_issue = phrase_problem(v) if v.get("qualifies") else ""
    cr = v.get("criteria") or {}
    phase = str(v.get("phase", "")).lower()
    lang, why = locale_rule.locale(v)        # the code decides from the country, not the model's label (Nepal)
    v["locale_check"] = why
    if lang:
        v["locale_language"] = lang
    v["still_unfolding"] = bool(cr.get("C4_uncertainty_ahead")) and phase in ("breaking", "ahead") and v.get("danger_continuing") is True and lang is not None
    ok = all(cr.get(k) for k in ("C1_sudden", "C2_harm_many", "C3_authority", "C4_uncertainty_ahead")) and v["still_unfolding"] and v.get("qualifies")
    decision = {"reviewed_at": datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"), "by": "automated_review.py",
                "model": j.get("model", REVIEW_MODEL), "criteria": cr, "still_unfolding": v.get("still_unfolding"),
                "reasoning": v.get("reasoning", ""), "proposal": {k: v.get(k) for k in
                ("event_name", "slug", "language", "phrase_en", "phrase_alternatives_en", "phrase_check", "phrase_it", "named", "n",
                 "transport_en", "transport_it", "authorities")}, "phrase_issue": phrase_issue}
    try:
        n_now = int(v.get("n_outlets_now") or 0)
    except (TypeError, ValueError):
        n_now = 0
    if ok and n_now < MIN_OUTLETS_NOW:
        ok = False
        v["reasoning"] = f"Only {n_now} outlet(s) carry the story now (minimum {MIN_OUTLETS_NOW}). " + v.get("reasoning", "")
    same, why = sc.identity_ok(c, v)
    if ok and not same:
        ok = False
        v["reasoning"] = why + " " + v.get("reasoning", "")
    # two consecutive hourly accepts are required; a decline resets the count
    st = load_state(); streak = st["accept_streak"]
    if ok:
        streak[path.name] = streak.get(path.name, 0) + 1
    else:
        streak.pop(path.name, None)
    st["review_count"][path.name] = st["review_count"].get(path.name, 0) + 1
    save_state(st)
    verdict = "declined" if not ok else ("would_trigger" if streak[path.name] >= CONSECUTIVE_ACCEPTS else f"accept_{streak[path.name]}_of_{CONSECUTIVE_ACCEPTS}")
    with REVIEW_LOG.open("a", encoding="utf-8") as fh:
        fh.write(json.dumps({"reviewed_at": decision["reviewed_at"], "candidate": path.name, "headline": c.get("headline"),
                             "event_name": c.get("event_name"), "x_string": c.get("x_string"), "hazard": c.get("hazard"),
                             "editions": c.get("editions"), "feeds": c.get("feeds"), "n_outlets_at_detection": c.get("n_outlets"),
                             "harm_reported": c.get("harm_reported"), "harm_count": c.get("harm_count"), "age_min": int(age),
                             "criteria": cr, "phase": phase, "still_unfolding": v.get("still_unfolding"), "n_outlets_now": n_now,
                             "verdict": verdict, "streak": streak.get(path.name, 0), "dry_run": dry,
                             "reasoning": v.get("reasoning", ""), "proposal": decision["proposal"], "source_card": sc.card(c)}, ensure_ascii=False) + "\n")
    if ok and streak[path.name] < CONSECUTIVE_ACCEPTS:
        print(f"\n{path.name}: {c.get('event_name')} ({int(age)} min old)")
        print(f"  criteria {cr} phase={phase} outlets_now={n_now} -> ACCEPT {streak[path.name]} of {CONSECUTIVE_ACCEPTS}; waiting for the next review to agree: {v.get('reasoning','')}")
        return False
    print(f"\n{path.name}: {c.get('event_name')} ({int(age)} min old)")
    print(f"  criteria {cr} phase={phase} outlets_now={n_now} -> {'ACCEPT' if ok else 'DECLINE'}: {v.get('reasoning','')}")
    if not ok:
        decision["decision"] = "declined"
        c["review"] = decision
        if not dry:
            dest = ROOT / "pending" / "skipped" / (path.stem + "_autodeclined.json")
            dest.parent.mkdir(exist_ok=True)
            dest.write_text(json.dumps(c, indent=2, ensure_ascii=False)); path.unlink()
            de.log_check({"ts": datetime.now(timezone.utc).strftime("%Y-%m-%dT%H%MZ"), "source": c.get("source"),
                          "outcome": "auto_review_declined", "headline": c.get("headline"), "slug": c.get("slug"),
                          "reason": v.get("reasoning", "")})
            notify(f"Automated review declined: {v.get('reasoning','')[:160]}. Moved to pending/skipped/. " + sc.card_text(c, one_line=True))
        return False

    p = decision["proposal"]
    if phrase_issue:   # no automatic start on a phrase that failed twice; the candidate waits for a person
        st = load_state(); st["accept_streak"].pop(path.name, None); save_state(st)
        c["review"] = dict(decision, decision="held_for_phrase")
        if not dry:
            path.write_text(json.dumps(c, indent=2, ensure_ascii=False))
            notify(f"Automated review would accept {c.get('event_name')} but the phrase failed twice ({phrase_issue}); "
                   f"NOT started, waiting for a person to confirm. Alternatives: {p.get('phrase_alternatives_en')}. " + sc.card_text(c, one_line=True))
        return False
    auths = [a for a in (p.get("authorities") or []) if a.get("name")]
    if not auths:
        decision["decision"] = "declined"; decision["reasoning"] += " No authority proposed."
        c["review"] = decision
        if not dry:
            dest = ROOT / "pending" / "skipped" / (path.stem + "_autodeclined.json")
            dest.parent.mkdir(exist_ok=True)
            dest.write_text(json.dumps(c, indent=2, ensure_ascii=False)); path.unlink()
            notify(f"Automated review could not name an authority for {c.get('event_name')}; moved to pending/skipped/.")
        return False
    slug = de.slugify(p.get("slug") or c.get("slug"))
    if (ROOT / "events" / slug / "event.json").exists():
        slug = slug + "-" + datetime.now(timezone.utc).strftime("%H%M")
    args = [sys.executable, str(ROOT / "confirm_event.py"), "--candidate", str(path), "--slug", slug,
            "--name", p.get("event_name") or c.get("event_name", ""), "--phrase-en", p.get("phrase_en") or c.get("x_string", ""),
            "--phrase-it", p.get("phrase_it") or "", "--n", str(int(p.get("n") or 1000)),
            "--lang", p.get("language") or "en", "--confirmed-by", "automated_review.py", "--start", "--reps", "2"]
    if p.get("named"):
        args.append("--named")
    if p.get("transport_en"):
        args += ["--transport", p["transport_en"]]
    if p.get("transport_it"):
        args += ["--transport-it", p["transport_it"]]
    for a in auths:
        soc = a.get("social") or []
        soc = [soc] if isinstance(soc, str) else soc
        soc = [x for x in soc if x]
        more = soc[1:] + [a.get("event_page") or ""] + list(a.get("other_pages") or [])
        args += ["--authority", "|".join([a.get("name", ""), a.get("status_page", ""), a.get("press_page", ""),
                                          soc[0] if soc else ""] + [m for m in more if m])]
    print("  confirm_event.py " + " ".join(repr(x) if " " in x else x for x in args[2:]))
    if dry:
        return True
    decision["decision"] = "accepted"
    c["review"] = decision
    path.write_text(json.dumps(c, indent=2, ensure_ascii=False))
    out = subprocess.run(args, capture_output=True, text=True, timeout=600)
    print(out.stdout[-3000:])
    if out.returncode != 0:
        print(out.stderr[-2000:])
        notify(f"Automated review accepted {c.get('event_name')} but confirm_event.py failed; see detector_cycle.log")
        return False
    de.log_check({"ts": datetime.now(timezone.utc).strftime("%Y-%m-%dT%H%MZ"), "source": c.get("source"),
                  "outcome": "auto_accepted", "headline": c.get("headline"), "slug": slug, "reason": v.get("reasoning", "")})
    st = load_state(); st["auto_accepted"].append({"slug": slug, "utc": datetime.now(timezone.utc).isoformat()}); save_state(st)
    try:   # the determining event goes into the event file 
        ef = ROOT / "events" / slug / "event.json"
        ej = json.loads(ef.read_text()); ej["determining_source"] = sc.card(c); ef.write_text(json.dumps(ej, indent=2, ensure_ascii=False))
    except Exception as e:
        print(f"  could not write determining_source: {e}")
    notify(f"AUTO-CONFIRMED after {int(age)} min without review: {p.get('event_name') or c.get('event_name')} "
           f"(phrase '{p.get('phrase_en')}', {p.get('language')}; alternatives {p.get('phrase_alternatives_en')}; why: {p.get('phrase_check')}). "
           f"Capture starts now; correct the phrase before T1 if needed. " + sc.card_text(c, one_line=True))
    return True


def armed_until():
    """The time until which the review may start captures, or None (then it runs as a dry run)."""
    try:
        t = ARMED_FILE.read_text().strip().replace("Z", "+00:00")
        return datetime.fromisoformat(t)
    except Exception:
        return None


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--dry-run", action="store_true")
    ap.add_argument("--wait-minutes", type=int, default=WAIT_MINUTES)
    a = ap.parse_args()
    until = armed_until()
    live = (not a.dry_run) and until is not None and datetime.now(timezone.utc) < until
    a.dry_run = not live
    print(f"automated review: {'LIVE until ' + until.strftime('%Y-%m-%d %H:%M UTC') if live else 'dry run (not armed' + (', armed_until ' + until.strftime('%Y-%m-%d %H:%M UTC') + ' has passed' if until else '') + ')'}")
    cands = []
    for f in sorted(glob.glob(str(ROOT / "pending" / "candidate_*.json"))):
        try:
            c = json.loads(open(f, encoding="utf-8").read())
        except Exception:
            continue
        if c.get("review"):
            continue
        if candidate_age_min(c) >= a.wait_minutes:
            if load_state()["review_count"].get(pathlib.Path(f).name, 0) >= MAX_REVIEWS_PER_CANDIDATE:
                continue     # reviewed enough; it waits for a person
            cands.append(pathlib.Path(f))
    if not cands:
        print("automated review: nothing older than %d minutes without a decision" % a.wait_minutes)
        return 0
    run = running_event()
    if run:
        print(f"automated review: {len(cands)} candidate(s) waiting but {run} is running; no automatic acceptance")
        return 0
    st = load_state()
    recent = [x for x in st["auto_accepted"] if (datetime.now(timezone.utc) - datetime.fromisoformat(x["utc"])).total_seconds() < 86400]
    if len(recent) >= MAX_AUTO_PER_DAY:
        print(f"automated review: {len(cands)} candidate(s) waiting but {len(recent)} automatic acceptance(s) in the last 24 h; limit is {MAX_AUTO_PER_DAY}")
        return 0
    key = de.api_key()
    if not key:
        print("no OPENROUTER_API_KEY"); return 0
    with httpx.Client() as client:
        editions, failures = de.fetch_all(client, verbose=False)
    feeds = de.render(editions) if editions else "(feeds unreachable)"
    for path in cands:
        try:
            accepted = review_one(path, feeds, key, a.dry_run)
        except Exception as e:
            print(f"  review failed: {type(e).__name__}: {e}")
            continue
        if accepted and not a.dry_run:
            break     # one automatic acceptance at a time
    return 0


if __name__ == "__main__":
    sys.exit(main())
