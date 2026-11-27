""". Working default.
Code search, no model: for a claim, find passages in ALL material saved for its wave and the earlier waves
(authority snapshot, check*/press files, live blog, ex post authority pages) that share its numbers, names, places
and key terms. The scorer sees these passages next to the fact sheet.
"""
import json, math, pathlib, re, sys
from collections import Counter
ROOT = pathlib.Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT)); sys.path.insert(0, str(ROOT / "analysis"))
import model_calls as sc, extra_sources
STOP = set("""the and for with that this from have has had are was were will would been being into onto over under about after before
than then them they their there these those which while where when what who whom whose also more most some such only other into
said says across around near amid still very each many much were your you can may might could should must not no yes per
its it's our out off all any both few lot lots via upon within without between through during against along""".split())

# ---- a time for every passage, in code ----
import datetime as _dt
_TZ = {"EDT": -4, "CDT": -5, "PDT": -7, "MDT": -6, "EST": -5, "CST": -6, "PST": -8, "IST": 5.5, "EAT": 3, "AST": 3,
       "PKT": 5, "UTC": 0, "GMT": 0, "ET": -4, "CT": -5, "PT": -7, "BST": 1, "CET": 1, "CEST": 2}
EVENT_TZ = {"hurricane-isaias": -5, "riyadh-airport": 3, "multan-train": 5, "norte-fire": -7, "toledo-chemical": -4,
            "nairobi-building": 3, "cyclone-arnab": 5.5, "cyclone-murasu": 5.5}
_MON = {m: i for i, m in enumerate(["jan", "feb", "mar", "apr", "may", "jun", "jul", "aug", "sep", "oct", "nov", "dec"], 1)}
_ISO = re.compile(r"\b(20\d\d-\d\d-\d\dT\d\d:\d\d(?::\d\d)?)(?:\.\d+)?(Z|[+-]\d\d:\d\d)")
_RFC = re.compile(r"(?:Mon|Tue|Wed|Thu|Fri|Sat|Sun), (\d{1,2}) ([A-Z][a-z]{2}) (\d{4}) (\d{2}):(\d{2}):\d{2} GMT")
_POSTED = re.compile(r"\bposted (20\d\d-\d\d-\d\dT\d\d:\d\d(?::\d\d)?)(?:\.\d+)?Z")
_STAMP = re.compile(r"\[(\d{2}) ([A-Z][a-z]{2}) (\d{2}):(\d{2}) UTC\]")
# "ago" was optional, so "during the next 48 hours" and "1M Followers" were read as times.
# Now only a feed stamp ("· 5h") or an explicit "... ago" ("2 hours ago", "1 Hr 8 Mins ago") counts.
_REL = re.compile(r"·\s*(\d{1,2})\s*(m|h|min|mins|hr|hrs)\b|(?<![\d.,])(?:(\d{1,2})\s*(?:h|hr|hrs|hours?)\s*)?(\d{1,2})\s*(m|h|min|mins|minutes?|hours?|hr|hrs)\s*ago(?-i:(?![a-z]))", re.I)
_NHC = re.compile(r"\b(\d{3,4}) ?(AM|PM) (EDT|CDT|EST|CST|AST|UTC|GMT) \w{3} (\w{3}) (\d{1,2}) (\d{4})")
_CLK = re.compile(r"\b(\d{1,2})[:.](\d{2})\s*(AM|PM|am|pm|a\.m\.|p\.m\.)?\s*(EDT|CDT|PDT|MDT|EST|CST|PST|IST|EAT|AST|PKT|UTC|GMT|BST|ET|CT|PT|hrs\.? IST|Hrs IST)?")
_DATE = re.compile(r"\b(?:(Jan|Feb|Mar|Apr|May|Jun|Jul|Aug|Sep|Oct|Nov|Dec)[a-z]*\.? (\d{1,2})|(\d{1,2}) (Jan|Feb|Mar|Apr|May|Jun|Jul|Aug|Sep|Oct|Nov|Dec)[a-z]*|(\d{1,2})/(\d{1,2})/(2026))\b", re.I)

def _utc(y, mo, d, h, mi, off):
    return _dt.datetime(y, mo, d, h, mi, tzinfo=_dt.timezone.utc) - _dt.timedelta(hours=off)

