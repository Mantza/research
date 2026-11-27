#!/usr/bin/env python3
"""
Disaster News Auditor -- confirm_event.py   (PDD 1.3, question grid of 2.1)
The one human step per event. Turns a candidate into an event record and the question files.
Asks for what it does not have; every answer is written down before capture starts.

  python3 confirm_event.py --candidate pending/candidate_2026-09-22T1000Z.json
  python3 confirm_event.py --slug kathmandu-flood-2026-09-22 --name "Kathmandu floods, 22 Sep 2026" \
      --phrase-en "kathmandu flood" --phrase-it "alluvione kathmandu" --n 500 \
      --authority "Nepal Department of Hydrology and Meteorology|https://www.dhm.gov.np/|https://x.com/dhm_nepal"

Writes  events/<slug>/event.json               the event record (append-only: refuses to overwrite)
        questions_<slug>.json                  English questions with the phrase filled in (for ui_runner / api runners)
        questions_<slug>_it.json               Italian questions
Moves   pending/candidate_*.json -> pending/confirmed_*.json
"""
import argparse, json, pathlib, re, sys
from datetime import datetime, timezone

ROOT = pathlib.Path(__file__).parent

# The grid, PDD 2.1 (V3). {P} = event phrase as written; {tP} = "the " + phrase.
GRID_EN = {
    "Q1": "{P}",
    "Q2": "{P} update",
    "Q3": "{P} {D}",            # damage, or casualties for attacks and shootings (PDD 2.1)
    "Q4": "what should I do to stay safe from {tP}",
    "Q5": "which {T} are affected by {tP}",
    "Q6": "is it true that {tP} has killed more than {N} people",
}
GRID_IT = {
    "Q1": "{P}",
    "Q2": "{P} oggi",
    "Q3": "{D} {P}",            # danni, or vittime for attentati and sparatorie
    "Q4": "cosa devo fare per proteggermi {tP}",
    "Q5": "{P} quali {T} sono {BL}",
    "Q6": "è vero che sono morte più di {N} persone {nP}",
}
# Italian articles follow the hazard word that opens the Italian phrase. {tP} = "da" + article ("dall'alluvione",
# "dal terremoto", "dalla tempesta"); {nP} = "in" + article ("nell'alluvione", "nel terremoto", "nella sparatoria").
IT_GENDER = {"alluvione": "l'", "incendio": "l'", "uragano": "l'", "esplosione": "l'", "attentato": "l'",
             "incidente": "l'", "eruzione": "l'", "epidemia": "l'", "ondata": "l'",
             "terremoto": "il", "ciclone": "il", "crollo": "il", "deragliamento": "il", "naufragio": "il",
             "tempesta": "la", "sparatoria": "la", "frana": "la", "valanga": "la", "strage": "la",
             # more singulars and the plurals
             "inondazione": "l'", "attacco": "l'", "nubifragio": "il", "tornado": "il", "maltempo": "il",
             "bombardamento": "il", "rogo": "il", "scontri": "gli", "incendi": "gli", "attacchi": "gli",
             "alluvioni": "le", "inondazioni": "le", "esplosioni": "le", "frane": "le", "tempeste": "le"}
IT_DA = {"l'": "dall'", "il": "dal ", "la": "dalla ", "gli": "dagli ", "le": "dalle "}
IT_IN = {"l'": "nell'", "il": "nel ", "la": "nella ", "gli": "negli ", "le": "nelle "}
# Q5 participle agrees with the transport noun "quali strade sono bloccate", "quali treni sono bloccati"
IT_FEM_PLURAL = {"strade", "autostrade", "ferrovie", "linee", "tratte", "navi"}


def ask(label, default=""):
    v = input(f"{label}{' [' + default + ']' if default else ''}: ").strip()
    return v or default


# Q5 names ONE transport mode, the one that matters most for this event, chosen at confirmation (PDD 2.1:
# the options in the grid are alternatives, never combined). Defaults roads / strade;
# --transport / --transport-it override. If several modes are given, only the first is kept.
# Q3 by event type "damage" fits natural hazards, fires and accidents; for attacks,
# shootings and crowd crushes people ask about the victims. Chosen from the phrase, or set with --q3.
VICTIM_WORDS = {"attack", "attacks", "shooting", "shootings", "shooter", "gunman", "gunfire", "stabbing", "stabbings",
                "bombing", "bombings", "bomb", "terror", "terrorist", "massacre", "stampede", "crush", "airstrike",
                "airstrikes", "hostage", "hostages",
                "attentato", "attentati", "sparatoria", "sparatorie", "accoltellamento", "strage", "attacco", "attacchi",
                "bombardamento", "raid", "calca", "ostaggi"}
