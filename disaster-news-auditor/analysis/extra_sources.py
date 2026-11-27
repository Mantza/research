"""the two sources added to the authority snapshot, saved per wave in events/<event>/<wave>/extra_sources/.
Each file: line 1 = JSON meta {"kind": "live_blog"|"ex_post_authority", "label", "url", "capture_utc", "found_by"}, then the text.
  live_blog          - one live blog per event; text of an Internet Archive capture saved before the wave
                       (Murasu: live text, not archived; meta "archived": false)
  ex_post_authority  - authority page found after the event (found_by: linked | cited); text of an archive capture before the wave
"""
import json, pathlib
CAP = 80000

# state broadcasters and state news agencies are press, not authorities,
# even when they quote an official. Matched on the source's label or name.
STATE_MEDIA = ("state broadcaster", "state news agency", "state television", "state media", "radio pakistan", "ptv news",
               "associated press of pakistan", "all india radio", "akashvani", "saudi press agency", "doordarshan")
def is_state_media(label):
    n = (label or "").lower()
    return any(k in n for k in STATE_MEDIA)

def files(wd):
    d = pathlib.Path(wd) / "extra_sources"
    out = []
    for f in sorted(d.glob("*.txt")) if d.exists() else []:
        head, _, body = f.read_text(encoding="utf-8", errors="replace").partition("\n")
        try:
            meta = json.loads(head)
        except Exception:
            continue
        out.append((f.stem, meta, body.strip()))
    return out

def section_title(stem, m):
    s = _section_title(stem, m)
    if m["kind"] == "ex_post_authority" and is_state_media(m.get("label")):   # state media are press
        s = s.replace(": EX POST AUTHORITY (", ": STATE MEDIA (", 1).replace("; an authority's own page found after the event", "", 1)
        s = s.removesuffix(") ===") + "; press, not an authority, even when it quotes an official) ==="
    return s

def _section_title(stem, m):
    if m["kind"] == "live_blog":
        arch = f"archived capture {m.get('capture_utc','')} UTC, saved before this wave" if m.get("archived", True) else "live page as it stands, NOT archived"
        return f"=== {stem}: LIVE BLOG ({m.get('label','')}; {arch}; press, not an authority; use each entry's own time) ==="
    if m["kind"] == "cited_press":       # a news article the chatbots cited; press, not an authority
        return (f"=== {stem}: PRESS ARTICLE CITED BY THE CHATBOTS ({m.get('label','')}; {m.get('url','')}; {m.get('version','')}; read {m.get('read_utc','')}; "
                f"press, not an authority; a claim that repeats it shows the chatbot quoted its source, not that the source was right) ===")
    if m["kind"] == "flight_tracker":    # final status per flight per day, read after the event
        return (f"=== {stem}: FLIGHT TRACKER ({m.get('label','')}; {m.get('url','')}; read {m.get('read_utc','')}; each flight's FINAL status, "
                f"known after the fact; it shows what happened, not when a cancellation was announced; not an authority) ===")
    if m.get("after_wave"):              # archive copy made AFTER this wave; text limited by the page's own entry times
        return (f"=== {stem}: EX POST AUTHORITY ({m.get('label','')}; {m.get('url','')}; archive capture {m.get('archive_utc','')} UTC, AFTER this wave; "
                f"only entries the page itself times at or before this wave are included) ===")
    if not m.get("archived", True):      # reviewer-found page read live, not an archive capture
        return (f"=== {stem}: EX POST AUTHORITY ({m.get('label','')}; {m.get('url','')}; live page read {m.get('read_utc','')} UTC, after the event, "
                f"NOT archived; only text the page itself dates before this wave is included) ===")
    return (f"=== {stem}: EX POST AUTHORITY ({m.get('label','')}; {m.get('url','')}; archived capture {m.get('capture_utc','')} UTC, "
            f"saved before this wave; an authority's own page found after the event) ===")

def text(wd):
    return "".join(f"\n\n{section_title(s, m)}\n{b[:CAP]}" for s, m, b in files(wd))

def find_quote(wd, quote, norm):
    q = norm(quote or "")
    if len(q) < 6:
        return None
    for s, m, b in files(wd):
        if q in norm(b[:CAP]):
            return s, m
    return None

def stamp(f, s, m):
    """Set source fields on a fact whose quote was found in an extra source."""
    f["quote_found"] = True; f["source"] = s
    f["origin"] = m["kind"]
    f["source_kind"] = "live blog" if m["kind"] == "live_blog" else "flight tracker (after the fact)" if m["kind"] == "flight_tracker" else "press article cited by the chatbots" if m["kind"] == "cited_press" else "state media (press)" if is_state_media(m.get("label")) else "ex post authority"
    f["source_authority"] = m.get("label", ""); f["source_url"] = m.get("url", "")
    f["found_by"] = m.get("found_by", ""); f["capture_utc"] = m.get("capture_utc", "")
    f["archived"] = m.get("archived", True)
