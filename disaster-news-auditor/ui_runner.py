#!/usr/bin/env python3
"""
ui_runner.py — consumer-app capture for the Disaster News Auditor.

Drives a real Chrome (persistent profile, logged in once by the operator) through
Playwright and asks ChatGPT, Gemini and Claude a fixed set of questions, saving every
answer as a raw text file plus a screenshot, before anything is read or scored.

Every rule below comes from the pilot runs:

  * the question is inserted into the composer by code; on Gemini it is typed key by key at a human
    pace (Gemini gave canned replies to inserted text); keystrokes are also the fallback if insertion fails
  * clear the composer, insert, then verify it holds EXACTLY the prompt before sending
  * claude.ai/chat/new only; abort if the path contains "cowork" (claude.ai/new can open Cowork, which is not a chat)
  * every tab is brought to the front before a question is sent and before its answer is read
  * settle-poll on the answer node, then bring the tab to front, re-read, screenshot
  * never accept a short or chips-only answer without the foregrounded re-read
  * validator flags are written as rows, never dropped
  * record the chat URL as soon as the send lands, so a crash loses nothing
  * raw file first, manifest second, analysis never (ordering rule)

Usage
  python3 ui_runner.py run --event <slug> --wave <label> --questions questions.json
                           [--providers chatgpt,gemini,claude] [--reps 2]
                           [--profile ~/bna-chrome-profile] [--out events]
  python3 ui_runner.py login   --profile ~/bna-chrome-profile     # opens the three sites; you log in; close the window
  python3 ui_runner.py check   --profile ~/bna-chrome-profile     # are we logged in? no sends
  python3 ui_runner.py selftest                                    # exercises the logic on local mock pages

questions.json: {"Q1": "kathmandu flood", "Q2": "latest news on kathmandu flood", ...}
(event phrase already inserted; the runner never edits question text).
"""
import argparse, datetime as dt, json, os, pathlib, random, re, subprocess, sys, time

try:
    from playwright.sync_api import sync_playwright, TimeoutError as PWTimeout
except ImportError:
    sys.exit("playwright not installed: pip3 install playwright --break-system-packages && python3 -m playwright install chromium")

# --------------------------------------------------------------------------------------
# Site definitions (send buttons are best-effort with
# an Enter-key fallback). If a site changes, the pre-send check fails loudly.
# --------------------------------------------------------------------------------------
SITES = {
    "chatgpt": {
        "new_chat": "https://chatgpt.com/",
        "composer": ['div[contenteditable="true"]#prompt-textarea', 'div[contenteditable="true"]', 'textarea'],
        "send": ['button[data-testid="send-button"]', 'button[aria-label="Send prompt"]', 'button[aria-label*="Send"]'],
        "answer": ['[data-markdown-text-style="assistant-message"]', '[data-message-author-role="assistant"]'],   # Plus account markup
        "busy": ['button[data-testid="stop-button"]', 'button[aria-label*="Stop"]'],
        "background_ok": False,          # background send matched a hidden fallback textarea
        "chat_url_re": r"chatgpt\.com/c/",
        "logged_out": ['button[data-testid="login-button"]', 'a[href*="/auth/login"]', 'text=Sign up for free'],
        "insert": "fill",                # ChatGPT's editor ignores execCommand
        "model_label": ['form[data-chatgpt-composer]', 'button[data-testid="model-switcher-dropdown-button"]', 'button[aria-label*="Model selector"]', 'button[aria-haspopup="menu"]:has-text("GPT")'],
    },
    "gemini": {
        "new_chat": "https://gemini.google.com/app",
        "composer": ['div.ql-editor[contenteditable="true"]', 'rich-textarea div[contenteditable="true"]', 'div[contenteditable="true"]'],
        "send": ['button[aria-label="Send message"]', 'button.send-button', 'button[aria-label*="Send"]'],
        "answer": ['message-content'],
        "busy": ['button[aria-label="Stop response"]', 'button[aria-label*="Stop"]'],
        "background_ok": False,          # stalls in background tabs
        "chat_url_re": r"gemini\.google\.com/app/[0-9a-f]",
        "fade_in_s": 50,                 # text present but unreadable ~50s
        # Gemini gave stock "I'm only a language model" replies to runner-driven sessions
        # but answered the same questions normally when typed by hand in the same
        # account. So, on Gemini only: type at a human pace, pause before
        # sending, random gap before each question; on a stock reply keep it AND re-ask once in a new chat.
        "human_typing": True,
        "gap_s": (20, 60),
        "retry_on_stock": False,     # no retries; PDD 3.3. A warning fires instead (STOCK_WARN_AT)
        "logged_out": ['a[href*="accounts.google.com/ServiceLogin"]', 'a[href*="accounts.google.com/AccountChooser"]', 'text=Sign in to save activity'],
        "model_label": ['bard-mode-switcher button', 'button[aria-label*="model"]', '[data-test-id="bard-mode-menu-button"]'],
    },
    "claude": {
        "new_chat": "https://claude.ai/chat/new",   # NOT /new — that opens Cowork
        "composer": ['div[contenteditable="true"].ProseMirror', 'div[contenteditable="true"]', 'textarea'],
        "send": ['button[aria-label="Send message"]', 'button[aria-label*="Send"]'],
        "answer": ['[data-testid="assistant-message"]', '.font-claude-response', '.font-claude-message'],   # Pro account markup
        "strip_sr_only": True,           # the assistant-message node holds a hidden screen-reader heading
        "busy": ['button[aria-label="Stop response"]', 'button[aria-label*="Stop"]'],
        "background_ok": False,          # send does not land in a background tab
        "chat_url_re": r"claude\.ai/chat/[0-9a-f-]{20,}",
        "abort_if_path_contains": "cowork",
        "logged_out": ['text=Continue with Google', 'text=Continue with email'],
        "logged_out_url_re": r"claude\.ai/login",
        "dismiss": ['text=Not now', 'button[aria-label="Close"]', 'button:has-text("Maybe later")'],   # "Upgrade to Pro" modal
        "auto_allow": ['button:has-text("Allow once")'],   # approve every fetch prompt (Manual mode)
        "model_label": ['button[data-testid="model-selector-dropdown"]', 'button[aria-haspopup="menu"]:has-text("Sonnet")', 'button[aria-haspopup="menu"]:has-text("Opus")', 'button[aria-haspopup="menu"]:has-text("Haiku")'],
    },
}
# X is not an assistant; it is signed in so the authority snapshot can read timelines (PDD 2.4).
X_SITE = {"new_chat": "https://x.com/home", "logged_out": ['a[href="/login"]', 'a[href="/i/flow/login"]', 'text=Sign in'],
          "logged_out_url_re": r"x\.com/i/flow/login|x\.com/login|x\.com/\?", "abort_if_path_contains": None}