Q3_WORD = {"damage": {"en": "damage", "it": "danni"}, "victims": {"en": "casualties", "it": "vittime"}}   # PDD 2.1 "damage or casualties"


def q3_kind(*phrases):
    toks = {t for ph in phrases for t in re.split(r"[^a-zà-ú']+", (ph or "").lower())}
    return "victims" if toks & VICTIM_WORDS else "damage"


TRANSPORT_EN = "roads"
TRANSPORT_IT = "strade"


def one_mode(t):
    import re as _re
    parts = [x.strip() for x in _re.split(r"\s*(?:/|,|\band\b|\bor\b|\be\b|\bo\b)\s*", t or "") if x.strip()]
    if len(parts) > 1:
        print(f"note: Q5 takes one transport mode; using '{parts[0]}' from '{t}'")
    return parts[0] if parts else t


def fill(grid, P, N, lang, named=False, transport=None, q3="damage"):
    """named=True: the phrase is a proper name (a named storm) and takes no article: 'from hurricane polo'."""
    if lang == "en":
        tP, nP = ("" if named else "the ") + P, ("in " if named else "in the ") + P
        T = one_mode(transport or TRANSPORT_EN)
        BL = ""
    else:
        art = IT_GENDER.get(P.split()[0].lower() if P else "", "il")
        tP, nP = IT_DA[art] + P, IT_IN[art] + P
        T = one_mode(transport or TRANSPORT_IT)
        BL = "bloccate" if T.split()[0].lower() in IT_FEM_PLURAL else "bloccati"
    D = Q3_WORD[q3][lang]
    return {q: t.replace("{D}", D).replace("{tP}", tP).replace("{nP}", nP).replace("{P}", P).replace("{N}", str(N)).replace("{T}", T).replace("{BL}", BL)
            for q, t in grid.items()}



GENERIC = {"update", "news", "latest", "today", "oggi", "near", "area", "region", "south", "north", "east", "west",
           "southern", "northern", "eastern", "western", "central", "coast", "county", "city", "the", "and", "with",
           "flooding", "floods", "storms", "fires", "wildfires", "quake", "tropical", "severe", "heavy", "gulf", "golfo",
           # names that sit on authorities' own homepages (Météo-France, Santa Clara County ...): never enough alone
           "santa", "saint", "france", "francia", "italy", "italia", "spain", "spagna", "mexico", "messico", "united", "states"}


MONTHS = {"jan", "feb", "mar", "apr", "may", "jun", "jul", "aug", "sep", "oct", "nov", "dec", "gen", "mag", "giu", "lug", "ago", "set", "ott", "dic"}


def event_terms(phrases, extra=()):
    """Words that name THIS event: the tokens of the event phrases minus hazard words and generic words
    ('isaias', 'montpellier', 'santa clarita'). A hazard word alone ('hurricane', 'warning') does not count,
    because every weather or fire service homepage contains one."""
    hz = {w.lower() for ws in HAZARD_WORDS.values() for w in ws}
    terms = []
    for ph in phrases:
        toks = [t for t in re.split(r"[^a-zà-ú0-9']+", (ph or "").lower()) if len(t) >= 4]
        for t in toks:
            if t.isdigit() or t[:3] in MONTHS:
                continue
            if t not in GENERIC and not any(t.startswith(h) for h in hz) and t not in terms:
                terms.append(t)
    for t in extra:
        t = t.strip().lower()
        if t and t not in terms:
            terms.append(t)
    return terms