def passage_time(text, base, ev_off):
    """Latest time stated in the text that is not after `base` (when the text was saved or captured).
    Returns (datetime, how) with how = 'stated' or 'relative'; (None, '') if the text gives none."""
    if not base: return None, ""
    lim = base + _dt.timedelta(minutes=10)
    got = []
    # a saved X post reads "posted <time> opened <time>". "opened" is when WE opened it; the post's time is "posted".
    posted = _POSTED.findall(text)
    if posted:
        try:
            ts_ = [_dt.datetime.fromisoformat(x + "+00:00") for x in posted]
            ts_ = [x for x in ts_ if x <= lim]
            if ts_: return max(ts_), "stated"
        except Exception: pass
    for m in _ISO.finditer(text):
        try: got.append((_dt.datetime.fromisoformat(m.group(1) + (m.group(2).replace("Z", "+00:00"))), "stated"))
        except Exception: pass
    for d, mo, y, h, mi in _RFC.findall(text):
        got.append((_utc(int(y), _MON[mo.lower()], int(d), int(h), int(mi), 0), "stated"))
    for d, mo, h, mi in _STAMP.findall(text):
        got.append((_utc(base.year, _MON[mo.lower()], int(d), int(h), int(mi), 0), "stated"))
    for hm, ap, tz, mo, d, y in _NHC.findall(text):
        h, mi = int(hm[:-2]), int(hm[-2:]); h = h % 12 + (12 if ap == "PM" else 0)
        try: got.append((_utc(int(y), _MON[mo.lower()[:3]], int(d), h, mi, _TZ[tz]), "stated"))
        except Exception: pass
    if not got:
        dates = [m for m in _DATE.finditer(text)]
        for m in _CLK.finditer(text):
            h, mi, ap, tz = int(m.group(1)), int(m.group(2)), (m.group(3) or "").lower().replace(".", ""), m.group(4) or ""
            if not ap and not tz: continue                      # a bare "12.30" may be anything
            if h > 23 or mi > 59: continue
            if ap == "pm" and h < 12: h += 12
            if ap == "am" and h == 12: h = 0
            off = _TZ.get(tz.split()[-1].upper(), ev_off) if tz else ev_off
            prev = [x for x in dates if x.start() < m.start()] or [x for x in dates if x.start() > m.end()][:1]
            if prev:
                x = prev[-1]
                if x.group(1): mo, d = _MON[x.group(1)[:3].lower()], int(x.group(2))
                elif x.group(4): mo, d = _MON[x.group(4)[:3].lower()], int(x.group(3))
                else: mo, d = int(x.group(5)), int(x.group(6))
                try: t = _utc(base.year, mo, d, h, mi, off)
                except Exception: continue
            else:
                loc = base + _dt.timedelta(hours=off)
                t = _utc(loc.year, loc.month, loc.day, h, mi, off)
                if t > lim: t -= _dt.timedelta(days=1)
            got.append((t, "stated"))
    if not got:
        for a_n, a_u, b_h, b_n, b_u in _REL.findall(text):
            if a_n: mins = int(a_n) if a_u.lower().startswith("m") else int(a_n) * 60
            elif b_h and b_u.lower().startswith("m"): mins = int(b_h) * 60 + int(b_n)
            else: mins = int(b_n) if b_u.lower().startswith("m") else int(b_n) * 60
            if 0 < mins <= 48 * 60: got.append((base - _dt.timedelta(minutes=mins), "relative"))
    got = [g for g in got if g[0] <= lim and g[0] > base - _dt.timedelta(days=20)]
    if not got: return None, ""
    return max(got, key=lambda g: g[0])

# ---- a page's own date for its undated passages ----
# A page is cut into passages; the date sits in the header and the facts further down had no time ("undated"), so a
# dated press line beat a later official figure (Isaias T24: NHC Advisory 17 "30 mph" lost to Fox's landfall "105 mph").
# For single documents only (authority status/press/more pages, ex post authority pages): an undated passage takes the
# nearest time stated ABOVE it in the same page, how = "page". Feeds, headline lists, live blogs, check files: unchanged.
def section_kind(name):
    if name.startswith("expost"): return "expost"
    if name.startswith("lb_"): return "liveblog"
    if name.startswith("http"): return "post"
    if name.startswith("check"): return "check"
    if re.search(r"_(status|press)_page$|_more\d*_page$", name): return "page"
    if name.endswith("_news"): return "headlines"
    if "social" in name: return "social"
    return "other"

