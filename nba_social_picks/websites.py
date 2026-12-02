"""Free, keyless sources from the master sheet: betting sites, news search, and prediction markets.

How sites are found without a search engine:
  1. each site's NBA listing page is read and any link naming both teams is followed;
  2. Bing News RSS is searched for "<away> vs <home> prediction" to catch sites not listed below.
Only lines after pick words ("Pick:", "Best bet", "Prediction:", "ATS lean", ...) are read, so odds
tables are not mistaken for picks. An article that does not mention the game's date is dropped.
"""
import html as htmllib
import re
from concurrent.futures import ThreadPoolExecutor
from datetime import date
from urllib.parse import urljoin, urlparse, quote_plus

import requests

from extract import Prediction, extract
from teams import aliases

BROWSER_UA = ("Mozilla/5.0 (Linux; Android 14) AppleWebKit/537.36 (KHTML, like Gecko) "
              "Chrome/126.0 Mobile Safari/537.36")
H = {"User-Agent": BROWSER_UA, "Accept-Language": "en-US,en;q=0.9"}
TIMEOUT = 15

# name -> NBA listing page (from the master sheet)
SITES = {
    "Athlon Sports": "https://athlonsports.com/nba",
    "SportsbookReview": "https://www.sportsbookreview.com/picks/nba/",
    "Sports Illustrated": "https://www.si.com/betting",
    "Covers": "https://www.covers.com/nba",
    "Bleacher Nation": "https://www.bleachernation.com/picks/",
    "Dimers": "https://www.dimers.com/nba/news",
    "BangTheBook": "https://bangthebook.com/",
    "Doc's Sports": "https://www.docsports.com/free-picks/nba/",
    "CappersPicks": "https://www.capperspicks.com/free-picks/nba-basketball/",
    "CappersPicks AI": "https://www.capperspicks.com/free-picks/ai/",
    "Picks and Parlays": "https://picksandparlays.net/free-picks/nba",
    "Lineups": "https://www.lineups.com/articles/",
    "LasVegasSportsBetting": "https://lasvegassportsbetting.com/",
    "SportsGambler": "https://www.sportsgambler.com/betting-tips/basketball/",
    "Sports Mole": "https://www.sportsmole.co.uk/basketball/",
    "ATS.io": "https://ats.io/nba/",
    "Pick Dawgz": "https://pickdawgz.com/nba-picks/",
    "Squawka": "https://www.squawka.com/ca/news/nba/",
    "TheSpread": "https://www.thespread.com/nba-articles/",
    "Pickswise": "https://www.pickswise.com/nba/picks/",
    "FanDuel Research": "https://www.fanduel.com/research/nba",
    "Action Network": "https://www.actionnetwork.com/nba",
    "BettingPros": "https://www.bettingpros.com/nba/",
    "VSiN": "https://vsin.com/nba/",
    "Tony's Picks": "https://www.tonyspicks.com/",
    "ThePlayoffs.news": "https://theplayoffs.news/en/",
    "Wunderdog": "https://www.wunderdog.com/nba/computer-picks",
    "Fox PHL Gambler (iHeart)": "https://foxphlgambler.iheart.com/",
    "oddschecker": "https://www.oddschecker.com/us/picks-parlays/basketball/nba",
    "Sportskeeda": "https://www.sportskeeda.com/basketball",
    "NBC Sports Betting": "https://www.nbcsports.com/betting/nba",
    "RotoWire": "https://www.rotowire.com/betting/nba/",
    "WagerTalk": "https://www.wagertalk.com/free-sports-picks/nba",
    "Sports Betting Dime": "https://www.sportsbettingdime.com/nba/",
    "Fox Sports": "https://www.foxsports.com/nba",
    "RG.org": "https://rg.org/news",
}
SKIP_DOMAINS = ("citrixnews.cz",)  # copies of other sites

MARKERS = re.compile(
    r"(our pick|the pick|\bpick:|pick ats|ats pick|ats lean|\blean:|best bet|prediction:|score prediction|"
    r"final score|projected score|predicted score|moneyline pick|total pick|pick ou|our prediction|"
    r"winner pick|total prediction|spread pick|\bplay:|we like|i like|i'm taking|take the|lean(ing)? (on|towards)|"
    r"model (likes|is going|projects)|computer predicts|ai likes)", re.I)