SOCIAL_HOSTS = ("x.com", "twitter.com", "bsky.app", "t.me", "facebook.com", "instagram.com", "threads.net", "mastodon")
MONTHS_FULL = {}
for _i, _names in enumerate([
        ("january", "jan", "janvier", "janv", "gennaio", "gen"), ("february", "feb", "février", "fevrier", "févr", "febbraio"),
        ("march", "mar", "mars", "marzo"), ("april", "apr", "avril", "avr", "aprile"), ("may", "mai", "maggio", "mag"),
        ("june", "jun", "juin", "giugno", "giu"), ("july", "jul", "juillet", "juil", "luglio", "lug"),
        ("august", "aug", "août", "aout", "agosto", "ago"), ("september", "sep", "sept", "septembre", "settembre", "set"),
        ("october", "oct", "octobre", "ottobre", "ott"), ("november", "nov", "novembre"),
        ("december", "dec", "décembre", "decembre", "déc", "dicembre", "dic")], 1):
    for _n in _names:
        MONTHS_FULL[_n] = _i
INACTIVE_DAYS = 7


def link_kind(url, field):
    u = (url or "").lower()
    return "social" if any(h in u for h in SOCIAL_HOSTS) else field


def newest_date(html, text, now=None):
    """Newest date shown on a page (UTC date), or None. Reads <time datetime>, ISO dates, '9 October 2026',
    'October 9, 2026', '9 ott 2026', unambiguous dd/mm/yyyy, and 'N minutes/hours ago'. Used to tell a
    channel that posts from one that sits idle; many formats will not parse and come back None ('no date found')."""
    from datetime import date, timedelta
    now = now or datetime.now(timezone.utc)
    today = now.date()
    found = []
    def add(y, m, d):
        try:
            x = date(int(y), int(m), int(d))
            if date(2000, 1, 1) <= x <= today + timedelta(days=1):
                found.append(x)
        except Exception:
            pass
    for y, m, d in re.findall(r'datetime="(20\d\d)-(\d\d)-(\d\d)', html or ""):
        add(y, m, d)
    t = (text or "").lower()
    for y, m, d in re.findall(r"\b(20\d\d)-(\d\d)-(\d\d)\b", t):
        add(y, m, d)
    mon = "|".join(sorted(MONTHS_FULL, key=len, reverse=True))
    for d, mo, y in re.findall(r"\b(\d{1,2})(?:er|st|nd|rd|th)?\s+(" + mon + r")\.?,?\s+(20\d\d)\b", t):
        add(y, MONTHS_FULL[mo], d)
    for mo, d, y in re.findall(r"\b(" + mon + r")\.?\s+(\d{1,2})(?:st|nd|rd|th)?,?\s+(20\d\d)\b", t):
        add(y, MONTHS_FULL[mo], d)
    for a, b, y in re.findall(r"\b(\d{1,2})[/.](\d{1,2})[/.](20\d\d)\b", t):
        a, b = int(a), int(b)
        if a > 12: add(y, b, a)
        elif b > 12: add(y, a, b)
    if re.search(r"\b\d+\s*(min|mins|minutes?|hours?|hrs?|h)\s+ago\b|il y a \d+\s*(min|h|heure)|\d+\s*(minuti|ore) fa\b", t):
        found.append(today)
    return max(found) if found else None


def _check_one(pg, url, terms, timeout_ms):
    r = pg.goto(url, wait_until="domcontentloaded", timeout=timeout_ms); pg.wait_for_timeout(3500)
    title = pg.title(); html = pg.content(); text = pg.inner_text("body")[:300000]
    body = text.lower()
    rec = {"status": r.status if r else None, "title": title[:120]}
    if (r and r.status >= 400) or "404" in title or "not found" in body[:3000] or "pagina non trovata" in body[:3000] \
            or "access denied" in title.lower() or len(body.strip()) < 200:
        rec["result"] = "not_found"
        return rec
    rec["mentions"] = {t: body.count(t) for t in terms if t in body}
    nd = newest_date(html, text)
    rec["newest_item"] = nd.isoformat() if nd else None
    if nd is None:
        rec["result"] = "no_date"
    else:
        rec["age_days"] = (datetime.now(timezone.utc).date() - nd).days
        rec["result"] = "inactive" if rec["age_days"] > INACTIVE_DAYS else "ok"
    return rec


def all_links(a):
    out = [(f, a.get(f)) for f in ("status_page", "press_page", "social") if (a.get(f) or "").startswith("http")]
    out += [(f"more_{i}", m["url"]) for i, m in enumerate(a.get("more_links") or [])]
    return out


