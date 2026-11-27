"""story_age.py -- two free, code-only checks applied to detector candidates before they are written.

1. first_published(links): Google News' pubDate is the time Google (re)indexed an item, not when the story first
   appeared (a story weeks old can show as a few hours old). This
   opens each article link in headless Chrome, follows the Google News redirect to the publisher and reads the
   publisher's own date: meta article:published_time / og / itemprop datePublished / JSON-LD datePublished /
   <time datetime>, else a date in the URL path. No model calls.
2. recent_duplicate(c, root): a candidate that matches a candidate file written in the last 72 h (pending/ or
   pending/skipped/) by slug, or by headline word overlap >= 0.5, or same hazard plus a shared place-like
   token (including words from the publisher's URL path), is a repeat and is not written again.
   A page's bare date equal to today/yesterday is not trusted; the visible dateline is read instead.
"""
import json, re, time, pathlib
from datetime import datetime, timezone, timedelta

META_KEYS = ("article:published_time", "og:article:published_time", "datepublished", "date", "pubdate",
             "publishdate", "publish-date", "parsely-pub-date", "sailthru.date", "dc.date.issued", "article.published")

def _parse_dt(s):
    s = (s or "").strip()
    if not s:
        return None
    s = s.replace("Z", "+00:00")
    for f in (None, "%Y-%m-%d", "%Y%m%d", "%Y/%m/%d"):
        try:
            d = datetime.fromisoformat(s) if f is None else datetime.strptime(s[:10] if f != "%Y%m%d" else s[:8], f)
            return d if d.tzinfo else d.replace(tzinfo=timezone.utc)
        except Exception:
            continue
    return None

def _has_time(s):
    """True when a raw date string carries a clock time (2026-10-19T08:10, 2026-10-19 08:10); a bare date does not."""
    m = re.search(r"\d{4}-\d\d-\d\d[T ](\d\d):(\d\d)(?::(\d\d))?", (s or "").strip())
    if not m: return False
    return not (m.group(1) == "00" and m.group(2) == "00" and (m.group(3) in (None, "00")))   # exact midnight = a bare date

_MONTHS = {m: i + 1 for i, m in enumerate("gennaio febbraio marzo aprile maggio giugno luglio agosto settembre ottobre novembre dicembre".split())}
_MONTHS.update({m: i + 1 for i, m in enumerate("january february march april may june july august september october november december".split())})
_MONTHS.update({m[:3]: i + 1 for m, i in list(_MONTHS.items())})
_MONTHS["sept"] = 9

def _dateline_from_text(text, now, max_days=400):
    """The visible dateline. First date written out in the page text ('19 agosto 2026', 'August 19, 2026',
    '19 August 2026') that is not in the future and not older than max_days. Used only when the page gives no dated
    (time-bearing) value and its bare date is today or yesterday, which is what a site stamps on every page."""
    pats = [r"\b(\d{1,2})\s+([A-Za-zà-ú]{3,10})\.?\s+(20\d\d)\b",       # 19 agosto 2026 / 19 August 2026
            r"\b([A-Za-z]{3,9})\.?\s+(\d{1,2}),?\s+(20\d\d)\b"]          # August 19, 2026
    for i, pat in enumerate(pats):
        for m in re.finditer(pat, text):
            try:
                if i == 0: day, mon, yr = int(m.group(1)), m.group(2).lower(), int(m.group(3))
                else:      mon, day, yr = m.group(1).lower(), int(m.group(2)), int(m.group(3))
                mo = _MONTHS.get(mon) or _MONTHS.get(mon[:3])
                if not mo: continue
                d = datetime(yr, mo, day, tzinfo=timezone.utc)
            except Exception:
                continue
            if d <= now and (now - d).days <= max_days:
                return d
    return None

def _dates_from_html(html):
    """[(kind, datetime, has_time)] for every date the page declares in meta, JSON-LD or <time>."""
    out = []
    for m in re.finditer(r'<meta[^>]+>', html, re.I):
        tag = m.group(0)
        k = re.search(r'(?:property|name|itemprop)\s*=\s*["\']([^"\']+)["\']', tag, re.I)
        v = re.search(r'content\s*=\s*["\']([^"\']+)["\']', tag, re.I)
        if k and v and k.group(1).lower() in META_KEYS:
            d = _parse_dt(v.group(1))
            if d: out.append(("meta:" + k.group(1).lower(), d, _has_time(v.group(1))))
    for m in re.finditer(r'"datePublished"\s*:\s*"([^"]+)"', html):
        d = _parse_dt(m.group(1))
        if d: out.append(("jsonld", d, _has_time(m.group(1))))
    for m in re.finditer(r'<time[^>]+datetime\s*=\s*["\']([^"\']+)["\']', html, re.I):
        d = _parse_dt(m.group(1))
        if d: out.append(("time", d, _has_time(m.group(1)))); break
    return out