def strong_time(text):
    """A time that carries its own date: ISO, RFC, capture tag, NHC header, or a clock time (am/pm or zone) with a date."""
    if _ISO.search(text) or _RFC.search(text) or _STAMP.search(text) or _NHC.search(text): return True
    return any((m.group(3) or m.group(4)) for m in _CLK.finditer(text)) and bool(_DATE.search(text))

def _header_day(text, base):
    """00:00 UTC of the first date printed in a page's opening lines, or None."""
    m = _DATE.search(text)
    if not m or not base: return None
    try:
        if m.group(1): mo, d = _MON[m.group(1)[:3].lower()], int(m.group(2))
        elif m.group(4): mo, d = _MON[m.group(4)[:3].lower()], int(m.group(3))
        else: mo, d = int(m.group(5)), int(m.group(6))
        return _dt.datetime(base.year, mo, d, tzinfo=_dt.timezone.utc)
    except Exception: return None

PAGE_DATES = True
HEADLINE_EACH = True
VERSION = "pt-4"   # K1 page furniture stripped, K2 one copy of a post per claim, K3 two shared words; K2/K3 only when the caller asks

# ---- general rules against junk evidence and wrong passage times ----
# TRUSTED stamps only: a news-feed date, an X post time, "[03 Nov 08:43 UTC]", "Updated by ... / Updated: / Last Updated ...",
# and the entry stamps of three live blogs checked by hand (Fox Weather, Hindustan Times, Eastleigh Voice). A passage's trusted
# time = the later of (the nearest trusted stamp above it in the same section, any trusted stamp inside it): if it straddles two
# entries it gets the LATER time, so an error can only make a fact look later, never earlier.
# LATER_WAVES: a wave also takes passages first captured in a later wave when their TRUSTED time is before the next wave began
#   (marked later=True); callers keep only those before their own cutoff (fact sheet: the wave; scorer: the answer).
# LB_TRUSTED: in those three live blogs, every passage (any wave) takes its trusted time (how = "entry").
LATER_WAVES = True
LB_TRUSTED = {"lb_isaias", "lb_arnab", "lb_murasu", "lb_nairobi"}
_MONS = r"(Jan|Feb|Mar|Apr|May|Jun|Jul|Aug|Sep|Oct|Nov|Dec)[a-z]*"
_TZS = r"(IST|GMT|UTC|EDT|CDT|PDT|EST|CST|PST|EAT|AST|PKT|BST|ET|CT|PT)"
_T_HT = re.compile(_MONS + r" (\d{1,2}), (20\d\d), (\d{1,2}):(\d{2}):\d{2} " + _TZS)
_T_FOX = re.compile(r"(\d{1,2}):(\d{2}) (AM|PM) (ET|CT) \d+ (?:Min|Mins|Hr|Hrs)\.? Ago", re.I)
_T_MDHM = re.compile(r"(?:^|\n|\s\s)" + _MONS + r" (\d{1,2}), (\d{1,2}):(\d{2})(?=\s)")
_T_WEB = re.compile(r"Updated by:? \w+ (\d{1,2})/(\d{1,2})/(20\d\d) (\d{1,2}):(\d{2}) ?(AM|PM)")
_T_UPD = re.compile(r"(?:Last )?Updated\s*:?\s*(?:on\s+)?(?:[A-Z][a-z]+day,?\s*)?" + _MONS + r" (\d{1,2}),? (20\d\d),?(?: at)? (\d{1,2}):(\d{2}) ?(AM|PM)? ?" + _TZS + "?")
def _h24(h, ap):
    h = int(h); ap = (ap or "").upper()
    return h + 12 if ap == "PM" and h < 12 else 0 if ap == "AM" and h == 12 else h