WINPROB = re.compile(r"(\d{1,2}(?:\.\d)?)\s?%\s*(?:win probability|chance (?:of winning|to win))", re.I)


def _get(url):
    r = requests.get(url, headers=H, timeout=TIMEOUT, allow_redirects=True)
    r.raise_for_status()
    return r.text


def page_text(raw):
    raw = re.sub(r"(?is)<(script|style|noscript|svg|nav|footer)[^>]*>.*?</\1>", " ", raw)
    raw = re.sub(r"(?i)<br\s*/?>|</(p|div|li|h\d|tr|td|th)>", "\n", raw)
    txt = htmllib.unescape(re.sub(r"<[^>]+>", " ", raw))
    return re.sub(r"[ \t]+", " ", re.sub(r"\n\s*\n+", "\n", txt)).strip()


def _names(code):
    return [a.lower() for a in aliases(code) if not a.isupper()] + [code.lower()]


def _game_links(raw, base, away, home):
    found = []
    for m in re.finditer(r'<a\b[^>]*href="([^"#]+)"[^>]*>(.*?)</a>', raw, re.I | re.S):
        href, label = m.group(1), re.sub(r"<[^>]+>", " ", m.group(2))
        blob = (href + " " + label).lower().replace("-", " ")
        if any(n in blob for n in _names(away)) and any(n in blob for n in _names(home)):
            url = urljoin(base, href)
            if urlparse(url).scheme.startswith("http") and url not in found:
                found.append(url)
    return found[:2]


def _date_ok(text, d: date):
    m = d.strftime("%B")
    pats = [f"{m} {d.day}", f"{m[:3]}. {d.day}", f"{m[:3]} {d.day}", f"{d.month}/{d.day}/",
            f"{d.month}/{d.day} ", d.isoformat(), f"{d.day} {m}", f"{m}, {d.day}"]
    t = text[:6000]
    return any(p in t for p in pats)


def read_article(text, away, home) -> Prediction:
    """Merge what the pick lines say: first side, first total, first score, any win %."""
    out = Prediction()
    for m in MARKERS.finditer(text):
        snippet = text[m.start(): m.start() + 220]
        p = extract(snippet, away, home)
        if p.side and not out.side:
            out.side, out.market, out.line = p.side, p.market, p.line
        if p.total_lean and not out.total_lean:
            out.total_lean, out.total_line = p.total_lean, p.total_line
        if p.score and not out.score:
            out.score = p.score
    for m in WINPROB.finditer(text):
        before = text[max(0, m.start() - 80): m.start()]
        for code in (away, home):
            if any(n in before.lower() for n in _names(code)):
                out.notes.append(f"{code} win {m.group(1)}%")
                break
        if out.notes:
            break
    out.relevant = bool(out.side or out.total_lean or out.score or out.notes)
    return out


def _from_site(name, listing, away, home, d, log):
    try:
        raw = _get(listing)
    except Exception as e:
        log(f"{name}: listing not reachable ({e.__class__.__name__})")
        return []
    links = _game_links(raw, listing, away, home)
    if not links:
        log(f"{name}: no article for this game on its NBA page")
        return []
    return [(name, u) for u in links]


def _bing_links(away, home, log):
    a, h = aliases(away)[0], aliases(home)[0]
    urls = []
    for q in [f"{a} vs {h} prediction", f"{a} {h} pick odds", f"{a} vs {h} best bet"]:
        try:
            rss = _get(f"https://www.bing.com/news/search?q={quote_plus(q)}&format=rss&count=30")
        except Exception as e:
            log(f"bing news: failed ({e.__class__.__name__})")
            continue
        for link in re.findall(r"<link>(.*?)</link>", rss):
            link = htmllib.unescape(link)
            m = re.search(r"[?&]url=([^&]+)", link)  # bing wraps the real address
            if m:
                from urllib.parse import unquote
                link = unquote(m.group(1))
            if "bing.com" not in link and link not in urls:
                urls.append(link)
    log(f"bing news: {len(urls)} article links")
    return urls


