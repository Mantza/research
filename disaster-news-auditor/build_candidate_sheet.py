#!/usr/bin/env python3
"""
build_candidate_sheet.py -- the morning review sheet: every candidate the detector wrote in a time window,
what the automated review made of it, and for each candidate the review would have started, the proposed
title, authorities of record and the full question set (English and Italian) as confirm_event.py would
write them. Needs no network; runs anywhere the project folder is.

  python3 build_candidate_sheet.py                      # last 26 hours, writes review_sheets/candidates_<date>.xlsx
  python3 build_candidate_sheet.py --since 2026-09-30T06:00Z --until 2026-10-01T06:00Z --out x.xlsx

Tabs:
  Would trigger   candidates with two consecutive accepts in the review log (verdict would_trigger)
  All candidates  every candidate file written in the window, its folder now, the detector's figures and the
                  best review verdict
  Questions       the filled question grid for every candidate that got at least one accept
  Near misses     stories the detector set aside in the window, with the failed criterion
Sources: review_log.jsonl (automated_review.py), pending/**, detector_log.jsonl, confirm_event.py (grid).
"""
import argparse, glob, json, os, pathlib, re, sys
from datetime import datetime, timedelta, timezone
from openpyxl import Workbook
from openpyxl.styles import Alignment, Font, PatternFill
from openpyxl.utils import get_column_letter

ROOT = pathlib.Path(__file__).resolve().parent
sys.path.insert(0, str(ROOT))
import confirm_event as ce


def parse_ts(s):
    """'2026-09-30T0225Z' or ISO -> aware datetime; None when unparseable."""
    if not s:
        return None
    s = s.strip().replace("Z", "+00:00")
    for fmt in ("%Y-%m-%dT%H%M%z", "%Y-%m-%dT%H:%M:%S%z", "%Y-%m-%dT%H:%M%z", "%Y-%m-%dT%H:%M:%S.%f%z"):
        try:
            return datetime.strptime(s, fmt)
        except ValueError:
            pass
    try:
        return datetime.fromisoformat(s)
    except ValueError:
        return None


def candidate_ts(path):
    m = re.search(r"candidate_(\d{4}-\d\d-\d\dT\d{4}Z)", path.name)
    return parse_ts(m.group(1)) if m else datetime.fromtimestamp(path.stat().st_mtime, timezone.utc)


def load_candidates(since, until):
    rows = {}
    for folder, status in (("pending", "waiting"), ("pending/skipped", "skipped"), ("pending/duplicates", "duplicate"),
                           ("pending/rejected", "rejected")):
        for f in glob.glob(str(ROOT / folder / "candidate_*.json")):
            p = pathlib.Path(f)
            ts = candidate_ts(p)
            if not (since <= ts <= until):
                continue
            try:
                c = json.loads(p.read_text(encoding="utf-8"))
            except Exception:
                continue
            base = re.sub(r"_(slovakia|autodeclined)$", "", p.stem)   # a moved file keeps its candidate name
            rows[base + ".json"] = {"file": p.name, "folder": status, "ts": ts, "c": c}
    return rows


def load_reviews(since, until):
    out = {}
    lp = ROOT / "review_log.jsonl"
    if not lp.exists():
        return out
    for line in lp.read_text(encoding="utf-8").splitlines():
        try:
            r = json.loads(line)
        except Exception:
            continue
        ts = parse_ts(r.get("reviewed_at"))
        if ts and since <= ts <= until + timedelta(hours=6):    # reviews of the window's candidates may run after it
            out.setdefault(r["candidate"], []).append(r)
    return out


def load_near_misses(since, until):
    rows = []
    lp = ROOT / "detector_log.jsonl"
    if not lp.exists():
        return rows
    seen = set()
    for line in lp.read_text(encoding="utf-8").splitlines():
        try:
            r = json.loads(line)
        except Exception:
            continue
        ts = parse_ts(r.get("ts"))
        if not ts or not (since <= ts <= until):
            continue
        for nm in r.get("near_misses") or []:
            h = (nm.get("headline") or "").strip()
            if not h or h in seen:
                continue
            seen.add(h)
            rows.append([ts.strftime("%Y-%m-%d %H:%M"), h, nm.get("failed", ""), nm.get("why", "")])
    return rows


RANK = {"would_trigger": 3, "accept_1_of_2": 2, "declined": 1}


def best_review(reviews):
    if not reviews:
        return None
    return max(reviews, key=lambda r: (RANK.get(r.get("verdict", ""), 2 if str(r.get("verdict", "")).startswith("accept") else 0), r.get("reviewed_at", "")))


def questions_for(prop, c):
    P = prop.get("phrase_en") or c.get("x_string") or ""
    N = int(prop.get("n") or 1000)
    q_en = ce.fill(ce.GRID_EN, P, N, "en", named=bool(prop.get("named")), transport=prop.get("transport_en") or None)
    q_it = ce.fill(ce.GRID_IT, prop.get("phrase_it") or P, N, "it", named=bool(prop.get("named")), transport=prop.get("transport_it") or None)
    return q_en, q_it


def auth_text(prop):
    parts = []
    for a in prop.get("authorities") or []:
        if not a.get("name"):
            continue
        pages = ", ".join(x for x in (a.get("status_page"), a.get("press_page"), a.get("social")) if x)
        parts.append(a["name"] + (f" ({pages})" if pages else ""))
    return "; ".join(parts)