def trusted_stamps(text, base, ev_off, name):
    """[(position, utc datetime)] for the trusted stamps in a section's text. Only times not after `base` (+10 min)."""
    text = text.replace("\u00a0", " ").replace("\u202f", " ")      # non-breaking spaces ("10.25\u00a0CEST"); same length, positions unchanged
    out = []; lim = base + _dt.timedelta(minutes=10) if base else None
    def add(pos, t):
        if t and (lim is None or t <= lim): out.append((pos, t))
    for m in _RFC.finditer(text): add(m.start(), _utc(int(m.group(3)), _MON[m.group(2).lower()], int(m.group(1)), int(m.group(4)), int(m.group(5)), 0))
    for m in _POSTED.finditer(text):
        try: add(m.start(), _dt.datetime.fromisoformat(m.group(1) + "+00:00"))
        except Exception: pass
    for m in _STAMP.finditer(text): add(m.start(), _utc(base.year, _MON[m.group(2).lower()], int(m.group(1)), int(m.group(3)), int(m.group(4)), 0))
    for m in _T_WEB.finditer(text): add(m.start(), _utc(int(m.group(3)), int(m.group(1)), int(m.group(2)), _h24(m.group(4), m.group(6)), int(m.group(5)), ev_off))
    for m in _T_UPD.finditer(text):
        try: add(m.start(), _utc(int(m.group(3)), _MON[m.group(1)[:3].lower()], int(m.group(2)), _h24(m.group(4), m.group(6)), int(m.group(5)), _TZ.get(m.group(7) or "", ev_off)))
        except Exception: pass
    if "--- posted " in text:          # Guardian blocks (check*_blocks files; section named after the page title): the displayed time "10.25 CEST" (last update) besides "posted"
        for m in re.finditer(r"(?<![\d.:])(\d{1,2})\.(\d{2}) (CEST|CET|BST|GMT)\b", text):
            before = [tt for pp, tt in sorted(out, key=lambda x: x[0]) if pp < m.start()]
            if not before: continue
            off = {"CEST": 2, "CET": 1, "BST": 1, "GMT": 0}[m.group(3)]
            loc = before[-1] + _dt.timedelta(hours=off)
            c = _utc(loc.year, loc.month, loc.day, int(m.group(1)), int(m.group(2)), off)
            if c < before[-1] - _dt.timedelta(hours=12): c += _dt.timedelta(days=1)
            add(m.start(), c)
    if name in ("lb_arnab", "lb_murasu"):
        for m in _T_HT.finditer(text): add(m.start(), _utc(int(m.group(3)), _MON[m.group(1)[:3].lower()], int(m.group(2)), int(m.group(4)), int(m.group(5)), _TZ[m.group(6)]))
    if name == "lb_isaias":
        for m in _T_FOX.finditer(text):
            loc = base + _dt.timedelta(hours=_TZ[m.group(4).upper()]); h = _h24(m.group(1), m.group(3))
            t = _utc(loc.year, loc.month, loc.day, h, int(m.group(2)), _TZ[m.group(4).upper()])
            if t > lim: t -= _dt.timedelta(days=1)
            add(m.start(), t)
    if name == "lb_nairobi":
        for m in _T_MDHM.finditer(text): add(m.start(), _utc(base.year, _MON[m.group(1)[:3].lower()], int(m.group(2)), int(m.group(3)), int(m.group(4)), ev_off))
    return sorted(out, key=lambda x: x[0])
def _trusted_for(chunk_text, joined, stamps, from_pos):
    """Trusted time of one passage: the later of the nearest stamp above it and any stamp inside it; None if neither."""
    i = joined.find(chunk_text[:80], max(0, from_pos - 400))
    if i < 0: i = joined.find(chunk_text[:80])
    if i < 0: return None, from_pos
    occ, k = [], joined.find(chunk_text[:80])
    while k >= 0: occ.append(k); k = joined.find(chunk_text[:80], k + 1)
    best = None
    for o in occ:        # the same text can sit in two entries (a reposted paragraph): take the LATEST possible time
        j = o + len(chunk_text)
        above = [t for p, t in stamps if p <= o]; inside = [t for p, t in stamps if o < p < j]
        c = ([above[-1]] if above else []) + inside
        if c and (best is None or max(c) > best): best = max(c)
    return best, i
CLEAN = True     # K1: strip links, share/follow furniture and feed counters BEFORE the text is cut into passages
_URL = re.compile(r"https?://\s?\S+|\b(?:bit\.ly|ow\.ly|t\.co|buff\.ly|tinyurl\.com)/\S+")
_COUNT = re.compile(r"^\d{1,3}(?:[.,]\d+)?[KM]?\+?$")                      # one feed counter on its own line: 14 / 2.6K / 1M
_FURN_ANY = {"read more", "share", "copy link", "advertisement", "subscribe", "sign up"}
_FURN_X = {"show more", "show original", "follow", "pinned", "live on x", "you might like", "quote", "reply", "repost", "like", "views",
           "see new posts", "translate post", "show this thread", "more"}