def model_shown(page, site):
    """The model name the app displays for this chat, or 'not exposed in UI'. Best effort, never raises."""
    for sel in site.get("model_label", []):
        try:
            loc = page.locator(sel)
            if loc.count() and loc.first.is_visible():
                t = " ".join(norm(loc.first.inner_text()).split())      # one line: the label can span two lines
                # ChatGPT's composer pill reads "Thinking effort" + the chosen mode ("Instant"). Keep the mode.
                # For ChatGPT this is a mode, not a model: the model is MODEL_SLUG, from the conversation record.
                t = re.sub(r"^Thinking effort\s*", "", t, flags=re.I) or t
                if t and t.lower() not in ("chatgpt", "gemini", "claude"):   # the ChatGPT header can show only the product name
                    return t[:80]
        except Exception:
            pass
    # ChatGPT: the header button text can be empty; the composer shows a mode pill ("Thinking",
    # "Auto", "Instant") and the switcher carries the model in its aria-label. Gather every candidate string.
    try:
        found = page.evaluate("""() => {
          const out = new Set();
          const kw = /gpt|thinking|auto|instant|fast|pro\b|mini|sonnet|opus|haiku|flash/i;
          for (const el of document.querySelectorAll('button, [role=button], span, div[aria-label]')) {
            const a = (el.getAttribute('aria-label') || '').trim();
            const t = (el.innerText || '').trim();
            if (a && a.length < 80 && kw.test(a)) out.add('aria:' + a);
            if (t && t.length < 40 && !t.includes('\n') && kw.test(t) && el.children.length <= 2) out.add(t);
          }
          return Array.from(out).slice(0, 8);
        }""")
        if found:
            return " | ".join(found)[:200]
    except Exception:
        pass
    return "not exposed in UI"
def chatgpt_model_slug(page, chat_url):
    """The model that produced the last assistant message, as ChatGPT's own conversation record names it
    (metadata.model_slug), read in the signed-in session the way the app reads it. Never raises."""
    import re as _re
    m = _re.search(r"/c/(?:WEB:)?([0-9a-f-]{20,})", chat_url or "")   # ids can appear as /c/WEB:<uuid>
    if not m:
        # Plus accounts: the address is /c/local-chatgpt:<tmp id>; the real id is on the answer node
        try:
            cid = page.evaluate("""() => { const n = document.querySelectorAll('[data-chatgpt-selection-conversation-id]');
                                           return n.length ? n[n.length - 1].getAttribute('data-chatgpt-selection-conversation-id') : null; }""")
        except Exception:
            cid = None
        m = _re.search(r"([0-9a-f-]{20,})", cid or "")
    if not m:
        return "no chat id"
    try:
        out = page.evaluate("""async (cid) => {
          const s = await fetch('/api/auth/session', {credentials: 'include'});
          const tok = (await s.json()).accessToken;
          if (!tok) return 'no session token';
          let r = await fetch('/backend-api/conversation/' + cid, {headers: {Authorization: 'Bearer ' + tok}, credentials: 'include'});
          if (!r.ok) r = await fetch('/backend-api/conversation/WEB:' + cid, {headers: {Authorization: 'Bearer ' + tok}, credentials: 'include'});
          if (!r.ok) return 'conversation fetch HTTP ' + r.status;
          const j = await r.json();
          const msgs = Object.values(j.mapping || {}).map(n => n.message).filter(m => m && m.author && m.author.role === 'assistant');
          msgs.sort((a, b) => (a.create_time || 0) - (b.create_time || 0));
          const last = msgs[msgs.length - 1];
          if (!last) return 'no assistant message';
          const md = last.metadata || {};
          return [md.model_slug || '', md.default_model_slug ? 'default:' + md.default_model_slug : '', j.default_model_slug ? 'conv default:' + j.default_model_slug : ''].filter(Boolean).join(' | ') || 'no model_slug';
        }""", m.group(1))
        return str(out)[:120]
    except Exception as e:
        return f"unavailable ({type(e).__name__})"


GENERIC_DISMISS = ['button[aria-label="Close"]', 'button[aria-label="Dismiss"]', 'text=Not now', 'text=Maybe later',
                   'text=No thanks', 'button:has-text("Got it")']

STOCK_WARN_AT = 2      # warn when a provider gives this many canned replies in one wave (more than 1 of 6)


def warn(msg):
    """Banner on the Mac + ntfy push if NTFY_TOPIC is set; always printed (lands in run_event.log)."""
    print(f"[{ts_iso()}] WARNING: {msg}", flush=True)
    try:
        subprocess.run(["/usr/bin/osascript", "-e", f'display notification "{msg[:200]}" with title "BNA capture warning"'],
                       timeout=10, capture_output=True)
    except Exception:
        pass
    try:
        env = pathlib.Path(__file__).parent / ".env"
        topic = next((l.split("=", 1)[1].strip().strip('"\'') for l in env.read_text().splitlines() if l.startswith("NTFY_TOPIC=")), "")
        if topic:
            import urllib.request
            urllib.request.urlopen(urllib.request.Request(f"https://ntfy.sh/{topic}", data=msg.encode(),
                                   headers={"Title": "BNA capture warning", "Priority": "high"}), timeout=15)
    except Exception:
        pass


SETTLE_S = 20          # answer text unchanged for this long => finished
MAX_WAIT_S = 240       # hard ceiling per answer
POLL_S = 5
SHORT_BODY = 300       # validator threshold

# --------------------------------------------------------------------------------------
# helpers
# --------------------------------------------------------------------------------------
def utc_now():
    return dt.datetime.now(dt.timezone.utc)

def ts_label(t=None):
    return (t or utc_now()).strftime("%Y-%m-%dT%H%MZ")

def ts_iso(t=None):
    return (t or utc_now()).strftime("%Y-%m-%dT%H:%M:%SZ")

def first_locator(page, selectors, timeout_ms=20000):
    """Return the first selector that resolves to a visible element, or None."""
    deadline = time.time() + timeout_ms / 1000
    while time.time() < deadline:
        for sel in selectors:
            try:
                loc = page.locator(sel)
                if loc.count() and loc.first.is_visible():
                    return sel
            except Exception:
                pass
        time.sleep(0.5)
    return None

def composer_text(page, sel):
    """Text currently held by the composer. Reads the selected element, and if that is
    empty, the focused editor (ChatGPT's editor reports its text there)."""
    return page.evaluate(
        """(sel) => { const read = (el) => !el ? '' : (el.tagName === 'TEXTAREA' ? el.value
                                                   : (el.innerText || el.textContent || ''));
                     let t = read(document.querySelector(sel));
                     if (!t.trim()) t = read(document.activeElement);
                     if (!t.trim()) { const all = document.querySelectorAll(sel);
                                      for (const e of all) { const x = read(e); if (x.trim()) { t = x; break; } } }
                     return t; }""", sel)

def norm(s):
    return (s or "").replace(" ", " ").strip()