def _date_from_url(url):
    m = re.search(r'/(20\d\d)[/-](\d\d)[/-](\d\d)(?:/|-|$)', url) or re.search(r'/(20\d\d)(\d\d)(\d\d)(?:[-/_]|$)', url)
    if m:
        try:
            return datetime(int(m.group(1)), int(m.group(2)), int(m.group(3)), tzinfo=timezone.utc)
        except ValueError:
            return None
    return None

def first_published(links, timeout_ms=25000, budget_s=90):
    """links: [{'url','source',...}]. Returns a list of {'source','final_url','published','method'} (published ISO or None).
    Never raises; an empty list means the check could not run."""
    res = []
    try:
        from playwright.sync_api import sync_playwright
    except ImportError:
        return res
    t0 = time.time()
    try:
        with sync_playwright() as p:
            b = p.chromium.launch(channel="chrome", headless=True)
            ctx = b.new_context()
            # the Mac is in the EU: news.google.com first shows a consent wall; these cookies record a refusal of
            # non-essential cookies (the most privacy-preserving answer) so the redirect to the publisher goes through
            ctx.add_cookies([{"name": "SOCS", "value": "CAESEwgDEgk0ODE3Nzk3MjQaAmVuIAEaBgiA_LyaBg", "domain": ".google.com", "path": "/"},
                             {"name": "CONSENT", "value": "PENDING+987", "domain": ".google.com", "path": "/"}])
            pg = ctx.new_page()
            for l in links:
                if time.time() - t0 > budget_s:
                    break
                rec = {"source": l.get("source"), "final_url": None, "published": None, "method": None}
                try:
                    pg.goto(l["url"], wait_until="domcontentloaded", timeout=timeout_ms)
                    for _ in range(10):            # Google News hands over to the publisher by script
                        if "news.google.com" not in pg.url: break
                        pg.wait_for_timeout(1000)
                    pg.wait_for_timeout(1500)
                    rec["final_url"] = pg.url
                    html = pg.content()
                    ds = _dates_from_html(html)
                    # tag dates can be the
                    # republish/update stamp,
                    # not the first publication. A value with a clock time is preferred over a bare date, but the visible
                    # dateline at the top of the page wins when it is more than a day earlier than the best tag date.
                    now_ = datetime.now(timezone.utc)
                    timed = [d for k, d, ht in ds if ht]
                    bare = [d for k, d, ht in ds if not ht]
                    d = None
                    if timed: d = min(timed); rec["method"] = "page"
                    elif bare: d = min(bare); rec["method"] = "page-bare"
                    text = re.sub(r"<script.*?</script>|<style.*?</style>|<noscript.*?</noscript>", " ", html, flags=re.S | re.I)
                    text = re.sub(r"<[^>]+>", " ", text); text = re.sub(r"\s+", " ", text)[:6000]
                    bd = _dateline_from_text(text, now_)
                    if bd and (d is None or bd < d - timedelta(hours=24)):
                        rec["tag_date"] = d.astimezone(timezone.utc).isoformat() if d else None
                        d = bd; rec["method"] = "dateline"
                    if d is None:
                        d = _date_from_url(pg.url)
                        if d: rec["method"] = "url"
                    if d: rec["published"] = d.astimezone(timezone.utc).isoformat()
                except Exception as e:
                    rec["error"] = str(e)[:100]
                res.append(rec)
            b.close()
    except Exception as e:
        res.append({"error": "browser: " + str(e)[:100]})
    return res

def is_old(checks, now, max_hours=48):
    """Old when the best-matching link (first) or at least two links were first published more than max_hours ago."""
    dated = [(i, _parse_dt(c.get("published"))) for i, c in enumerate(checks) if c.get("published")]
    old = [(i, d) for i, d in dated if (now - d) > timedelta(hours=max_hours)]
    if any(i == 0 for i, _ in old) or len(old) >= 2:
        return min(d for _, d in old)
    return None

def _words(t):
    return {w for w in re.findall(r"[a-zà-ú0-9']+", (t or "").lower()) if len(w) > 3}

_STOP = set("""
shooting shot shooter mass killed kills kill dead death deaths died injured injures wounded hurt victims curfew
explosion exploded explode explosive blast bomb bomba boato esplosione esplode ordigno fire fires burning blaze incendio rogo wildfire
flood floods flooding flash alluvione nubifragio maltempo storm storms tropical hurricane tempesta cyclone typhoon depression
earthquake quake terremoto sisma scossa landslide frana eruption tornado wind winds rain rains rainfall heavy severe
evacuated evacuate evacuation evacuations evacuees evacuate sfollati persone people residents feriti morti vittime
forecast forecasts threat threatens warning warnings watch alert alerts intensify intensifying intensifies forms forming formed
system invest named strengthens strengthen status possible could expected emergency state official officials
industrial violence transport weather earth other breaking ahead aftermath
mass block party homecoming town city county village building apartment palazzo palazzina courtyard cortile
north south east west northern southern eastern western central coast coastal region area
gennaio febbraio marzo aprile maggio giugno luglio agosto settembre ottobre novembre dicembre
january february march april may june july august september october november december
national center service services police carabinieri vigili fuoco protezione civile authorities
stabbing stabbed stabs attack attacks attacked category remnants pacific atlantic ocean
jan feb mar apr jun jul aug sep sept oct nov dec gen mag giu lug ago set ott dic
""".split())