def site_name(url):
    host = urlparse(url).netloc.replace("www.", "")
    for name, listing in SITES.items():
        if urlparse(listing).netloc.replace("www.", "") == host:
            return name
    return host


def websites(away, home, d: date, log=print):
    jobs = []
    with ThreadPoolExecutor(16) as ex:
        for res in ex.map(lambda kv: _from_site(kv[0], kv[1], away, home, d, log), SITES.items()):
            jobs += res
    seen = {u for _, u in jobs}
    for u in _bing_links(away, home, log):
        if u not in seen and not any(s in u for s in SKIP_DOMAINS):
            jobs.append((site_name(u), u))
            seen.add(u)

    def read(job):
        name, url = job
        try:
            text = page_text(_get(url))
        except Exception as e:
            return None, f"{name}: article not reachable ({e.__class__.__name__})"
        if not _date_ok(text, d):
            return None, f"{name}: article is not about {d:%b %d} - skipped"
        p = read_article(text, away, home)
        if not p.relevant:
            return None, f"{name}: article found, no pick in it"
        return (name, url, p), None

    rows = []
    with ThreadPoolExecutor(16) as ex:
        for row, msg in ex.map(read, jobs):
            if msg:
                log(msg)
            if row:
                rows.append(row)
    log(f"websites: {len(rows)} articles with a pick (of {len(jobs)} opened)")
    return rows


# ---------------------------------------------------------------- prediction markets (free, no key)
def polymarket(away, home, d: date, log=print):
    slug = f"nba-{away.lower()}-{home.lower()}-{d.isoformat()}"
    try:
        ev = requests.get("https://gamma-api.polymarket.com/events", params={"slug": slug},
                          headers=H, timeout=TIMEOUT).json()
    except Exception as e:
        log(f"polymarket: failed ({e.__class__.__name__})")
        return []
    import json
    rows = []
    for e in ev or []:
        for m in e.get("markets", []):
            q = m.get("question", "")
            if "spread" in q.lower() or "o/u" in q.lower() or ":" in q:
                continue  # keep the plain winner market
            try:
                outs, prices = json.loads(m["outcomes"]), json.loads(m["outcomePrices"])
            except Exception:
                continue
            best = max(zip(outs, map(float, prices)), key=lambda x: x[1])
            p = Prediction(relevant=True, market="moneyline")
            code = away if any(n in best[0].lower() for n in _names(away)) else home
            p.side = code
            p.notes.append(f"{code} win {best[1] * 100:.0f}%")
            rows.append(("Polymarket", f"https://polymarket.com/event/{slug}", p))
            break
    log(f"polymarket: {'found' if rows else 'no market for ' + slug}")
    return rows


def kalshi(away, home, d: date, log=print):
    ticker = f"KXNBAGAME-{d:%y}{d.strftime('%b').upper()}{d.day:02d}{away}{home}"
    try:
        j = requests.get("https://api.elections.kalshi.com/trade-api/v2/markets",
                         params={"event_ticker": ticker}, headers=H, timeout=TIMEOUT).json()
    except Exception as e:
        log(f"kalshi: failed ({e.__class__.__name__})")
        return []
    def cents(m, k):
        v = m.get(k)
        if v in (None, "", 0) and m.get(k + "_dollars") not in (None, ""):
            v = float(m[k + "_dollars"]) * 100
        return float(v or 0)

    best = None
    for m in j.get("markets", []):
        bid, ask = cents(m, "yes_bid"), cents(m, "yes_ask")
        price = (bid + ask) / 2 if bid and ask else cents(m, "last_price") or bid or ask
        team = m.get("yes_sub_title") or m.get("subtitle") or m.get("ticker", "")
        if price and (best is None or price > best[1]):
            best = (team, round(price))
    if not best:
        log(f"kalshi: no market for {ticker}")
        return []
    code = away if any(n in best[0].lower() for n in _names(away)) or best[0].upper().endswith(away) else home
    p = Prediction(relevant=True, side=code, market="moneyline", notes=[f"{code} win {best[1]}%"])
    log("kalshi: found")
    return [("Kalshi", f"https://kalshi.com/markets/kxnbagame/{ticker.lower()}", p)]