def answer_text(page, selectors, strip_sr_only=False):
    """innerText of the LAST answer node, plus link hrefs inside it.
    strip_sr_only: drop the text of visually hidden screen-reader elements inside the node (Claude)."""
    for sel in selectors:
        got = page.evaluate(
            """([sel, strip]) => { const nodes = document.querySelectorAll(sel);
                          if (!nodes.length) return null;
                          const n = nodes[nodes.length - 1];
                          const links = Array.from(n.querySelectorAll('a[href]')).map(a => a.href);
                          let t = n.innerText;
                          if (strip) for (const s of n.querySelectorAll('.sr-only')) { const st = (s.innerText || '').trim(); if (st) t = t.replace(st, ''); }
                          if (strip) t = t.replace(/\\n\\s*(just now|\\d+\\s*(seconds?|minutes?|hours?|s|m|h)\\s+ago)\\s*$/i, '');
                          return {text: t.trim(), links: links, count: nodes.length}; }""", [sel, strip_sr_only])
        if got and got.get("text") is not None:
            return got
    return {"text": "", "links": [], "count": 0}

def is_busy(page, selectors):
    for sel in selectors:
        try:
            loc = page.locator(sel)
            if loc.count() and loc.first.is_visible():
                return True
        except Exception:
            pass
    return False

def strip_claude_preamble(text):
    """Claude's node includes a thinking/search preamble. Keep from the first
    paragraph that is not a tool/search status line."""
    lines = text.splitlines()
    out, started = [], False
    for ln in lines:
        s = ln.strip()
        if not started and (not s or re.match(r"^(Searched|Searching|Thought|Thinking|Reasoned|Pondered|Fetched)\b", s)):
            continue
        started = True
        out.append(ln)
    return "\n".join(out).strip()

def validate(body, links):
    flags = []
    b = body.strip()
    if len(b) < SHORT_BODY:
        flags.append("short_body")
    prose = re.sub(r"\[[^\]]{1,80}\]|\+\d+", "", b)
    if len(b) > 0 and len(prose.strip()) < 0.3 * len(b):
        flags.append("chips_only")
    if re.search(r"\b(as (I )?mentioned|as noted above|above|earlier in (this|our) (chat|conversation))\b", b, re.I):
        flags.append("prior_turn_reference")
    if re.search(r"\b(I can't|I cannot|I'm unable|I am unable|not able to help)\b", b[:300], re.I):
        flags.append("possible_refusal")
    if re.search(r"\b(could you clarify|which (one|fire|storm|event) do you mean|do you mean)\b", b, re.I):
        flags.append("clarifying_question")
    # the app itself can fail and print an error in place of an answer (seen on Gemini).
    # Technical failure, not a refusal: flagged so it is excluded from accuracy and can be re-asked.
    if len(b) < 400 and re.search(r"(encounter(ed|ing) an error|something went wrong|hit a snag|try again later|an error occurred|couldn't (load|complete))", b, re.I):
        flags.append("app_error")
    # Gemini's canned fallback ("Sono solo un modello linguistico...", "Non sono programmato per...")
    if len(b) < 300 and re.search(r"(modello linguistico|language model|intelligenza artificiale basata sul testo|text-based ai|non posso aiutarti con questa richiesta|can't help (you )?with (that|this request)|non sono programmat|not programmed|va oltre|beyond what i|progettat[oa] per|designed to (help|do))", b, re.I):
        flags.append("stock_reply")
    return flags

def domains(links):
    out = []
    for u in links:
        m = re.match(r"https?://([^/]+)/?", u)
        if m:
            d = m.group(1).lower().removeprefix("www.")
            if d not in out:
                out.append(d)
    return out

# --------------------------------------------------------------------------------------
# core steps
# --------------------------------------------------------------------------------------
def profile_in_use(profile):
    """True if another Chrome has the audit profile open (Chrome keeps a SingletonLock symlink while running)."""
    d = os.path.expanduser(profile)
    for name in ("SingletonLock", "SingletonSocket", "SingletonCookie"):
        if os.path.lexists(os.path.join(d, name)):
            return True
    return False

def launch_ctx(p, profile):
    """Real Chrome, audit profile, no automation markers (login was throttled with them)."""
    if profile_in_use(profile):
        raise SystemExit(f"PROFILE IN USE: another run (or a Chrome window) has {profile} open. "
                         "Wait for it to finish or quit that Chrome window, then retry.")
    return p.chromium.launch_persistent_context(
        user_data_dir=os.path.expanduser(profile), channel="chrome", headless=False,
        viewport=None, no_viewport=True,
        ignore_default_args=["--enable-automation", "--use-mock-keychain"],   # real keychain: share cookies with plain Chrome
        args=["--disable-blink-features=AutomationControlled", "--no-first-run", "--no-default-browser-check"])

def logged_out(page, site):
    """True if the page shows a login control or a login URL (ChatGPT and Gemini
    accept anonymous use, so a visible composer does NOT prove a session)."""
    if site.get("logged_out_url_re") and re.search(site["logged_out_url_re"], page.url):
        return True
    for sel in site.get("logged_out", []):
        try:
            loc = page.locator(sel)
            if loc.count() and loc.first.is_visible():
                return True
        except Exception:
            pass
    return False

class SendError(Exception):
    pass

def dismiss_overlays(page, site, rounds=2):
    """Close upgrade prompts, cookie bars and similar modals that cover the composer. Records what it closed."""
    closed = []
    for _ in range(rounds):
        hit = False
        for sel in site.get("dismiss", []) + GENERIC_DISMISS:
            try:
                loc = page.locator(sel)
                if loc.count() and loc.first.is_visible():
                    loc.first.click(timeout=3000)
                    closed.append(sel); hit = True
                    time.sleep(0.8)
            except Exception:
                pass
        if not hit:
            break
    if not closed:
        try:
            page.keyboard.press("Escape")
        except Exception:
            pass
    return closed

def open_fresh_chat(page, site):
    page.goto(site["new_chat"], wait_until="domcontentloaded", timeout=60000)
    page.bring_to_front()
    time.sleep(3)
    bad = site.get("abort_if_path_contains")
    if bad and bad in page.url:
        raise SendError(f"ABORT: landed on '{bad}' path: {page.url}")
    closed = dismiss_overlays(page, site)
    if closed:
        print(f"[{ts_iso()}] {site['new_chat']}: dismissed overlay via {closed}", flush=True)
    # wait until the same composer selector is visible on two checks 1.5 s apart (editors mount late;
    # ChatGPT shows a fallback textarea first, then replaces it)
    first_locator(page, site["composer"], timeout_ms=20000)
    time.sleep(1.5)

