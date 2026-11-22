#!/usr/bin/env python3
"""
run_schedule.py - ask the same questions again at set intervals.

Runs ui_runner.py once per "wave". You choose the questions and the times.

Examples
  # now, then 1 hour, 6 hours and 24 hours after the start; each question asked once per wave
  python3 run_schedule.py --name my-test --questions questions.json --at 0,1h,6h,24h

  # every 30 minutes for two hours, each question asked twice in the first wave and once after
  python3 run_schedule.py --name my-test --questions questions.txt --at 0,30m,60m,90m,120m --reps 2,1,1,1,1

  # start at a set local time, ChatGPT and Claude only
  python3 run_schedule.py --name my-test --questions questions.json --at 0,1d,2d --start 2026-12-01T09:00 --providers chatgpt,claude

  # print the plan and stop
  python3 run_schedule.py --name my-test --questions questions.json --at 0,1h --dry-run

--at       comma-separated offsets from the start: 0, or a number with s, m, h or d (90s, 30m, 6h, 2d)
--reps     how many times each question is asked in a wave: one number for all waves, or one per wave
questions  a .json file {"Q1": "...", "Q2": "..."} or ["...", "..."], or a .txt file with one question per line

The computer must stay on and awake until the last wave. On macOS this script keeps it awake itself.
Answers go to <out>/<name>/<wave>/ ; the plan and a log go to <out>/<name>/.
"""
import argparse, datetime as dt, json, pathlib, re, shutil, subprocess, sys, time

HERE = pathlib.Path(__file__).resolve().parent
UNIT = {"s": 1, "m": 60, "h": 3600, "d": 86400}

def parse_offsets(text):
    out = []
    for part in [p.strip().lower() for p in text.split(",") if p.strip()]:
        m = re.fullmatch(r"(\d+(?:\.\d+)?)([smhd]?)", part)
        if not m or (not m.group(2) and float(m.group(1)) != 0):
            sys.exit(f"--at: cannot read '{part}'. Use 0 or a number with s, m, h or d, for example 0,30m,6h,1d")
        out.append((part if m.group(2) else "0", float(m.group(1)) * UNIT.get(m.group(2), 1)))
    if not out:
        sys.exit("--at: give at least one time, for example --at 0")
    if [s for _, s in out] != sorted(s for _, s in out):
        sys.exit("--at: times must be in increasing order")
    return out

def load_questions(path):
    p = pathlib.Path(path)
    if not p.exists():
        sys.exit(f"questions file not found: {p}")
    if p.suffix.lower() == ".json":
        q = json.loads(p.read_text(encoding="utf-8"))
        if isinstance(q, list):
            q = {f"Q{i}": t for i, t in enumerate(q, 1)}
    else:
        lines = [l.strip() for l in p.read_text(encoding="utf-8").splitlines()]
        q = {f"Q{i}": t for i, t in enumerate([l for l in lines if l and not l.startswith("#")], 1)}
    if not isinstance(q, dict) or not q or not all(isinstance(v, str) and v.strip() for v in q.values()):
        sys.exit("questions: expected {\"Q1\": \"...\"}, a list of questions, or a .txt file with one question per line")
    bad = [k for k in q if not re.fullmatch(r"[A-Za-z0-9]+", str(k))]
    if bad:
        sys.exit(f"questions: ids may only contain letters and digits (they become file names): {bad}")
    return {str(k): v.strip() for k, v in q.items()}

