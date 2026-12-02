"""One function per platform. Each returns a list of Post. A platform with no key is skipped, not failed.

Keys come from environment variables (see .env.example). Nothing here posts, likes or writes anything:
every call is a read.
"""
import os
import time
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone

import requests

from teams import aliases

UA = "nba-social-picks/1.0 (personal research script)"
TIMEOUT = 20


@dataclass
class Post:
    platform: str
    source: str        # subreddit, channel, handle...
    author: str
    url: str
    created: str
    text: str
    engagement: int = 0


def _since(hours: int) -> datetime:
    return datetime.now(timezone.utc) - timedelta(hours=hours)


def _query_words(away: str, home: str) -> tuple[str, str]:
    """Short names people actually type: 'Nuggets', 'Sixers'..."""
    a = [x for x in aliases(away) if not x.isupper()][:2]
    h = [x for x in aliases(home) if not x.isupper()][:2]
    return a, h


# ---------------------------------------------------------------- Reddit
def reddit(away, home, hours=36, log=print):
    cid, secret = os.getenv("REDDIT_CLIENT_ID"), os.getenv("REDDIT_CLIENT_SECRET")
    if cid and secret:
        tok = requests.post(
            "https://www.reddit.com/api/v1/access_token",
            auth=(cid, secret), data={"grant_type": "client_credentials"},
            headers={"User-Agent": UA}, timeout=TIMEOUT,
        ).json()["access_token"]
        H = {"Authorization": f"bearer {tok}", "User-Agent": UA}
        base, sfx = "https://oauth.reddit.com", ""
    else:
        # No key: Reddit's public .json pages. Lower limits and Reddit may block server IPs.
        log("reddit: no key, using public read access")
        H = {"User-Agent": UA}
        base, sfx = "https://www.reddit.com", ".json"

    def get(path, **params):
        r = requests.get(f"{base}{path}{sfx}", headers=H, params=params, timeout=TIMEOUT)
        if r.status_code != 200:
            raise RuntimeError(f"HTTP {r.status_code} from Reddit (add REDDIT_CLIENT_ID/SECRET if this keeps happening)")
        return r.json()

    subs = os.getenv("REDDIT_SUBS", "sportsbook+NBA_Bets+sportsbetting")
    a, h = _query_words(away, home)
    q = f"({' OR '.join(a)}) ({' OR '.join(h)})"
    since = _since(hours).timestamp()
    out = []

    # 1) posts that name the game
    r = get(f"/r/{subs}/search", q=q, restrict_sr=1, sort="new", t="week", limit=100)
    threads = []
    for c in r.get("data", {}).get("children", []):
        d = c["data"]
        if d["created_utc"] < since:
            continue
        threads.append(d["id"])
        out.append(Post("Reddit", "r/" + d["subreddit"], d["author"], "https://reddit.com" + d["permalink"],
                        datetime.fromtimestamp(d["created_utc"], timezone.utc).isoformat(),
                        d["title"] + "\n" + d.get("selftext", ""), d.get("score", 0)))

    # 2) today's daily threads (r/sportsbook NBA daily, Pick of the Day): read every comment
    for dq in ["NBA Daily", "Pick of the Day"]:
        r = get("/r/sportsbook/search", q=f'title:"{dq}"', restrict_sr=1, sort="new", t="day", limit=3)
        threads += [c["data"]["id"] for c in r.get("data", {}).get("children", [])]

    seen = set()
    for tid in threads:
        if tid in seen:
            continue
        seen.add(tid)
        time.sleep(1)  # stay well under Reddit's rate limit
        data = get(f"/comments/{tid}", limit=500, depth=2)
        if not isinstance(data, list) or len(data) < 2:
            continue
        stack = list(data[1]["data"]["children"])
        while stack:
            c = stack.pop()
            if c.get("kind") != "t1":
                continue
            d = c["data"]
            out.append(Post("Reddit", "r/" + d["subreddit"], d.get("author", ""),
                            "https://reddit.com" + d.get("permalink", ""),
                            datetime.fromtimestamp(d["created_utc"], timezone.utc).isoformat(),
                            d.get("body", ""), d.get("score", 0)))
            rep = d.get("replies")
            if isinstance(rep, dict):
                stack += rep["data"]["children"]
    log(f"reddit: {len(out)} posts/comments")
    return out