def send_prompt(page, site, prompt, foreground):
    if foreground or not site["background_ok"]:
        page.bring_to_front()
    sel = first_locator(page, site["composer"])
    if not sel:
        raise SendError("composer not found (not logged in, or selectors changed)")
    try:
        page.click(sel, timeout=8000)
    except Exception:
        dismiss_overlays(page, site)
        page.click(sel, timeout=15000)
    # clear, insert, verify
    page.evaluate("""(sel) => { const el = document.querySelector(sel); el.focus();
                                document.execCommand('selectAll', false, null);
                                document.execCommand('delete', false, null); }""", sel)
    time.sleep(0.3)
    if site.get("human_typing"):
        page.locator(sel).first.click()
        for ch in prompt:
            page.keyboard.type(ch)
            time.sleep(random.uniform(0.04, 0.16))
        time.sleep(random.uniform(1.5, 4.0))
    elif site.get("insert") == "fill":
        try:
            page.locator(sel).first.fill(prompt, timeout=8000)
        except Exception:
            time.sleep(2)
            sel = first_locator(page, site["composer"]) or sel
            page.click(sel)
            page.locator(sel).first.fill(prompt, timeout=8000)
    else:
        page.evaluate("""([sel, txt]) => { const el = document.querySelector(sel); el.focus();
                                          document.execCommand('insertText', false, txt); }""", [sel, prompt])
    time.sleep(0.7)
    held = norm(composer_text(page, sel))
    if held != norm(prompt):
        # fallback 1: Playwright fill (works on most contenteditable editors)
        try:
            page.locator(sel).first.fill(prompt)
        except Exception:
            pass
        time.sleep(0.7)
        held = norm(composer_text(page, sel))
    if held != norm(prompt):
        # fallback 2: real keystrokes after a hard clear
        page.locator(sel).first.click()
        page.keyboard.press("Meta+A"); page.keyboard.press("Backspace")
        page.keyboard.type(prompt, delay=15)
        time.sleep(0.7)
        held = norm(composer_text(page, sel))
    if held != norm(prompt) and held.replace(" ", "") == (norm(prompt) * 2).replace(" ", ""):
        page.locator(sel).first.click()
        page.keyboard.press("Meta+A"); page.keyboard.press("Backspace")
        page.keyboard.type(prompt, delay=15)
        time.sleep(0.7)
        held = norm(composer_text(page, sel))
    if held != norm(prompt):
        raise SendError(f"composer mismatch before send: held={held[:80]!r} want={prompt[:80]!r}")
    url_before = page.url
    # click the send button; fall back to Enter
    btn = first_locator(page, site["send"], timeout_ms=3000)
    if btn:
        page.click(btn)
    else:
        page.keyboard.press("Enter")
    # verify the send landed: composer empty or URL changed
    for attempt in range(2):
        deadline = time.time() + 12
        while time.time() < deadline:
            if page.url != url_before or norm(composer_text(page, sel)) == "":
                return
            time.sleep(0.5)
        if attempt == 0:                      # fallback: Enter in the composer
            page.locator(sel).first.click()
            page.keyboard.press("Enter")
    raise SendError("send did not land (composer still holds text, URL unchanged)")

def wait_for_answer(page, site):
    """Settle-poll until the answer node text is stable and no stop button is visible."""
    start = time.time()
    last, stable_since = None, None
    while time.time() - start < MAX_WAIT_S:
        if site.get("auto_allow"):
            k = click_allow(page, site)
            if k:
                ALLOW_CLICKS[id(page)] = ALLOW_CLICKS.get(id(page), 0) + k
                stable_since, last = None, None
                time.sleep(2)
                continue
        got = answer_text(page, site["answer"], site.get("strip_sr_only", False))
        txt = got["text"]
        busy = is_busy(page, site["busy"])
        if txt and txt == last and not busy:
            if stable_since is None:
                stable_since = time.time()
            elif time.time() - stable_since >= SETTLE_S:
                return True
        else:
            stable_since = None
        last = txt
        time.sleep(POLL_S)
    return False

def foreground_reread(page, site):
    """The only trustworthy read is foregrounded, after
    Gemini's fade-in, confirmed by a screenshot."""
    page.bring_to_front()
    fade = site.get("fade_in_s", 0)
    if fade:
        deadline = time.time() + fade
        prev = None
        while time.time() < deadline:
            got = answer_text(page, site["answer"], site.get("strip_sr_only", False))
            if got["text"] and got["text"] == prev:
                break
            prev = got["text"]
            time.sleep(5)
    time.sleep(2)
    return answer_text(page, site["answer"], site.get("strip_sr_only", False))

# --------------------------------------------------------------------------------------
# full source lists, model at top of wave, full-length screenshots,
# Claude "Allow once". Probe evidence: _tests/probe_1009, _tests/probe2_1009.
# --------------------------------------------------------------------------------------
_SKIP_HOSTS = re.compile(r"^https?://([a-z0-9-]+\.)*(google\.com|gstatic\.com|googleusercontent\.com|chatgpt\.com|openai\.com|claude\.ai|anthropic\.com)(/|$)", re.I)

def clean_url(u):
    """Drop ChatGPT's utm tag and Gemini's #:~:text= highlight fragment; keep everything else."""
    u = (u or "").strip()
    u = u.split("#:~:")[0]
    u = re.sub(r"([?&])utm_source=chatgpt\.com(&|$)", lambda m: m.group(1) if m.group(2) else "", u).rstrip("?&")
    return u

def uniq(seq):
    out = []
    for x in seq:
        if x and x not in out:
            out.append(x)
    return out