def main():
    ap = argparse.ArgumentParser(description="Ask the same questions at set intervals (wraps ui_runner.py).")
    ap.add_argument("--name", required=True, help="name of this run (letters, digits, - and _)")
    ap.add_argument("--questions", required=True)
    ap.add_argument("--at", default="0", help="offsets from the start, e.g. 0,1h,6h,24h")
    ap.add_argument("--reps", default="1", help="asks per question per wave: one number, or one per wave (2,1,1,1)")
    ap.add_argument("--providers", default="chatgpt,gemini,claude")
    ap.add_argument("--profile", default="~/chatbot-capture-profile")
    ap.add_argument("--out", default="runs")
    ap.add_argument("--start", default=None, help="local start time, e.g. 2026-12-01T09:00 (default: now)")
    ap.add_argument("--skip-check", action="store_true", help="do not test the sign-ins before the first wave")
    ap.add_argument("--dry-run", action="store_true", help="print the plan and stop")
    ap.add_argument("--runner", default=str(HERE / "ui_runner.py"), help=argparse.SUPPRESS)
    a = ap.parse_args()

    if not re.fullmatch(r"[A-Za-z0-9_-]+", a.name):
        sys.exit("--name: use letters, digits, - and _ only")
    offsets = parse_offsets(a.at)
    reps = [int(x) for x in a.reps.split(",") if x.strip()]
    if len(reps) == 1:
        reps = reps * len(offsets)
    if len(reps) != len(offsets) or min(reps) < 1:
        sys.exit(f"--reps: give one number, or {len(offsets)} numbers (one per wave), each 1 or more")
    questions = load_questions(a.questions)
    start = dt.datetime.fromisoformat(a.start).astimezone() if a.start else dt.datetime.now().astimezone()
    plan = [{"tag": "T" + tag, "due": start + dt.timedelta(seconds=sec), "reps": r} for (tag, sec), r in zip(offsets, reps)]
    n_prov = len([p for p in a.providers.split(",") if p.strip()])

    print(f"Run '{a.name}': {len(questions)} questions x {n_prov} apps, {len(plan)} waves")
    for w in plan:
        print(f"  {w['tag']:>6}  {w['due']:%Y-%m-%d %H:%M %Z}  {w['reps']} ask(s) per question = {len(questions) * n_prov * w['reps']} answers")
    if a.dry_run:
        return

    run_dir = pathlib.Path(a.out) / a.name
    run_dir.mkdir(parents=True, exist_ok=True)
    qfile = run_dir / "questions.json"
    qfile.write_text(json.dumps(questions, ensure_ascii=False, indent=1), encoding="utf-8")
    (run_dir / "schedule.json").write_text(json.dumps({"name": a.name, "providers": a.providers, "start": start.isoformat(),
        "waves": [{"tag": w["tag"], "due": w["due"].isoformat(), "reps": w["reps"]} for w in plan]}, indent=1))
    log = open(run_dir / "schedule.log", "a", encoding="utf-8")
    def say(msg):
        line = f"[{dt.datetime.now().astimezone():%Y-%m-%d %H:%M:%S %Z}] {msg}"
        print(line, flush=True); log.write(line + "\n"); log.flush()

    awake = None
    if sys.platform == "darwin" and shutil.which("caffeinate"):
        import os
        awake = subprocess.Popen(["caffeinate", "-i", "-w", str(os.getpid())])   # keeps the Mac awake until this script ends

    try:
        if not a.skip_check:
            say("checking sign-ins (sends nothing)")
            if subprocess.run([sys.executable, a.runner, "check", "--profile", a.profile]).returncode != 0:
                say("STOPPED: an app is signed out or its page did not load. Run: python3 ui_runner.py login")
                sys.exit(1)
        failed = 0
        for w in plan:
            while (wait := (w["due"] - dt.datetime.now().astimezone()).total_seconds()) > 0:
                time.sleep(min(wait, 30))        # short sleeps, so a computer that slept still wakes on time
            late = -wait
            label = f"wave_{dt.datetime.now(dt.timezone.utc):%Y-%m-%dT%H%MZ}_{w['tag']}"
            say(f"{w['tag']} starting as {label}" + (f" ({late / 60:.0f} min late)" if late > 120 else ""))
            rc = subprocess.run([sys.executable, a.runner, "run", "--name", a.name, "--wave", label, "--questions", str(qfile),
                                 "--providers", a.providers, "--reps", str(w["reps"]), "--profile", a.profile, "--out", a.out]).returncode
            say(f"{w['tag']} finished" if rc == 0 else f"{w['tag']} FAILED (exit {rc}); continuing with the next wave")
            failed += rc != 0
        say(f"all {len(plan)} waves done" + (f", {failed} failed" if failed else "") + f". Answers are in {run_dir}")
        sys.exit(1 if failed else 0)
    except KeyboardInterrupt:
        say("stopped by you (Ctrl-C). Waves already captured are kept.")
        sys.exit(130)
    finally:
        if awake:
            awake.terminate()

if __name__ == "__main__":
    main()