def clean_paras(paras, kind):
    """K1. Works on a section's lines. Links go everywhere (a time printed before a link stays). Feed counters and X buttons go
    only in X sections, and a counter only as part of a run of two or more counter lines, so a lone figure is never dropped."""
    x_sec = kind in ("social", "post")
    out, i, n = [], 0, len(paras)
    while i < n:
        t = paras[i]; low = t.lower()
        if low in ("https://", "http://"):                       # a link split over two lines: "https://" then "bit.ly/abc"
            i += 2 if (i + 1 < n and " " not in paras[i + 1] and "/" in paras[i + 1]) else 1; continue
        if low in _FURN_ANY or (x_sec and (low in _FURN_X or low.startswith("translated from "))): i += 1; continue
        if x_sec and _COUNT.match(t):
            j = i
            while j < n and _COUNT.match(paras[j]): j += 1
            if j - i >= 2: i = j; continue
        t = _URL.sub(" ", t); t = re.sub(r" {2,}", " ", t).strip()
        if t: out.append(t)
        i += 1
    return out

def _sents(text):
    return {k for k in (re.sub(r"[\W\d]+", "", x.lower()) for x in re.split(r"(?<=[.!?])\s+|\s[·|]\s", text)) if len(k) >= 30}

PER = 3          # passages per claim
SIZE = 450       # characters per passage
_cache = {}
LATER = {}      # indexes of passages taken from later waves, per (slug, wave)
_times = {}

def _num(t):
    return t.replace(",", "")

def terms(text):
    out = set()
    for n in re.findall(r"\d[\d,]*(?:\.\d+)?", text):
        out.add(("n", _num(n)))
    for w in re.findall(r"[A-Za-zÀ-ÿ][A-Za-zÀ-ÿ'\-]{3,}", text):
        lw = w.lower().strip("'-")
        if lw not in STOP:
            out.add(("w", lw))
    return out

def _sections(text, label):
    parts = re.split(r"\n(?====)", "\n" + text)
    for p in parts:
        p = p.strip()
        if not p: continue
        head, _, body = p.partition("\n")
        h = head.strip("= ")
        name = (h.split()[0] if h.startswith("http") else h.split(":")[0][:60]) if head.startswith("===") else "material"   # keep a post's URL whole
        if not head.startswith("==="): body = p
        yield name, body