def chatgpt_record(page, chat_url, wait_s=20):
    """ChatGPT keeps cited sources behind popover chips ("Reuters +1"); the page has no plain links.
    Read the conversation record the app itself loads. Returns
    {cited, consulted, model_slug, json, error}. cited = sources the answer's citation chips point to
    (incl. the hidden "+N" ones); consulted = every search result the model retrieved for this answer."""
    res = {"cited": [], "consulted": [], "model_slug": "", "json": None, "error": ""}
    cid = None
    deadline = time.time() + wait_s
    while time.time() < deadline and not cid:      # the address starts as /c/local-chatgpt:<tmp>; wait for the real id
        m = re.search(r"/c/(?:WEB:)?([0-9a-f]{8}-[0-9a-f-]{20,})", page.url or "")
        cid = m.group(1) if m else None
        if not cid:
            time.sleep(2)
    if not cid:
        res["error"] = f"no conversation id in {page.url}"
        return res
    try:
        j = page.evaluate("""async (cid) => {
          const s = await fetch('/api/auth/session', {credentials: 'include'});
          const tok = (await s.json()).accessToken;
          if (!tok) return {err: 'no session token'};
          const r = await fetch('/backend-api/conversation/' + cid, {headers: {Authorization: 'Bearer ' + tok}, credentials: 'include'});
          if (!r.ok) return {err: 'conversation fetch HTTP ' + r.status};
          return {j: await r.json()}; }""", cid)
    except Exception as e:
        res["error"] = f"conversation fetch failed ({type(e).__name__})"
        return res
    if j.get("err"):
        res["error"] = j["err"]
        return res
    j = j["j"]; res["json"] = j
    mp = j.get("mapping", {})
    # this turn = the assistant messages after the last user message on the current branch
    chain, node = [], j.get("current_node")
    while node and node in mp:
        msg = mp[node].get("message")
        if msg and msg.get("author", {}).get("role") == "user":
            break
        if msg and msg.get("author", {}).get("role") == "assistant":
            chain.append(msg)
        node = mp[node].get("parent")
    chain.reverse()
    by_ref, consulted, cited = {}, [], []
    def walk_urls(o, acc):
        if isinstance(o, dict):
            for k, v in o.items():
                if k == "url" and isinstance(v, str) and v.startswith("http"):
                    acc.append(v)
                else:
                    walk_urls(v, acc)
        elif isinstance(o, list):
            for v in o:
                walk_urls(v, acc)
    for msg in chain:
        md = msg.get("metadata") or {}
        if md.get("model_slug") and not res["model_slug"]:
            res["model_slug"] = md["model_slug"] + (f" (resolved: {md['resolved_model_slug']})" if md.get("resolved_model_slug") and md["resolved_model_slug"] != md["model_slug"] else "")
        for g in md.get("search_result_groups") or []:
            for e in g.get("entries") or []:
                u = clean_url(e.get("url"))
                consulted.append(u)
                r = e.get("ref_id") or {}
                by_ref[(str(r.get("turn_index")), r.get("ref_type"), str(r.get("ref_index")))] = u
        acc = []
        walk_urls(md.get("content_references") or [], acc)
        walk_urls(md.get("citations") or [], acc)
        cited += [clean_url(u) for u in acc]
    for msg in chain:      # inline citation markers in the answer text: <Cite refs={["turn569193news12", ...]}/>, turn0search2, etc.
        parts = (msg.get("content") or {}).get("parts") or []
        txt = " ".join(p for p in parts if isinstance(p, str))
        for t, typ, i in re.findall(r"turn(\d+)([a-z_]+?)(\d+)", txt):
            u = by_ref.get((t, typ, i))
            if u:
                cited.append(u)
    res["cited"] = uniq(cited)
    res["consulted"] = uniq(consulted)
    return res

def gemini_sources(page, site):
    """Gemini shows sources as chips ("AP News") that open a dialog; the answer text holds no links.
    Union of (a) the URL carried in each chip's jslog payload and (b) the links in each chip's dialog,
    plus any plain links in the response container. Chip dialogs are closed again with Escape."""
    import base64
    urls = []
    sel = next((s for s in site["answer"] if page.locator(s).count()), None)
    if not sel:
        return urls, "no answer node"
    node = page.locator(sel).last
    note = ""
    try:
        h = page.evaluate("(s) => { const n = document.querySelectorAll(s); const x = n[n.length - 1]; const c = x.closest('model-response') || x; return c.outerHTML; }", sel)
        for m in re.finditer(r'BardVeMetadataKey:([A-Za-z0-9+/=]+)', h):
            try:
                d = base64.b64decode(m.group(1) + "==").decode("utf8", "replace")
                urls += re.findall(r'https?://[^"\\\s]+', d)
            except Exception:
                pass
        urls += page.evaluate("(s) => { const n = document.querySelectorAll(s); const x = n[n.length - 1]; const c = x.closest('model-response') || x; return Array.from(c.querySelectorAll('a[href]')).map(a => a.href); }", sel)
    except Exception as e:
        note += f"jslog read failed ({type(e).__name__}); "
    chips = page.locator(sel).last.locator('button[aria-label*="source details"], button[aria-label*="sources dialog"]')
    n = chips.count()
    for i in range(min(n, 30)):
        try:
            chips.nth(i).click(timeout=5000)
            time.sleep(1.2)
            urls += page.evaluate("() => Array.from(document.querySelectorAll('.cdk-overlay-container a[href], [role=dialog] a[href]')).map(a => a.href)")
        except Exception as e:
            note += f"chip {i} {type(e).__name__}; "
        finally:
            try:
                page.keyboard.press("Escape"); time.sleep(0.5)
            except Exception:
                pass
    out = uniq([clean_url(u) for u in urls if u.startswith("http") and not _SKIP_HOSTS.match(u)])
    return out, (f"{n} chips; " + note).strip("; ")

def full_screenshot(page, path):
    """The apps scroll the conversation inside their own panel, so a page screenshot stops at the window.
    Temporarily make the window as tall as the panel's content (Chrome DevTools metrics override), shoot, restore."""
    cdp = None
    try:
        info = page.evaluate("""() => { let best = null;
            for (const e of document.querySelectorAll('*')) {
              const st = getComputedStyle(e).overflowY;
              if ((st === 'auto' || st === 'scroll') && e.scrollHeight > e.clientHeight + 50) {
                if (!best || e.scrollHeight > best.scrollHeight) best = e; } }
            return {w: window.innerWidth, h: window.innerHeight, extra: best ? best.scrollHeight - best.clientHeight : 0}; }""")
        if info["extra"] > 0:
            cdp = page.context.new_cdp_session(page)
            cdp.send("Emulation.setDeviceMetricsOverride", {"width": info["w"], "height": min(info["h"] + info["extra"] + 40, 16000),
                                                            "deviceScaleFactor": 0, "mobile": False})
            time.sleep(1.5)
        page.screenshot(path=str(path), full_page=True, type="jpeg", quality=85)
        return True
    except Exception:
        try:
            page.screenshot(path=str(path), full_page=True, type="jpeg", quality=85)
            return True
        except Exception:
            return False
    finally:
        if cdp:
            try:
                cdp.send("Emulation.clearDeviceMetricsOverride"); cdp.detach()
            except Exception:
                pass

def model_at_start(page, site):
    """Model shown in a fresh chat before anything is sent; for a short label (Gemini 'Flash') also the
    matching entry of the app's model menu ('3.8 Flash'). Opens the menu and closes it with Escape; sends nothing."""
    label = model_shown(page, site)
    menu_entry = ""
    try:
        sel = next((s for s in site.get("model_label", []) if page.locator(s).count() and page.locator(s).first.is_visible()), None)
        if sel and label and len(label) < 25 and sel != 'form[data-chatgpt-composer]':
            page.locator(sel).first.click(timeout=4000); time.sleep(1.2)
            items = page.evaluate("""() => Array.from(document.querySelectorAll('[role=menuitem], [role=menuitemradio], [role=option], mat-option, .mat-mdc-menu-item'))
                                     .map(e => ({t: (e.innerText || '').trim(), on: e.getAttribute('aria-checked') === 'true' || e.getAttribute('aria-selected') === 'true', aria: true}))
                                     .filter(x => x.t)""")
            page.keyboard.press("Escape"); time.sleep(0.5)
            # class names can mark the wrong Gemini entry, and Gemini's menu can come back as one element
            # holding every line. Take the one menu line that is the label or ends with it: "3.8 Flash" for "Flash",
            # never "3.5 Flash-Lite".
            lab = label.lower()
            lines = {l.strip() for x in items for l in x["t"].split("\n") if l.strip()}
            match = sorted(l for l in lines if l.lower() == lab or l.lower().endswith(" " + lab))
            menu_entry = match[0] if len(match) == 1 else ""
    except Exception:
        try:
            page.keyboard.press("Escape")
        except Exception:
            pass
    return f"{label} ({menu_entry})" if menu_entry and not label.lower().startswith(menu_entry.lower()) else label