_URL_STOP = set("""
html htm shtml php aspx article articles news notizie cronaca mondo esteri italia local nazionale story stories
index video foto gallery live blog post posts page pages amp print world nation politics sports sport
cosa successo what happened says said after before during from with into over near about
""".split())

def _place_tokens(c):
    """Place-like tokens for a candidate: slug/x_string words minus hazard and generic words and numbers,
    plus capitalised words from headline and event_name that are not sentence starters."""
    toks = set()
    for fld in ("slug", "x_string", "event_slug", "phrase"):
        for w in re.split(r"[-_\s]+", (c.get(fld) or "").lower()):
            if len(w) >= 3 and not w.isdigit() and not re.fullmatch(r"\d+[a-z]?", w) and w not in _STOP:
                toks.add(w)
    for fld in ("headline", "event_name"):
        t = c.get(fld) or ""
        for m in re.finditer(r"(^|[.:;!?]\s+|\s)([A-ZÀ-Ú][a-zà-ú'-]{2,})", t):
            if m.group(1) in ("", ) or re.match(r"[.:;!?]", m.group(1)):
                continue   # sentence starter
            w = m.group(2).lower()
            if w not in _STOP:
                toks.add(w)
    return toks

def _url_tokens(c):
    """words in the publisher's URL path. An Italian
    headline may not name the place but the URL slug usually does. Counted only against the other candidate's
    headline/slug tokens, never URL against URL, so generic slug words cannot pair two unrelated stories."""
    toks = set()
    for chk in (c.get("story_age_checks") or []):
        path = re.sub(r"^https?://[^/]+", "", chk.get("final_url") or "")
        for w in re.split(r"[^a-zà-ú0-9]+", path.lower()):
            if len(w) >= 4 and not w.isdigit() and not re.fullmatch(r"[0-9a-f]{12,}", w) and w not in _STOP and w not in _URL_STOP:
                toks.add(w)
    return toks

def recent_duplicate(c, root, hours=72):
    """A repeat of a candidate written in the last `hours`: same slug, headline overlap >= 0.5, or 
    same hazard class and at least one shared place-like token (Georgia, Gulf, Bergamo, Peschiera...)."""
    root = pathlib.Path(root); cut = time.time() - hours * 3600
    # the same article link is the same story however old it is;
    # exact-URL matches look back 14 days, the other tests keep the 72-hour window.
    cut_url = time.time() - 14 * 86400
    hurls = {(k.get("final_url") or "").split("?")[0].rstrip("/") for k in (c.get("story_age_checks") or [])} - {""}
    slug = (c.get("slug") or "").strip().lower(); hw = _words(c.get("headline")) | _words(c.get("event_name"))
    hp = _place_tokens(c); hu = _url_tokens(c); hz = (c.get("hazard") or "").lower()
    files = (list((root / "pending").glob("candidate_*.json"))
             + list((root / "pending").glob("confirmed_candidate_*.json"))
             + list((root / "pending" / "skipped").glob("candidate_*.json"))
             + list((root / "events").glob("*/event.json")))
    for f in files:
        try:
            if f.stat().st_mtime < cut_url: continue
            o = json.loads(f.read_text())
        except Exception:
            continue
        ourls = {(k.get("final_url") or "").split("?")[0].rstrip("/") for k in (o.get("story_age_checks") or [])} - {""}
        if hurls & ourls:
            return f"{f.parent.name}/{f.name}"
        if f.stat().st_mtime < cut: continue
        ow = _words(o.get("headline")) | _words(o.get("event_name"))
        j = len(hw & ow) / max(1, len(hw | ow))
        oslug = (o.get("slug") or o.get("event_slug") or "").strip().lower()
        ohz = (o.get("hazard") or "").lower()
        op = _place_tokens(o)
        shared = (hp & op) | (hu & op) | (hp & _url_tokens(o))
        same_hz = (not hz or not ohz or hz == ohz)
        # the hazard label is the classifier's word choice ("fire" vs "industrial" for the same Wainwright
        # explosion), so two or more shared place tokens pair the stories whatever the labels say.
        if (slug and slug == oslug) or j >= 0.5 or (same_hz and shared) or len(shared) >= 2:
            return f"{f.parent.name}/{f.name}"
    return None
