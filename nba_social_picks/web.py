"""Phone-friendly web page for the collector. Pick two teams, tap Run, read the picks.

Render starts this with `python web.py`. Set ACCESS_KEY so only you can run it (each X run costs money).
Open:  https://<your-service>.onrender.com/?key=<ACCESS_KEY>
"""
import html
import os
from collections import Counter
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import parse_qs, urlparse

from datetime import date, datetime, timedelta, timezone

from collectors import ALL
from websites import kalshi, polymarket, websites
from extract import extract
from teams import TEAMS

CSS = """
body{font-family:-apple-system,system-ui,sans-serif;margin:0;padding:12px;background:#f6f6f4;color:#222}
h1{font-size:20px;margin:4px 0 12px}
form{display:flex;gap:6px;flex-wrap:wrap;margin-bottom:12px}
select,button{font-size:16px;padding:8px;border-radius:8px;border:1px solid #bbb;background:#fff}
button{background:#1d4ed8;color:#fff;border:0}
.tally{background:#fff;border-radius:10px;padding:10px;margin-bottom:10px;font-size:15px}
.card{background:#fff;border-radius:10px;padding:10px;margin-bottom:8px;font-size:14px}
.pick{font-weight:600;font-size:15px}
.meta{color:#666;font-size:12px;margin:4px 0}
.txt{color:#333}
a{color:#1d4ed8}
.log{color:#888;font-size:12px;white-space:pre-wrap}
"""


def options(selected):
    return "".join(
        f'<option value="{c}"{" selected" if c == selected else ""}>{n[0]}</option>'
        for c, n in sorted(TEAMS.items(), key=lambda kv: kv[1][0])
    )


def page(body, key, away="DEN", home="PHI"):
    return f"""<!doctype html><html><head><meta name="viewport" content="width=device-width,initial-scale=1">
<title>NBA social picks</title><style>{CSS}</style></head><body>
<h1>NBA social picks</h1>
<form action="/run"><input type="hidden" name="key" value="{html.escape(key)}">
<select name="away">{options(away)}</select><span style="align-self:center">@</span>
<select name="home">{options(home)}</select>
<select name="hours"><option>12</option><option selected>24</option><option>36</option></select>
<input type="date" name="date" style="font-size:16px;padding:6px;border-radius:8px;border:1px solid #bbb">
<button>Run</button></form>{body}
<p class="log">Away team first. Date is the US game date (blank = today in the US). A run takes 1-2 minutes. Websites, markets, Reddit and Bluesky need no keys; YouTube and X need keys.</p>
</body></html>"""


def us_today():
    return (datetime.now(timezone.utc) - timedelta(hours=5)).date()  # NBA dates are US Eastern


def fmt(pr):
    bits = []
    if pr.side:
        bits.append(f"{pr.side} {pr.market or ''} {'' if pr.line is None else f'{pr.line:+g}'}".strip())
    if pr.total_lean:
        bits.append(f"{pr.total_lean} {'' if pr.total_line is None else f'{pr.total_line:g}'}".strip())
    if pr.score:
        bits.append(pr.score)
    bits += pr.notes[:1] if pr.notes and "win" in pr.notes[0] else []
    return " | ".join(bits) or "mentions game"