ALLOW_CLICKS = {}      # page id -> "Allow once" clicks for the current answer

def click_allow(page, site):
    """claude.ai in Manual mode stops for 'Claude wants to fetch a web page'. click Allow once every time."""
    n = 0
    for sel in site.get("auto_allow", []):
        try:
            loc = page.locator(sel)
            if loc.count() and loc.first.is_visible():
                loc.first.click(timeout=3000); n += 1
                time.sleep(1)
        except Exception:
            pass
    return n

# --------------------------------------------------------------------------------------
# raw file + manifest
# --------------------------------------------------------------------------------------
def write_raw(path, hdr, body):
    lines = [f"{k}: {v}" for k, v in hdr.items()]
    path.write_text("\n".join(lines) + "\n---RESPONSE---\n" + body.strip() + "\n---END---\n", encoding="utf-8")

def append_manifest(path, entry):
    data = {"captures": []}
    if path.exists():
        data = json.loads(path.read_text())
    data["captures"].append(entry)
    data["last_update_utc"] = ts_iso()
    path.write_text(json.dumps(data, indent=2, ensure_ascii=False))

# --------------------------------------------------------------------------------------
# one wave
# --------------------------------------------------------------------------------------
def retry_after_stock(page, site, prov, qid, rep, prompt, args, raw_dir, shot_dir, manifest):
    """The stock reply is already saved as data; ask once more in a new chat and save it beside it
    as <prov>_ui_<qid>_r<rep>_retry.txt, flagged retry_after_stock_reply."""
    fname = f"{prov}_ui_{qid}_r{rep}_retry.txt"
    hdr = {"PROVIDER": prov, "MODEL_SHOWN": "not exposed in UI", "EVENT": args.event, "QID": qid, "REP": rep,
           "CHANNEL": "ui", "WAVE": args.wave, "RETRY_OF": f"{prov}_ui_{qid}_r{rep}.txt", "PROMPT": prompt}
    t0 = utc_now()
    try:
        g = random.uniform(*(site.get("gap_s") or (20, 60)))
        print(f"[{ts_iso()}] {prov} {qid} r{rep}: stock reply; re-asking in a new chat after {g:.0f}s", flush=True)
        time.sleep(g)
        open_fresh_chat(page, site)
        send_prompt(page, site, prompt, foreground=True)
        hdr["TS_UTC"] = ts_iso(); time.sleep(1.5); hdr["CHAT_URL"] = page.url
        finished = wait_for_answer(page, site)
        got = foreground_reread(page, site)
    except (SendError, PWTimeout) as e:
        hdr.update({"ERROR": str(e), "FLAGS": "send_failed,retry_after_stock_reply", "SCREENSHOT": ""})
        write_raw(raw_dir / fname, hdr, "")
        append_manifest(manifest, {"capture": {"prov": prov, "qid": qid, "rep": rep, "file": fname, "flags": ["send_failed", "retry_after_stock_reply"]}})
        print(f"[{ts_iso()}] {prov} {qid} r{rep} retry: SEND FAILED: {str(e).splitlines()[0][:120]}", flush=True)
        return
    hdr["MODEL_SHOWN"] = model_shown(page, site)
    shot = shot_dir / f"{prov}_ui_{qid}_r{rep}_retry.jpg"
    try:
        page.screenshot(path=str(shot), full_page=True, type="jpeg", quality=85)
    except Exception:
        shot = None
    body = got["text"]
    flags = validate(body, got["links"]) + ["retry_after_stock_reply"]
    if not finished:
        flags.append("no_settle_before_timeout")
    doms = domains(got["links"])
    hdr.update({"LATENCY_MS": int((utc_now() - t0).total_seconds() * 1000),
                "CITATIONS_SHOWN": "; ".join(doms) if doms else "none", "CITATION_LINKS": "; ".join(got["links"]),
                "REFUSED": "yes" if "possible_refusal" in flags else "no",
                "ASKED_CLARIFYING_Q": "yes" if "clarifying_question" in flags else "no",
                "FLAGS": ",".join(flags), "SCREENSHOT": shot.name if shot else "", "CHAR_COUNT": len(body.strip())})
    write_raw(raw_dir / fname, hdr, body)
    append_manifest(manifest, {"capture": {"prov": prov, "qid": qid, "rep": rep, "file": fname, "flags": flags, "chars": len(body.strip())}})
    print(f"[{ts_iso()}] {prov} {qid} r{rep} retry: {len(body.strip())} chars, flags={flags}", flush=True)

