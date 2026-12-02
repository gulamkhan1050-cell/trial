"""Phone-friendly web page for the collector. Pick two teams, tap Run, read the picks.

Render starts this with `python web.py`. Set ACCESS_KEY so only you can run it (each X run costs money).
Open:  https://<your-service>.onrender.com/?key=<ACCESS_KEY>
"""
import html
import os
from collections import Counter
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import parse_qs, urlparse

from collectors import ALL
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
<button>Run</button></form>{body}
<p class="log">Away team first. A run takes up to a minute. Reddit, Bluesky and YouTube are free; X is capped by X_MAX_POSTS.</p>
</body></html>"""


def run(away, home, hours):
    logs, posts = [], []
    for name, fn in ALL.items():
        try:
            posts += fn(away, home, hours, log=logs.append)
        except Exception as e:
            logs.append(f"{name}: failed - {e}")
    rows = []
    for p in posts:
        pr = extract(p.text, away, home)
        if pr.relevant:
            rows.append((p, pr))
    rows.sort(key=lambda r: -r[0].engagement)

    sides = Counter(pr.side for _, pr in rows if pr.side)
    totals = Counter(pr.total_lean for _, pr in rows if pr.total_lean)
    plat = Counter(p.platform for p, _ in rows)
    out = [f'<div class="tally"><b>{away} @ {home}</b>: {len(rows)} posts with a pick (of {len(posts)} read)<br>'
           f'Side: {dict(sides) or "-"}<br>Total: {dict(totals) or "-"}<br>By platform: {dict(plat) or "-"}</div>']
    for p, pr in rows[:300]:
        bits = []
        if pr.side:
            bits.append(f"{pr.side} {pr.market or ''} {'' if pr.line is None else f'{pr.line:+g}'}".strip())
        if pr.total_lean:
            bits.append(f"{pr.total_lean} {'' if pr.total_line is None else f'{pr.total_line:g}'}".strip())
        if pr.score:
            bits.append(pr.score)
        out.append(
            f'<div class="card"><div class="pick">{html.escape(" | ".join(bits) or "mentions game")}</div>'
            f'<div class="meta">{html.escape(p.platform)} · {html.escape(p.source)} · {html.escape(p.author)} · '
            f'{p.engagement} likes · <a href="{html.escape(p.url)}">open</a></div>'
            f'<div class="txt">{html.escape(p.text[:280])}</div></div>'
        )
    out.append('<div class="log">' + html.escape("\n".join(logs)) + "</div>")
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
        need = os.getenv("ACCESS_KEY", "")
        key = q.get("key", "")
        if not need or key != need:
            return self._send(403, "<h3>Add ?key=YOUR_ACCESS_KEY to the address.</h3>")
        if u.path == "/run":
            away, home = q.get("away", "DEN"), q.get("home", "PHI")
            if away not in TEAMS or home not in TEAMS or away == home:
                return self._send(400, page("<p>Pick two different teams.</p>", key))
            hours = int(q.get("hours", "24")) if q.get("hours", "24").isdigit() else 24
            return self._send(200, page(run(away, home, min(hours, 72)), key, away, home))
        return self._send(200, page("", key))

    def log_message(self, *a):
        pass


if __name__ == "__main__":
    port = int(os.getenv("PORT", "10000"))
    print(f"listening on {port}")
    ThreadingHTTPServer(("0.0.0.0", port), Handler).serve_forever()