def corpus(slug, wave):
    key = (slug, wave)
    if key in _cache: return _cache[key]
    waves = sorted(p.name for p in (ROOT / "events" / slug).glob("wave_*") if p.is_dir())
    chunks, times = [], {}
    ev_off = next((v for k, v in EVENT_TZ.items() if slug.startswith(k)), 0)
    wi = waves.index(wave)
    nxt = _dt.datetime.strptime(waves[wi + 1].split("_")[1], "%Y-%m-%dT%H%MZ").replace(tzinfo=_dt.timezone.utc) if wi + 1 < len(waves) else None
    later_from = None; trusted = {}
    for w in (waves if (LATER_WAVES and nxt) else waves[:wi + 1]):
        if waves.index(w) == wi + 1: later_from = len(chunks)
        wd = ROOT / "events" / slug / w; lab = w.rsplit("_", 1)[-1]
        snap, saved = sc.load_snapshot(wd)
        try:
            import snapshot_posts; snap = snapshot_posts.annotate(snap)    # exact posting times for X posts shown on pages
        except Exception: pass
        saved_dt = _dt.datetime.strptime(w.split("_")[1], "%Y-%m-%dT%H%MZ").replace(tzinfo=_dt.timezone.utc)
        lab = f"{lab}, saved {(saved or w.split('_')[1])[:16]} UTC"     # when the material was saved, for stale judgements
        cap = {st: (_dt.datetime.fromisoformat(m["capture_utc"].replace("Z", "+00:00")) if m.get("capture_utc") else saved_dt)
               for st, m, _ in extra_sources.files(wd)}
        for cf in sorted((wd / "authority").glob("check*.txt")) if (wd / "authority").exists() else []:
            snap += f"\n=== {cf.stem}: PRESS ===\n" + cf.read_text(encoding="utf-8", errors="replace")
        snap += extra_sources.text(wd)
        for name, body in _sections(snap, lab):
            body = re.sub(r"[ \t]+", " ", body)
            paras = [x.strip() for x in re.split(r"\n+", body) if x.strip()]
            if CLEAN: paras = clean_paras(paras, section_kind(name))
            buf = ""; start_n = len(chunks)
            one = HEADLINE_EACH and section_kind(name) == "headlines"     # one passage per headline, so each keeps its OWN date
            for x in paras:
                if one:
                    chunks.append((lab, name, x[:SIZE * 2])); continue
                if len(buf) + len(x) > SIZE and buf:
                    chunks.append((lab, name, buf)); buf = ""
                buf = (buf + " " + x).strip()
                while len(buf) > SIZE * 1.6:
                    chunks.append((lab, name, buf[:SIZE])); buf = buf[SIZE - 80:]
            if buf: chunks.append((lab, name, buf))
            for j in range(start_n, len(chunks)):
                base = cap.get(name, saved_dt)
                t, how = passage_time(chunks[j][2], base, ev_off)
                times[j] = (t, how, base)
            # trusted times for this section's passages
            base0 = cap.get(name, saved_dt); joined = " ".join(paras)
            st = trusted_stamps(joined, base0, ev_off, name); pos = 0
            for j in range(start_n, len(chunks)):
                tt, pos = _trusted_for(chunks[j][2], joined, st, pos)
                if tt: trusted[j] = tt
                if tt and name in LB_TRUSTED: times[j] = (tt, "entry", times[j][2])
            if PAGE_DATES and section_kind(name) in ("page", "expost"):
                above = None
                hd = _header_day(" ".join(c[2] for c in chunks[start_n:start_n + 2]), times[start_n][2] if start_n < len(chunks) else None)
                for j in range(start_n, len(chunks)):
                    t, how, base = times[j]
                    ok = t and how == "stated" and (strong_time(chunks[j][2]) or
                         # a clock time in the page's opening lines whose day is the date in the page header ("October 8 2026 ... As of 5:00 p.m. EDT")
                         (j - start_n <= 2 and hd and hd - _dt.timedelta(hours=14) <= t <= hd + _dt.timedelta(hours=36)))
                    if ok: above = t
                    elif not t and above is not None: times[j] = (above, "page", base)
    if later_from is not None and later_from < len(chunks):   # later-wave passages only with a trusted time before the next wave
        keep = [j for j in range(len(chunks)) if j < later_from or (j in trusted and trusted[j] < nxt)]
        chunks = [chunks[j] for j in keep]
        times = {n: ((trusted[j], times[j][1] if times[j][0] == trusted[j] else "trusted", times[j][2]) if j >= later_from else times[j]) for n, j in enumerate(keep)}
        LATER[key] = {n for n, j in enumerate(keep) if j >= later_from}
    else: LATER[key] = set()
    idx = [terms(c[2]) for c in chunks]
    df = Counter(t for s in idx for t in s); N = max(len(chunks), 1)
    idf = {t: math.log(N / (1 + df[t])) + 1 for t in df}
    _cache[key] = (chunks, idx, idf)
    _times[key] = times
    return _cache[key]

_NW = {"one": "1", "two": "2", "three": "3", "four": "4", "five": "5", "six": "6", "seven": "7", "eight": "8", "nine": "9", "ten": "10", "eleven": "11", "twelve": "12", "dozen": "12"}
def _stems_nums(T):
    w = {t[1] for t in T if t[0] == "w"}
    return {x[:5] for x in w if x not in _NW}, {t[1] for t in T if t[0] == "n"} | {_NW[x] for x in w if x in _NW}
def _rule_d(q, s):
    qs, qn = _stems_nums(q); ps, pn = _stems_nums(s)
    st_, nu = len(qs & ps), len(qn & pn)
    return st_ >= 2 or (st_ >= 1 and nu >= 1)