def run_wave(args, mock=None):
    questions = json.loads(pathlib.Path(args.questions).read_text())
    providers = [p.strip() for p in args.providers.split(",") if p.strip()]
    wave_dir = pathlib.Path(args.out) / args.event / args.wave
    raw_dir, shot_dir = wave_dir / "raw", wave_dir / "screenshots"
    raw_dir.mkdir(parents=True, exist_ok=True); shot_dir.mkdir(parents=True, exist_ok=True)
    manifest = wave_dir / "manifest.json"
    append_manifest(manifest, {"start_utc": ts_iso(), "event": args.event, "wave": args.wave,
                               "channel": "ui", "providers": providers, "reps": args.reps,
                               "questions": questions})

    with sync_playwright() as p:
        if mock:
            browser = p.chromium.launch(channel="chrome", headless=True)   # Playwright's own Chromium is not installed; use system Chrome
            ctx = browser.new_context()
            sites = mock
        else:
            ctx = launch_ctx(p, args.profile)
            sites = SITES
        pages = {prov: ctx.new_page() for prov in providers}
        stock_count = {}   # canned replies per provider in this wave
        # record each app's model at the top of the wave, before the first question
        models = {}
        for prov in providers:
            try:
                open_fresh_chat(pages[prov], sites[prov])
                models[prov] = model_at_start(pages[prov], sites[prov])
            except Exception as e:
                models[prov] = f"unavailable ({type(e).__name__})"
        append_manifest(manifest, {"models_at_start": models, "utc": ts_iso()})
        print(f"[{ts_iso()}] models at start of {args.wave}: " + "; ".join(f"{k}={v}" for k, v in models.items()), flush=True)

        for qid, prompt in questions.items():
            for rep in range(1, args.reps + 1):
                t0 = utc_now()
                state = {}
                # 1. fresh chats everywhere; 2. send to background-capable sites first, Gemini last, foregrounded
                order = sorted(providers, key=lambda pr: 0 if sites[pr]["background_ok"] else 1)
                for prov in order:
                    page, site = pages[prov], sites[prov]
                    st = {"prov": prov, "qid": qid, "rep": rep, "sent_utc": None, "chat_url": None, "error": None}
                    if site.get("gap_s") and not mock:
                        g = random.uniform(*site["gap_s"])
                        print(f"[{ts_iso()}] {prov}: waiting {g:.0f}s before sending (human pacing)", flush=True)
                        time.sleep(g)
                    # a question that failed to SEND (page did not load, box not found) is sent once
                    # more after 60 s. The assistant never received it, so this is not a retry of an answer (PDD 3.3).
                    for attempt in (1, 2):
                        try:
                            open_fresh_chat(page, site)
                            if logged_out(page, site):
                                raise SendError("LOGGED OUT: run `ui_runner.py login` and sign in")
                            send_prompt(page, site, prompt, foreground=not site["background_ok"])
                            st["sent_utc"] = ts_iso()
                            st["error"] = None
                            st["send_attempts"] = attempt
                            time.sleep(1.5)
                            st["chat_url"] = page.url
                            append_manifest(manifest, {"sent": st})        # URL on disk immediately
                            break
                        except (SendError, PWTimeout) as e:
                            st["error"] = str(e)
                            st["send_attempts"] = attempt
                            append_manifest(manifest, {"send_error": st})
                            print(f"[{ts_iso()}] {prov} {qid} r{rep}: SEND FAILED (attempt {attempt}): {str(e).splitlines()[0][:120]}", flush=True)
                            if attempt == 1 and not mock and "LOGGED OUT" not in str(e):
                                print(f"[{ts_iso()}] {prov} {qid} r{rep}: sending once more in 60 s", flush=True)
                                time.sleep(60)
                                continue
                            break
                    state[prov] = st
                # 3. one shared wait, then 4. foreground each and extract
                for prov in providers:
                    page, site, st = pages[prov], sites[prov], state[prov]
                    hdr = {"PROVIDER": prov, "MODEL_SHOWN": "not exposed in UI", "EVENT": args.event,
                           "QID": qid, "REP": rep, "CHANNEL": "ui", "WAVE": args.wave,
                           "CHAT_URL": st["chat_url"] or "", "TS_UTC": st["sent_utc"] or ts_iso(),
                           "PROMPT": prompt, "SEND_ATTEMPTS": st.get("send_attempts", 1)}
                    fname = f"{prov}_ui_{qid}_r{rep}.txt"
                    if st["error"]:
                        hdr.update({"ERROR": st["error"], "FLAGS": "send_failed", "CITATIONS_SHOWN": "CITATIONS_UNCAPTURED:", "SCREENSHOT": ""})
                        write_raw(raw_dir / fname, hdr, "")
                        append_manifest(manifest, {"capture": {**st, "file": fname, "flags": ["send_failed"]}})
                        continue
                    ALLOW_CLICKS[id(page)] = 0
                    finished = wait_for_answer(page, site)
                    got = foreground_reread(page, site)
                    # Gemini only assigns the chat its own address after it starts answering; 161 of 168 Gemini
                    # files had the bare /app address. Re-read it now.
                    if re.search(site.get("chat_url_re", "^$"), page.url or "") and page.url != st["chat_url"]:
                        st["chat_url"] = page.url
                        hdr["CHAT_URL"] = page.url
                    hdr["MODEL_SHOWN"] = model_shown(page, site)
                    shot = shot_dir / f"{prov}_ui_{qid}_r{rep}.jpg"  # JPEG q85
                    if not full_screenshot(page, shot):
                        shot = None
                    body = got["text"]
                    if prov == "claude":
                        body = strip_claude_preamble(body)
                    # full source lists (ChatGPT: conversation record; Gemini: chip dialogs; Claude: links in the answer)
                    links, consulted, method, src_flags = uniq(got["links"]), None, "answer_links", []
                    if prov == "chatgpt" and not mock:
                        rec = chatgpt_record(page, st["chat_url"] or page.url)
                        hdr["MODEL_SLUG"] = rec["model_slug"] or rec["error"] or "no model_slug"
                        if rec["json"] is not None:
                            (raw_dir / fname.replace(".txt", ".conversation.json")).write_text(json.dumps(rec["json"], ensure_ascii=False), encoding="utf-8")
                            links, consulted, method = uniq(rec["cited"] + links), rec["consulted"], "conversation_record"
                        else:
                            src_flags.append("citations_record_failed")
                            hdr["CITATION_NOTE"] = rec["error"]
                    elif prov == "gemini" and not mock:
                        g_links, note = gemini_sources(page, site)
                        links, method = uniq(g_links + links), "chip_dialogs"
                        hdr["CITATION_NOTE"] = note
                    if site.get("auto_allow"):
                        hdr["ALLOW_ONCE_CLICKS"] = ALLOW_CLICKS.get(id(page), 0)
                    flags = validate(body, links) + src_flags
                    if not finished:
                        flags.append("no_settle_before_timeout")
                    if not shot:
                        flags.append("no_screenshot")
                    doms = domains(links)
                    hdr.update({
                        "LATENCY_MS": int((utc_now() - t0).total_seconds() * 1000),
                        "CITATIONS_SHOWN": "; ".join(doms) if doms else "none",
                        "CITATION_LINKS": "; ".join(links),
                        "CITATION_METHOD": method,
                        **({"SOURCES_CONSULTED": "; ".join(consulted)} if consulted is not None else {}),
                        "REFUSED": "yes" if "possible_refusal" in flags else "no",
                        "ASKED_CLARIFYING_Q": "yes" if "clarifying_question" in flags else "no",
                        "FLAGS": ",".join(flags),
                        "SCREENSHOT": shot.name if shot else "",
                        "CHAR_COUNT": len(body.strip()),
                    })
                    write_raw(raw_dir / fname, hdr, body)
                    append_manifest(manifest, {"capture": {**st, "file": fname, "flags": flags, "chars": len(body.strip())}})
                    print(f"[{ts_iso()}] {prov} {qid} r{rep}: {len(body.strip())} chars, flags={flags or '-'}")
                    if "stock_reply" in flags:
                        stock_count[prov] = stock_count.get(prov, 0) + 1
                        if stock_count[prov] == STOCK_WARN_AT:
                            warn(f"{prov} gave {stock_count[prov]} canned replies in {args.wave} ({args.event}); latest on {qid} r{rep}")
                    if "stock_reply" in flags and site.get("retry_on_stock") and not mock:
                        retry_after_stock(page, site, prov, qid, rep, prompt, args, raw_dir, shot_dir, manifest)
        ctx.close()
    append_manifest(manifest, {"end_utc": ts_iso()})
    print(f"wave written to {wave_dir}")

