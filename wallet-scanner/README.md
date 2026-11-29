# Sharp Wallets: Polymarket sports wallet scanner

A home-screen web page listing Polymarket sports bets from wallets that pass every rule:

1. 300+ resolved sports markets
2. Profitable in that sport (falls back to all-sports P&L when the API shows fewer than 5 markets in that sport)
3. Positive net over its latest 10+ resolved markets (measured by whole days, so busy wallets cover more)
4. Not a bot: under 100K trades and no `bot` tag
5. Stake at least 3× its usual stake per market (usd spent / markets) and at least $1,000
6. Early: bought 6h+ before kickoff
7. Good price: market has moved +3¢ to +15¢ in its favour since entry

**Near** = fails exactly one rule. **Fade** = a lifetime sports loser (≤ −$25K) betting 3× its usual size before kickoff, so bet the other side.

All thresholds live in `config.json`.

## How it runs

`.github/workflows/wallet-scanner.yml` runs every 2 hours on GitHub: it runs `scan.mjs`, then publishes `site/` (page + `data.json`) to GitHub Pages. The vike API key lives only in the repository secret `VIKE_API_KEY`.

**Credit budget:** the vike key allows 400 credits a day (1 per call). Each run spends about 6 credits on the leaderboard (at most every 90 minutes) and the rest on wallet profiles, sharing today's remaining credits across the runs left today and keeping 20 in reserve. Wallets get rechecked only when they've traded since their last check.

## Setup (once)

1. Settings → Secrets and variables → Actions → New repository secret: `VIKE_API_KEY`.
2. Settings → Pages → Source: **GitHub Actions**.
3. Merge to `main` (scheduled workflows only run from the default branch), then run the workflow once from the Actions tab.
4. On iPhone, open `https://<user>.github.io/<repo>/` in Safari → Share → Add to Home Screen.

## Run locally

```
VIKE_API_KEY=vk_... BUDGET=25 node wallet-scanner/scan.mjs
```