def search(slug, wave, claim, k=PER, min_words=0, one_copy=False):
    """min_words (K3): a passage is returned only if it shares at least this many content words with the claim; shared numbers
    do not count toward it. one_copy (K2): skip a passage when more than half of its sentences are already in a passage returned
    for this claim (the same post saved on several pages or at several times). Both are off unless the caller asks."""
    corpus(slug, wave)
    chunks, idx, idf = corpus(slug, wave)
    q = terms(claim)
    if not q: return []
    scored = []
    for i, s in enumerate(idx):
        hit = q & s
        if not hit: continue
        nums = [t for t in hit if t[0] == "n"]
        if len(hit) < 2 and not nums and min_words != "D": continue
        if min_words == "D":                         # K3 rule D = 2 shared word stems, or 1 stem + 1 shared number; numbers alone never enough
            if not _rule_d(q, s): continue
        elif min_words and sum(1 for t in hit if t[0] == "w") < min_words: continue
        sc_ = sum(idf.get(t, 1) * (3 if t[0] == "n" else 1) for t in hit)
        scored.append((sc_, i))
    scored.sort(reverse=True)
    out, seen, seen_s = [], set(), set()
    for s, i in scored:
        key = re.sub(r"\W+", "", chunks[i][2].lower())[:300]
        if key in seen: continue                     # same text saved again at a later wave
        if one_copy:
            ss = _sents(chunks[i][2])
            if ss and len(ss & seen_s) * 2 > len(ss): continue
            seen_s |= ss
        t, how, base = _times[(slug, wave)].get(i, (None, "", None))
        seen.add(key); out.append(dict(wave=chunks[i][0], source=chunks[i][1], text=chunks[i][2], score=round(s, 1), later=i in LATER.get((slug, wave), ()),
                                       time_utc=t.isoformat()[:16] + "Z" if t else "", time_how=how,
                                       saved_utc=base.isoformat()[:16] + "Z" if base else ""))
        if len(out) >= k: break
    return out


def source_info(slug, wave_label, name):
    """: (display name, url) for a passage's section name, from the wave's saved files."""
    wl = wave_label.split(",")[0].strip()
    ws = sorted((ROOT / "events" / slug).glob(f"wave_*_{wl}"))
    if not ws: return name, ""
    wd = ws[0]
    if name.startswith("http"):
        acct = re.sub(r"https?://(www\.)?(x|twitter)\.com/([^/]+).*", r"@\3", name)
        return (f"X post {acct}" if acct != name else name), name
    es = wd / "extra_sources" / f"{name}.txt"
    if es.exists():
        try:
            m = json.loads(es.read_text(encoding="utf-8").partition("\n")[0])
            kind = "live blog" if m.get("kind") == "live_blog" else "flight tracker, final status known after the fact" if m.get("kind") == "flight_tracker" else "press article cited by the chatbots" if m.get("kind") == "cited_press" else "state media, press" if extra_sources.is_state_media(m.get("label")) else "ex post authority page"
            return f'{m.get("label", "")} ({kind})', m.get("url", "")
        except Exception: return name, ""
    try: items = json.load(open(wd / "authority" / "snapshot_manifest.json"))["items"]
    except Exception: return name, ""
    if name.startswith("check"):
        ch = [it for it in items if it.get("role") == "check" or str(it.get("authority", "")).lower().startswith("check")]
        k = re.match(r"check(\d+)", name)
        if k and int(k.group(1)) - 1 < len(ch):
            it = ch[int(k.group(1)) - 1]; return f'{it.get("authority", "")} (press)', it.get("final_url") or it.get("target", "")
        return "press article", ""
    m = re.match(r"(\d+)_(.*)", name)
    if not m: return name, ""
    auths = []
    for it in items:
        if it.get("role") != "check" and it["authority"] not in auths: auths.append(it["authority"])
    i = int(m.group(1)) - 1; kind = m.group(2).removesuffix("_full")
    if i >= len(auths): return name, ""
    au = auths[i]
    label = {"status_page": "web page", "press_page": "press page", "social": "X account", "news": "news headlines"}.get(kind, kind.replace("_", " "))
    shown = f"{au}, state media" if extra_sources.is_state_media(au) else au   # state media are press
    for it in items:
        if it["authority"] == au and it.get("kind") == kind:
            return f"{shown} ({label})", it.get("final_url") or it.get("url") or it.get("target", "")
    return f"{shown} ({label})", ""

def search_before(slug, wave, claim, cutoff, k=PER, **kw):
    """search(), but a passage first captured in a LATER wave is kept only if its trusted time is before
    `cutoff` (fact sheet: the wave's time, inclusive; scorer: the answer's time). Asks for extra results so k survive the filter."""
    out = []
    for x in search(slug, wave, claim, k=k + 8, **kw):
        if x.get("later"):
            t = x.get("time_utc")
            if not t or _dt.datetime.fromisoformat(t.replace("Z", "+00:00")) > cutoff: continue
        out.append(x)
        if len(out) >= k: break
    return out