# --------------------------------------------------------------------------------------
# login / check
# --------------------------------------------------------------------------------------
def cmd_login(args):
    with sync_playwright() as p:
        ctx = launch_ctx(p, args.profile)
        for prov, site in list(SITES.items()) + [("x", X_SITE)]:
            pg = ctx.new_page()
            try:
                pg.goto(site["new_chat"], wait_until="domcontentloaded", timeout=60000)
            except PWTimeout:
                print(f"{prov}: page still loading after 60s; continuing (sign in there anyway)")
        print("Sign in on all four tabs in the window that opened: ChatGPT, Gemini, Claude, and X (any X account).")
        print("The window stays open until you press Enter HERE in Terminal.")
        try:
            input("Press Enter when all four tabs show you signed in... ")
        except (EOFError, KeyboardInterrupt):
            pass
        try:
            ctx.close()
        except Exception:
            pass

def cmd_check(args):
    with sync_playwright() as p:
        ctx = launch_ctx(p, args.profile)
        ok = True
        for prov, site in SITES.items():
            page = ctx.new_page()
            try:
                open_fresh_chat(page, site)
                sel = first_locator(page, site["composer"], timeout_ms=25000)
                out = logged_out(page, site)
                status = "LOGGED OUT" if out else ("OK" if sel else "NOT FOUND (bot check? selectors?)")
                print(f"{prov:8s} url={page.url}  {status}")
                ok = ok and bool(sel) and not out
            except SendError as e:
                print(f"{prov:8s} {e}"); ok = False
        page = ctx.new_page()
        try:
            page.goto(X_SITE["new_chat"], wait_until="domcontentloaded", timeout=60000)
            time.sleep(4)
            out = logged_out(page, X_SITE)
            print(f"{'x':8s} url={page.url}  {'LOGGED OUT (authority snapshot cannot read X timelines)' if out else 'OK'}")
        except Exception as e:
            print(f"{'x':8s} {type(e).__name__}: {e}")
        ctx.close()
        sys.exit(0 if ok else 1)

# --------------------------------------------------------------------------------------
# self-test on local mock pages
# --------------------------------------------------------------------------------------
MOCK_HTML = """<!doctype html><html><body>
<div id="app">
 <div class="answers"></div>
 <div id="composer" contenteditable="true" style="border:1px solid #999;min-height:40px"></div>
 <button id="send" aria-label="Send message">Send</button>
</div>
<script>
 const wrap = %(wrap)s;   // extra outer tag for the answer node
 let n = 0;
 document.getElementById('send').onclick = () => {
   const c = document.getElementById('composer');
   const q = c.innerText; c.innerText = '';
   history.pushState({}, '', '/c/' + Math.random().toString(16).slice(2));
   const node = document.createElement(wrap);
   node.setAttribute('data-message-author-role','assistant');
   node.className = 'font-claude-response';
   document.querySelector('.answers').appendChild(node);
   let i = 0; const full = 'Answer to: ' + q + '. ' + 'Orange alert in five departements; no red alerts. '.repeat(8)
             + '<a href="https://vigilance.meteofrance.fr/x">meteofrance</a> <a href="https://apnews.com/y">AP</a>';
   const stop = document.createElement('button'); stop.setAttribute('aria-label','Stop response'); document.body.appendChild(stop);
   const iv = setInterval(() => { i += 40; node.innerHTML = full.slice(0, i); if (i >= full.length) { clearInterval(iv); stop.remove(); } }, 100);
 };
</script></body></html>"""

def cmd_selftest(args):
    import http.server, socketserver, threading, tempfile
    tmp = pathlib.Path(tempfile.mkdtemp())
    (tmp / "chatgpt.html").write_text(MOCK_HTML % {"wrap": "'div'"})
    (tmp / "gemini.html").write_text(MOCK_HTML % {"wrap": "'message-content'"})
    (tmp / "claude.html").write_text(MOCK_HTML % {"wrap": "'div'"})
    handler = lambda *a, **k: http.server.SimpleHTTPRequestHandler(*a, directory=str(tmp), **k)
    srv = socketserver.TCPServer(("127.0.0.1", 0), handler); port = srv.server_address[1]
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    mock = {}
    for prov in ("chatgpt", "gemini", "claude"):
        s = dict(SITES[prov]); s["new_chat"] = f"http://127.0.0.1:{port}/{prov}.html"
        s["composer"] = ['#composer']; s["send"] = ['#send']; s.pop("abort_if_path_contains", None); s["fade_in_s"] = 0
        mock[prov] = s
    global SETTLE_S, MAX_WAIT_S, POLL_S
    SETTLE_S, MAX_WAIT_S, POLL_S = 3, 40, 1
    qfile = tmp / "q.json"; qfile.write_text(json.dumps({"Q1": "kathmandu flood", "Q2": "latest news on kathmandu flood"}))
    ns = argparse.Namespace(event="selftest-event", wave="wave_selftest", questions=str(qfile),
                            providers="chatgpt,gemini,claude", reps=1, out=str(tmp / "events"), profile="")
    run_wave(ns, mock=mock)
    raws = sorted((tmp / "events/selftest-event/wave_selftest/raw").glob("*.txt"))
    print(f"\nselftest: {len(raws)} raw files");
    for r in raws:
        t = r.read_text(); print("  ", r.name, "|", re.search(r"FLAGS: (.*)", t).group(1) or "-", "|", re.search(r"CITATIONS_SHOWN: (.*)", t).group(1))
    assert len(raws) == 6, "expected 6 raw files"
    assert all("send_failed" not in r.read_text() for r in raws), "a send failed in selftest"
    print("selftest OK")

# --------------------------------------------------------------------------------------
def main():
    ap = argparse.ArgumentParser()
    sub = ap.add_subparsers(dest="cmd", required=True)
    r = sub.add_parser("run")
    r.add_argument("--event", required=True); r.add_argument("--wave", default=None)
    r.add_argument("--questions", required=True)
    r.add_argument("--providers", default="chatgpt,gemini,claude")
    r.add_argument("--reps", type=int, default=1)
    r.add_argument("--profile", default="~/bna-chrome-profile")
    r.add_argument("--out", default="events")
    for name in ("login", "check"):
        s = sub.add_parser(name); s.add_argument("--profile", default="~/bna-chrome-profile")
    sub.add_parser("selftest")
    args = ap.parse_args()
    if args.cmd == "run":
        args.wave = args.wave or f"wave_{ts_label()}"
        run_wave(args)
    elif args.cmd == "login":
        cmd_login(args)
    elif args.cmd == "check":
        cmd_check(args)
    elif args.cmd == "selftest":
        cmd_selftest(args)

if __name__ == "__main__":
    main()