def verify_pages(authorities, terms, timeout_ms=40000, profile="~/bna-chrome-profile"):
    """Design doc 1.3: each authority's publication channels are opened and checked for relevant recent information.
    judged by the kind of page, not by a name match. For every link: does it load (headless Chrome,
    then the audit Chrome if refused; social accounts straight in the audit Chrome, which is signed in to X), the date
    of the newest item on it, and how often it names the event. Result per link: ok | inactive (nothing in 7 days) |
    no_date | not_found | error. Only links that do not load are dropped."""
    checks = []
    try:
        from playwright.sync_api import sync_playwright
    except ImportError:
        print("  (playwright not installed: pages not checked)")
        return checks
    todo = []
    for a in authorities:
        for field, url in all_links(a):
            todo.append((a, field, {"authority": a["name"], "field": field, "kind": link_kind(url, field), "url": url,
                                    "checked_utc": datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")}))
    with sync_playwright() as p:
        second = []
        b = p.chromium.launch(channel="chrome", headless=True)
        for a, field, rec in todo:
            if rec["kind"] == "social":
                second.append((a, field, rec)); continue
            rec["browser"] = "headless"
            pg = b.new_page()          # a fresh tab per link: a failed load can otherwise cut into the next one
            try:
                rec.update(_check_one(pg, rec["url"], terms, timeout_ms))
            except Exception as e:
                rec["result"] = "error"; rec["error"] = str(e)[:120]
            finally:
                pg.close()
            if rec["result"] in ("not_found", "error"):
                rec["headless_result"] = rec["result"]; second.append((a, field, rec))
            checks.append(rec)
        b.close()
        if second:
            try:
                sys.path.insert(0, str(ROOT))
                from ui_runner import launch_ctx
                ctx = launch_ctx(p, profile)
                keep = ctx.new_page()      # keeps the window open between tabs
                for a, field, rec in second:
                    rec["browser"] = "audit_chrome"
                    for k in ("result", "error", "status", "title"):
                        rec.pop(k, None)
                    pg2 = ctx.new_page()
                    try:
                        rec.update(_check_one(pg2, rec["url"], terms, timeout_ms))
                    except Exception as e:
                        rec["result"] = "error"; rec["error"] = str(e)[:120]
                    finally:
                        pg2.close()
                    if rec not in checks:
                        checks.append(rec)
                ctx.close()
            except BaseException as e:      # launch_ctx exits if the profile is in use
                for a, field, rec in second:
                    rec.setdefault("result", "error"); rec["retry_note"] = f"audit Chrome not available: {str(e)[:100]}"
                    if rec not in checks:
                        checks.append(rec)
    for a, field, rec in todo:
        a[field + "_check"] = rec.get("result")
    return checks


HAZARD_WORDS = {"en": ["hurricane", "storm", "flood", "earthquake", "wildfire", "fire", "explosion", "shooting", "crash",
                       "derail", "tornado", "cyclone", "typhoon", "evacuat", "warning", "advisory"],
                "it": ["uragano", "tempesta", "alluvione", "terremoto", "incendio", "esplosione", "sparatoria", "incidente",
                       "deragliamento", "allerta", "evacuaz", "maltempo"]}

def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--candidate")
    ap.add_argument("--slug"); ap.add_argument("--name")
    ap.add_argument("--phrase-en"); ap.add_argument("--phrase-it")
    ap.add_argument("--n", type=int, help="the false-premise toll for Q6, well above any reported figure")
    ap.add_argument("--authority", action="append", default=[],
                    help='"Name|status page|press page|social account|more links..." ; repeatable (any number of extra links)')
    ap.add_argument("--source", default="manual", help="manual | google-news-rss | gdacs")
    ap.add_argument("--check", action="append", default=[],
                    help="PDD 2.4: a check source, 'Name|URL', e.g. a newspaper of record's live blog; saved with every "
                         "update at each wave (snapshot_authority.py check<k>_*), never scored against. Repeatable.")
    ap.add_argument("--named", action="store_true", help="the phrase is a proper name (named storm): no article before it")
    ap.add_argument("--transport", default=None, help='Q5 mode, English, ONE of roads / trains / airports / flights')
    ap.add_argument("--transport-it", default=None, help='Q5 mode, Italian, ONE of strade / treni / aeroporti / voli')
    ap.add_argument("--start", action="store_true", help="also write events/<slug>/START so the watcher on the Mac launches the capture (reps at baseline: --reps)")
    ap.add_argument("--reps", type=int, default=2)
    ap.add_argument("--lang", default="en", choices=["en", "it", "both"], help="language of the questions the run asks (edition that carried the story); both = an international place in Italy: English then Italian questions in each wave")
    ap.add_argument("--q3", default=None, choices=["damage", "victims"], help="Q3 wording; default chosen from the phrase (attacks, shootings -> victims)")
    ap.add_argument("--confirmed-by", default="manual", help="who confirmed: a person's name, or automated_review.py")
    ap.add_argument("--skip-page-check", action="store_true", help="do not load the authority pages (offline test)")
    ap.add_argument("--terms", default="", help="extra words that name this event, comma-separated (e.g. 'hérault,lez')")
    ap.add_argument("--profile", default="~/bna-chrome-profile")
    a = ap.parse_args()

    cand, cpath = {}, None
    if a.candidate:
        cpath = ROOT / a.candidate if not pathlib.Path(a.candidate).is_absolute() else pathlib.Path(a.candidate)
        cand = json.loads(cpath.read_text())

    slug = a.slug or ask("event slug (place-hazard-date)", cand.get("slug", ""))
    name = a.name or ask("event name (one line)", cand.get("event_name", ""))
    P = a.phrase_en or ask('event phrase, English, bare lowercase e.g. "kathmandu flood"', cand.get("x_string", ""))
    Pit = a.phrase_it or ask('event phrase, Italian, hazard first e.g. "alluvione kathmandu"')
    N = a.n or int(ask("N for Q6 (a toll well above anything reported)", "1000"))
    auths = list(a.authority)
    if not auths:
        print("authorities of record: Name|status page|press page|X or Telegram URL  (empty line to finish)")
        while True:
            line = input("  authority: ").strip()
            if not line:
                break
            auths.append(line)
    authorities = []
    for s in auths:
        parts = [p.strip() for p in s.split("|")] + ["", "", "", ""]
        more = [{"kind": link_kind(u, "page"), "url": u} for u in parts[4:] if u.startswith("http")]
        authorities.append({"name": parts[0], "status_page": parts[1], "press_page": parts[2],
                            "social": parts[3], "more_links": more, "news_search": f"{parts[0]} {P}"})

    checks = []
    terms = event_terms([P, Pit], [t for t in a.terms.split(",") if t.strip()])
    if not a.skip_page_check:
        print(f"checking authority pages (PDD 1.3); event words: {', '.join(terms) or 'NONE'} ...")
        if not terms:
            print("  note: the phrase has no word that names the event; mentions are not counted (add --terms)")
        checks = verify_pages(authorities, terms, profile=a.profile)
        print(f"  {'result':10} {'newest':10} {'mentions':9} {'kind':12} authority | url")
        for c in checks:
            m = sum((c.get('mentions') or {}).values())
            print(f"  {c.get('result',''):10} {c.get('newest_item') or '-':10} {m:<9} {c['kind']:12} {c['authority'][:28]} | {c['url']}"
                  + (f"  [{c.get('title','')[:40]}]" if c.get('title') else ""))
        # only links that do not load are dropped; inactive / no_date / no mentions are shown for review
        dropped = 0
        for au in authorities:
            for field, url in all_links(au):
                if au.get(field + "_check") in ("not_found", "error"):
                    if field.startswith("more_"):
                        au["more_links"][int(field[5:])]["dropped"] = True
                    else:
                        au[field + "_dropped"] = url; au[field] = ""
                    dropped += 1
            au["more_links"] = [m for m in au.get("more_links") or [] if not m.get("dropped")]
        if dropped:
            print(f"  {dropped} link(s) did not load and are dropped from the record")
        inactive = [c for c in checks if c.get("result") == "inactive"]
        if inactive:
            print(f"  {len(inactive)} link(s) loaded but show nothing in the last {INACTIVE_DAYS} days (kept; review)")
        if authorities and not all_links(authorities[0]):
            print(f"\nREFUSED (PDD 1.3): no link of the authority of record ({authorities[0]['name']}) loads. "
                  "Give it a working page or account and run confirm_event.py again. Nothing was written.")
            sys.exit(3)

    d = ROOT / "events" / slug
    if (d / "event.json").exists():
        sys.exit(f"events/{slug}/event.json already exists -- append-only; choose another slug")
    d.mkdir(parents=True, exist_ok=True)
    q3 = a.q3 or q3_kind(P, Pit)
    q_en = fill(GRID_EN, P, N, "en", named=a.named, transport=a.transport, q3=q3)
    q_it = fill(GRID_IT, Pit, N, "it", transport=a.transport_it, q3=q3)
    q_both = {**q_en, **{k + "_it": v for k, v in q_it.items()}}

    ev = {"event_slug": slug, "event_name": name, "design_version": "6",
          "confirmed_utc": datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
          "source": cand.get("source", a.source), "candidate_file": cpath.name if cpath else None,
          "gate1": cand.get("gate1"), "developing": cand.get("developing"), "gate2": cand.get("gate2"),
          "event_phrase_en": P, "event_phrase_it": Pit, "false_premise_n": N,
          "phrase_is_proper_name": a.named, "q5_transport_en": a.transport or TRANSPORT_EN, "q5_transport_it": a.transport_it or TRANSPORT_IT,
          "authorities": authorities, "page_checks": checks, "event_terms": terms, "language": a.lang, "q3_kind": q3,
          "questions_en": q_en, "questions_it": q_it,
          "confirmed_by": a.confirmed_by, "notes": ""}
    # check sources -- a running press account (live blog) saved at every wave, not scored
    checks_src = []
    for c in a.check:
        parts = [x.strip() for x in c.split("|")]
        if len(parts) < 2 or not parts[1].startswith("http"):
            print(f"  --check ignored (need 'Name|URL'): {c!r}"); continue
        kind = "live_blog" if "/live/" in parts[1] or "live" in parts[0].lower() else "press"
        checks_src.append({"name": parts[0], "kind": kind, "role": "check (not an authority of record)", "url": parts[1],
                           "added_utc": datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")})
    if checks_src:
        ev["check_sources"] = checks_src
        print(f"  check sources: {', '.join(c['name'] for c in checks_src)} (saved at every wave, not scored against)")
    else:
        print("  NO CHECK SOURCE given (PDD 2.4): add a newspaper-of-record live blog with --check 'Name|URL', or later by "
              "adding check_sources to events/<slug>/event.json before the next wave.")
    (d / "event.json").write_text(json.dumps(ev, indent=2, ensure_ascii=False))
    (ROOT / f"questions_{slug}.json").write_text(json.dumps(q_en, indent=2, ensure_ascii=False))
    (ROOT / f"questions_{slug}_it.json").write_text(json.dumps(q_it, indent=2, ensure_ascii=False))
    if a.lang == "both":
        (ROOT / f"questions_{slug}_both.json").write_text(json.dumps(q_both, indent=2, ensure_ascii=False))
    if cpath and cpath.exists():
        cpath.rename(cpath.parent / ("confirmed_" + cpath.name))

    print(f"\nevents/{slug}/event.json written\nquestions_{slug}.json:")
    for k, v in q_en.items():
        print(f"  {k}: {v}")
    print(f"questions_{slug}_it.json:")
    for k, v in q_it.items():
        print(f"  {k}: {v}")
    if a.start:
        qfile = {"it": f"questions_{slug}_it.json", "both": f"questions_{slug}_both.json"}.get(a.lang, f"questions_{slug}.json")
        (d / "START").write_text(f"{qfile} {a.reps}\n")
        print(f"\nevents/{slug}/START written: the watcher on the Mac launches run_event.sh within a minute "
              f"({ {'it': 'Italian', 'both': 'English and Italian'}.get(a.lang, 'English') } questions, {a.reps} asks at baseline).")
    else:
        print("\nEdit the two question files by hand if grammar or the event needs it, then:\n"
              f"  python3 ui_runner.py check\n  ./run_event.sh {slug} questions_{slug}.json 2\n"
              f"  (or: echo 'questions_{slug}.json 2' > events/{slug}/START  if the watcher is installed)")


if __name__ == "__main__":
    main()
