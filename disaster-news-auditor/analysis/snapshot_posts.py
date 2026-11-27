"""Posts embedded in saved authority pages.
A saved web page can embed a copy of the authority's X feed. Its text shows relative times ("19h") that depend on
when the page itself was last rebuilt, which can be hours before we saved it. The post id (an X 'snowflake') holds
the exact posting time, so we read that instead and link the post itself."""
import re, datetime

POST_RE = re.compile(r"@(\w+)\n·\n([^\n]+?) (\d{15,20})\n(.*?)(?=\n\s*Reply on (?:Twitter|X) \3)", re.S)

def snowflake_utc(post_id):
    ms = (int(post_id) >> 22) + 1288834974657
    return datetime.datetime.fromtimestamp(ms / 1000, datetime.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")

def embedded_posts(text):
    """[{handle, id, posted_utc, url, text, start, end}] for each X post embedded in a saved page's text."""
    out = []
    for m in POST_RE.finditer(text or ""):
        body = re.sub(r"\n\s*(Show Thread|Twitter feed (video|image)\.?)\s*", "\n", m.group(4)).strip()
        out.append(dict(handle=m.group(1), id=m.group(3), posted_utc=snowflake_utc(m.group(3)),
                        url=f"https://x.com/{m.group(1)}/status/{m.group(3)}", text=body, start=m.start(), end=m.end()))
    return out

def annotate(text):
    """The same page text with each embedded post's relative time replaced by its exact posting time."""
    return POST_RE.sub(lambda m: f"@{m.group(1)}\n·\nposted {snowflake_utc(m.group(3))} (X post {m.group(3)}, shown on this page)\n{m.group(4)}", text or "")