# ---------------------------------------------------------------- Bluesky
def bluesky(away, home, hours=36, log=print):
    handle, pw = os.getenv("BSKY_HANDLE"), os.getenv("BSKY_APP_PASSWORD")
    if handle and pw:
        s = requests.post("https://bsky.social/xrpc/com.atproto.server.createSession",
                          json={"identifier": handle, "password": pw}, timeout=TIMEOUT).json()
        H = {"Authorization": f"Bearer {s['accessJwt']}"}
        host = "https://bsky.social"
    else:
        log("bluesky: no app password, using public read access")
        H, host = {"User-Agent": UA}, "https://public.api.bsky.app"
    a, h = _query_words(away, home)
    out, since = [], _since(hours).strftime("%Y-%m-%dT%H:%M:%SZ")
    for q in [f"{x} {y}" for x in a for y in h]:
        resp = requests.get(f"{host}/xrpc/app.bsky.feed.searchPosts", headers=H, timeout=TIMEOUT,
                            params={"q": q, "since": since, "limit": 100, "sort": "latest"})
        if resp.status_code != 200:
            raise RuntimeError(f"HTTP {resp.status_code} from Bluesky (add BSKY_HANDLE/BSKY_APP_PASSWORD if this keeps happening)")
        r = resp.json()
        for p in r.get("posts", []):
            rkey = p["uri"].rsplit("/", 1)[-1]
            out.append(Post("Bluesky", "bluesky", p["author"]["handle"],
                            f"https://bsky.app/profile/{p['author']['handle']}/post/{rkey}",
                            p["record"].get("createdAt", ""), p["record"].get("text", ""),
                            p.get("likeCount", 0) + p.get("repostCount", 0)))
    log(f"bluesky: {len(out)} posts")
    return out


# ---------------------------------------------------------------- X / Twitter
def x_twitter(away, home, hours=36, log=print):
    bearer = os.getenv("X_BEARER_TOKEN")
    if not bearer:
        log("x: skipped (set X_BEARER_TOKEN; X charges per post read)")
        return []
    cap = int(os.getenv("X_MAX_POSTS", "200"))  # cost guard: ~$0.005 per post read
    a, h = _query_words(away, home)
    q = (f"({' OR '.join(a)}) ({' OR '.join(h)}) "
         "(pick OR bet OR spread OR ML OR over OR under OR prediction OR lean OR units) -is:retweet lang:en")
    H = {"Authorization": f"Bearer {bearer}"}
    params = {"query": q, "max_results": min(100, cap), "start_time": _since(min(hours, 167)).strftime("%Y-%m-%dT%H:%M:%SZ"),
              "tweet.fields": "created_at,author_id,public_metrics", "expansions": "author_id",
              "user.fields": "username"}
    out, token = [], None
    while len(out) < cap:
        if token:
            params["next_token"] = token
        r = requests.get("https://api.x.com/2/tweets/search/recent", headers=H, params=params, timeout=TIMEOUT)
        if r.status_code != 200:
            log(f"x: HTTP {r.status_code} {r.text[:200]}")
            break
        j = r.json()
        users = {u["id"]: u["username"] for u in j.get("includes", {}).get("users", [])}
        for t in j.get("data", []):
            m = t.get("public_metrics", {})
            u = users.get(t["author_id"], t["author_id"])
            out.append(Post("X", "x.com", u, f"https://x.com/{u}/status/{t['id']}", t.get("created_at", ""),
                            t["text"], m.get("like_count", 0) + m.get("retweet_count", 0)))
        token = j.get("meta", {}).get("next_token")
        if not token:
            break
    log(f"x: {len(out)} posts (cap {cap})")
    return out[:cap]


# ---------------------------------------------------------------- YouTube
def youtube(away, home, hours=36, log=print):
    key = os.getenv("YOUTUBE_API_KEY")
    if not key:
        log("youtube: skipped (set YOUTUBE_API_KEY)")
        return []
    a, h = _query_words(away, home)
    r = requests.get("https://www.googleapis.com/youtube/v3/search", timeout=TIMEOUT, params={
        "key": key, "part": "snippet", "type": "video", "order": "date", "maxResults": 25,
        "q": f"{a[0]} vs {h[0]} prediction pick",
        "publishedAfter": _since(hours).strftime("%Y-%m-%dT%H:%M:%SZ")}).json()
    try:
        from youtube_transcript_api import YouTubeTranscriptApi  # optional
        yta = YouTubeTranscriptApi()
    except ImportError:
        yta = None
        log("youtube: transcripts off (pip install youtube-transcript-api to read what they say, not just titles)")
    out = []
    for it in r.get("items", []):
        vid, sn = it["id"]["videoId"], it["snippet"]
        text = sn["title"] + "\n" + sn.get("description", "")
        if yta:
            try:
                text += "\n" + " ".join(s.text for s in yta.fetch(vid))
            except Exception:
                pass
        out.append(Post("YouTube", sn["channelTitle"], sn["channelTitle"], f"https://youtu.be/{vid}",
                        sn["publishedAt"], text))
    log(f"youtube: {len(out)} videos")
    return out


ALL = {"reddit": reddit, "bluesky": bluesky, "x": x_twitter, "youtube": youtube}
