# NBA social picks collector

Reads Reddit, Bluesky, X and YouTube for one NBA game and pulls out every prediction it can find:
side, spread or moneyline, Over/Under, projected score. Writes a CSV sorted by engagement and
prints a tally.

## Run

```
pip install requests youtube-transcript-api
cp .env.example .env      # add the keys you have
python run.py Nuggets 76ers
python run.py DEN PHI --only reddit,bluesky --hours 24
```

Away team first, home team second. Nicknames, cities and codes all work.

## What each platform needs

| Platform | Key | Cost |
| --- | --- | --- |
| Reddit | script app at reddit.com/prefs/apps | free |
| Bluesky | app password | free |
| YouTube | YouTube Data API v3 key | free (10,000 units/day, a search costs 100) |
| X | Bearer token, pay-per-use credits | ~$0.005 per post read; X_MAX_POSTS caps it |

A platform without a key is skipped. One platform failing does not stop the others.

## What it reads on Reddit

Posts in r/sportsbook, r/NBA_Bets and r/sportsbetting that name both teams, plus every comment in
today's r/sportsbook NBA Daily and Pick of the Day threads.

## Limits

- The parser reads plain text. Sarcasm, parlays of several games and picks in images are missed or
  misread; check the `text` and `url` columns before trusting a row.
- `python test_extract.py` runs the parser checks offline.
- The API calls were written against each platform's public docs but not run live here (no network
  in the build environment). Expect one or two small fixes on the first real run.