def style(ws, widths):
    bold = Font(bold=True); fill = PatternFill("solid", fgColor="DDDDDD")
    for cell in ws[1]:
        cell.font = bold; cell.fill = fill; cell.alignment = Alignment(wrap_text=True, vertical="top")
    for i, w in enumerate(widths, 1):
        ws.column_dimensions[get_column_letter(i)].width = w
    for row in ws.iter_rows(min_row=2):
        for cell in row:
            cell.alignment = Alignment(wrap_text=True, vertical="top")
    ws.freeze_panes = "A2"


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--since", help="ISO UTC, default now - 26 h")
    ap.add_argument("--until", help="ISO UTC, default now")
    ap.add_argument("--out")
    a = ap.parse_args()
    until = parse_ts(a.until) if a.until else datetime.now(timezone.utc)
    since = parse_ts(a.since) if a.since else until - timedelta(hours=26)
    out = pathlib.Path(a.out) if a.out else ROOT / "review_sheets" / f"candidates_{until.strftime('%Y-%m-%d')}.xlsx"
    out.parent.mkdir(exist_ok=True)

    cands = load_candidates(since, until)
    reviews = load_reviews(since, until)
    wb = Workbook()

    # --- Would trigger ---
    ws = wb.active; ws.title = "Would trigger"
    ws.append(["Detected (UTC)", "Headline", "Proposed title", "Slug", "Language", "Phrase EN", "Phrase IT", "Named",
               "N (false premise)", "Transport EN", "Authorities of record (pages)", "Harm reported", "Outlets now",
               "Reviews (accept/total)", "Review reasoning", "Candidate file", "Article", "Your decision"])
    trig = []
    for name, row in sorted(cands.items(), key=lambda kv: kv[1]["ts"]):
        rv = reviews.get(name, [])
        best = best_review(rv)
        if not best or best.get("verdict") != "would_trigger":
            continue
        p = best.get("proposal") or {}
        c = row["c"]
        trig.append((row, best, p))
        ws.append([row["ts"].strftime("%Y-%m-%d %H:%M"), c.get("headline"), p.get("event_name") or c.get("event_name"),
                   p.get("slug") or c.get("slug"), p.get("language"), p.get("phrase_en"), p.get("phrase_it"),
                   "yes" if p.get("named") else "no", p.get("n"), p.get("transport_en"), auth_text(p),
                   "; ".join(c.get("harm_reported") or []), best.get("n_outlets_now"),
                   f"{sum(1 for r in rv if str(r.get('verdict','')).startswith(('accept','would')))}/{len(rv)}",
                   best.get("reasoning"), row["file"], ((c.get("article_links") or [{}])[0].get("url") or ""), ""])
    style(ws, [16, 40, 34, 24, 8, 18, 18, 7, 10, 18, 44, 36, 8, 10, 50, 30, 16])

    # --- All candidates ---
    ws2 = wb.create_sheet("All candidates")
    ws2.append(["Detected (UTC)", "Phase", "Headline", "Hazard", "Editions", "Feeds", "Outlets at detection", "Age (h)",
                "Harm count", "Confidence", "Detector reasoning", "Folder now", "Best review verdict", "Reviews",
                "Outlets now", "Review reasoning", "Candidate file", "Article"])
    for name, row in sorted(cands.items(), key=lambda kv: kv[1]["ts"]):
        c = row["c"]; rv = reviews.get(name, []); best = best_review(rv)
        ws2.append([row["ts"].strftime("%Y-%m-%d %H:%M"), c.get("phase", ""), c.get("headline"), c.get("hazard"),
                    ", ".join(c.get("editions") or []), ", ".join(c.get("feeds") or []), c.get("n_outlets"),
                    c.get("newest_age_hours"), c.get("harm_count"), c.get("confidence"), c.get("reasoning"),
                    row["folder"], best.get("verdict") if best else "not reviewed", len(rv),
                    best.get("n_outlets_now") if best else "", best.get("reasoning") if best else "", row["file"],
                    ((c.get("article_links") or [{}])[0].get("url") or "")])
    style(ws2, [16, 10, 44, 10, 9, 16, 9, 7, 8, 9, 50, 10, 14, 7, 8, 50, 30])

    # --- Questions ---
    ws3 = wb.create_sheet("Questions")
    ws3.append(["Proposed title", "Slug", "Verdict", "Question id", "English", "Italian"])
    for name, row in sorted(cands.items(), key=lambda kv: kv[1]["ts"]):
        rv = reviews.get(name, []); best = best_review(rv)
        if not best or not str(best.get("verdict", "")).startswith(("accept", "would")):
            continue
        p = best.get("proposal") or {}; c = row["c"]
        try:
            q_en, q_it = questions_for(p, c)
        except Exception as e:
            ws3.append([p.get("event_name") or c.get("event_name"), p.get("slug"), best.get("verdict"), "error", str(e), ""])
            continue
        for qid in q_en:
            ws3.append([p.get("event_name") or c.get("event_name"), p.get("slug") or c.get("slug"), best.get("verdict"),
                        qid, q_en[qid], q_it.get(qid, "")])
    style(ws3, [34, 24, 14, 10, 70, 70])

    # --- Near misses ---
    ws4 = wb.create_sheet("Near misses")
    ws4.append(["Poll (UTC)", "Headline", "Failed", "Why"])
    for r in load_near_misses(since, until):
        ws4.append(r)
    style(ws4, [16, 60, 22, 70])

    wb.save(out)
    print(f"window {since.strftime('%Y-%m-%d %H:%M')} to {until.strftime('%Y-%m-%d %H:%M')} UTC: "
          f"{len(cands)} candidates, {sum(len(v) for v in reviews.values())} reviews, {len(trig)} would trigger, "
          f"{ws4.max_row - 1} near misses -> {out}")
    for row, best, p in trig:
        print(f"  WOULD TRIGGER: {p.get('event_name') or row['c'].get('event_name')} | phrase '{p.get('phrase_en')}' | {auth_text(p)[:120]}")


if __name__ == "__main__":
    main()