def run(away, home, hours, d):
    logs, rows = [], []  # rows: (kind, source, author, url, engagement, text, pred)
    for name, url, pr in polymarket(away, home, d, logs.append) + kalshi(away, home, d, logs.append):
        rows.append(("Market", name, "", url, 10**9, "", pr))
    try:
        for name, url, pr in websites(away, home, d, logs.append):
            rows.append(("Website", name, "", url, 10**6, "", pr))
    except Exception as e:
        logs.append(f"websites: failed - {e}")
    for name, fn in ALL.items():
        try:
            for p in fn(away, home, hours, log=logs.append):
                pr = extract(p.text, away, home)
                if pr.relevant:
                    rows.append((p.platform, p.source, p.author, p.url, p.engagement, p.text, pr))
        except Exception as e:
            logs.append(f"{name}: failed - {e}")

    # ---- totals: what each source said, grouped
    def label(r):
        return r[1] if r[0] in ("Market", "Website") else f"{r[0]} @{r[2]}"
    groups = {f"{away} to win / cover": [], f"{home} to win / cover": [], "Over": [], "Under": []}
    for r in rows:
        pr = r[6]
        extra = f" ({pr.line:+g})" if pr.line is not None else (" (ML)" if pr.market == "moneyline" else "")
        if pr.side == away:
            groups[f"{away} to win / cover"].append(label(r) + extra)
        elif pr.side == home:
            groups[f"{home} to win / cover"].append(label(r) + extra)
        if pr.total_lean:
            groups[pr.total_lean].append(label(r) + ("" if pr.total_line is None else f" ({pr.total_line:g})"))
    scores = [f"{label(r)}: {r[6].score}" for r in rows if r[6].score]
    probs = [f"{label(r)}: {n}" for r in rows for n in r[6].notes if " win " in n]

    out = [f'<div class="tally"><b>{away} @ {home}, {d:%b %d}</b><br>{len(rows)} sources/posts with a pick</div>']
    out.append('<div class="tally"><b>TOTAL - who said what</b>')
    for g, items in groups.items():
        out.append(f"<br><br><b>{html.escape(g)}: {len(items)}</b><br>" + html.escape(", ".join(items) or "-"))
    if probs:
        out.append("<br><br><b>Win probabilities</b><br>" + html.escape(" · ".join(probs)))
    if scores:
        out.append("<br><br><b>Projected scores</b><br>" + html.escape(" · ".join(scores)))
    out.append("</div>")

    rows.sort(key=lambda r: -r[4])
    for kind, src, author, url, eng, text, pr in rows[:300]:
        meta = f"{kind} · {src}" + (f" · {author} · {eng} likes" if kind not in ("Market", "Website") else "")
        out.append(
            f'<div class="card"><div class="pick">{html.escape(fmt(pr))}</div>'
            f'<div class="meta">{html.escape(meta)} · <a href="{html.escape(url)}">open</a></div>'
            + (f'<div class="txt">{html.escape(text[:280])}</div>' if text else "") + "</div>"
        )
    out.append('<div class="log">' + html.escape("\n".join(logs)) + "</div>")
    for line in logs:  # also to Render logs, for debugging
        print("LOG", line, flush=True)
    for g, items in groups.items():
        print("TOTAL", g, len(items), "|", ", ".join(items), flush=True)
    print("SCORES", " · ".join(scores), "| PROBS", " · ".join(probs), flush=True)
    return "".join(out)


class Handler(BaseHTTPRequestHandler):
    def _send(self, code, body):
        b = body.encode()
        self.send_response(code)
        self.send_header("Content-Type", "text/html; charset=utf-8")
        self.send_header("Content-Length", str(len(b)))
        self.end_headers()
        self.wfile.write(b)

    def do_GET(self):
        u = urlparse(self.path)
        q = {k: v[0] for k, v in parse_qs(u.query).items()}
        if u.path == "/healthz":
            return self._send(200, "ok")
        if u.path == "/robots.txt":
            return self._send(200, "User-agent: *\nAllow: /\n")
        need = os.getenv("ACCESS_KEY", "")
        key = q.get("key", "")
        if not need or key != need:
            return self._send(403, "<h3>Add ?key=YOUR_ACCESS_KEY to the address.</h3>")
        if u.path == "/run":
            away, home = q.get("away", "DEN"), q.get("home", "PHI")
            if away not in TEAMS or home not in TEAMS or away == home:
                return self._send(400, page("<p>Pick two different teams.</p>", key))
            hours = int(q.get("hours", "24")) if q.get("hours", "24").isdigit() else 24
            try:
                d = date.fromisoformat(q.get("date", "")) if q.get("date") else us_today()
            except ValueError:
                d = us_today()
            return self._send(200, page(run(away, home, min(hours, 72), d), key, away, home))
        return self._send(200, page("", key))

    def log_message(self, *a):
        pass


if __name__ == "__main__":
    port = int(os.getenv("PORT", "10000"))
    print(f"listening on {port}")
    ThreadingHTTPServer(("0.0.0.0", port), Handler).serve_forever()
