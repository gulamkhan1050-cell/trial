// Polymarket sports wallet scanner.
// Reads the vike.io Data API (key in env VIKE_API_KEY, never in the repo),
// finds sports wallets that pass every rule in config.json, and writes
// site/data.json for the home-screen page.
//
//   VIKE_API_KEY=vk_... node wallet-scanner/scan.mjs
//   BUDGET=25 ...   cap the vike credits this run may spend (testing)

import fs from 'node:fs';
import path from 'node:path';
import { fileURLToPath } from 'node:url';

const HERE = path.dirname(fileURLToPath(import.meta.url));
const CFG = JSON.parse(fs.readFileSync(path.join(HERE, 'config.json'), 'utf8'));
const STATE_PATH = process.env.STATE_PATH || path.join(HERE, '.state', 'state.json');
const OUT_PATH = process.env.OUT_PATH || path.join(HERE, 'site', 'data.json');
const KEY = process.env.VIKE_API_KEY;
const VIKE = 'https://data.vike.io/v1/polymarket';
const GAMMA = 'https://gamma-api.polymarket.com';

if (!KEY) {
  console.error('VIKE_API_KEY is not set');
  process.exit(1);
}

const now = Date.now();
const H = 3600e3;
const sleep = (ms) => new Promise((r) => setTimeout(r, ms));
const utc = (s) => (s ? Date.parse(/[zZ]|[+-]\d\d(:?\d\d)?$/.test(s) ? s.replace(' ', 'T').replace(/\+00$/, 'Z') : s + 'Z') : NaN);

// ---------- state ----------
let state = { pool: null, lastProfiled: {}, signals: {}, markets: {} };
try {
  state = { ...state, ...JSON.parse(fs.readFileSync(STATE_PATH, 'utf8')) };
} catch {}

// ---------- vike client with credit accounting ----------
let creditsUsed = 0;
let quotaRemaining = null;
let quotaReset = null;
let budgetSet = false;
let budget = process.env.BUDGET ? Number(process.env.BUDGET) : Infinity;

async function vike(route, params = {}) {
  if (creditsUsed >= budget) throw new Error('budget');
  const qs = new URLSearchParams(params).toString();
  const url = `${VIKE}${route}${qs ? '?' + qs : ''}`;
  for (let attempt = 0; attempt < 4; attempt++) {
    const res = await fetch(url, { headers: { 'X-API-KEY': KEY } });
    const rem = res.headers.get('x-vike-quota-remaining');
    if (rem != null) quotaRemaining = Number(rem);
    quotaReset = res.headers.get('x-vike-quota-reset') || quotaReset;
    if (!budgetSet && quotaRemaining != null) {
      budgetSet = true;
      setBudgetFromQuota();
    }
    if (res.status === 429) {
      const wait = Number(res.headers.get('retry-after') || 10);
      if (quotaRemaining === 0) throw new Error('quota exhausted for today');
      await sleep(Math.min(wait, 60) * 1000);
      continue;
    }
    if (res.status >= 500) {
      await sleep(2000 * (attempt + 1));
      continue;
    }
    creditsUsed++;
    const body = await res.json().catch(() => null);
    if (!res.ok) return { error: body?.error || res.status };
    return body;
  }
  return { error: 'retries exhausted' };
}

function setBudgetFromQuota() {
  if (process.env.BUDGET || quotaRemaining == null) return;
  const resetAt = quotaReset ? Date.parse(quotaReset + 'T00:00:00Z') : now + 24 * H;
  const hoursLeft = Math.max(0.5, (resetAt - now) / H);
  const runsLeft = Math.max(1, Math.ceil(hoursLeft / (24 / CFG.runsPerDay)));
  const spendable = Math.max(0, quotaRemaining - CFG.creditReserve);
  budget = creditsUsed + Math.floor(spendable / runsLeft);
}

// ---------- 1. candidate pool from the Sports leaderboard ----------
async function fetchBoard(sort, pages, stop) {
  const rows = [];
  for (let p = 0; p < pages; p++) {
    const page = await vike('/leaderboard', {
      category: 'Sports',
      window: 'all',
      sort,
      min_resolved: CFG.minResolvedMarkets,
      min_avg_usd: 20,
      limit: 50,
      offset: p * 50,
    });
    if (!Array.isArray(page)) break;
    rows.push(...page);
    if (page.length < 50 || (stop && stop(page[page.length - 1]))) break;
  }
  return rows;
}

async function refreshPool() {
  const pages = CFG.winnerPages + CFG.loserPages;
  // Refresh when the budget allows it (it carries fresh last_seen), else reuse.
  const age = state.pool ? now - Date.parse(state.pool.fetchedAt) : Infinity;
  if (age < 90 * 60e3) return false;
  const winners = await fetchBoard('realized_pnl', CFG.winnerPages, (r) => r.realized_pnl_usd <= 0);
  const losers = await fetchBoard('realized_pnl_asc', CFG.loserPages, (r) => r.realized_pnl_usd > CFG.fadeMaxLifetimePnlUsd);
  if (winners.length || losers.length) state.pool = { winners, losers, fetchedAt: new Date().toISOString() };
  return true;
}

const isBotRow = (r) => (r.tags || []).includes('bot') || r.trades_all >= CFG.maxLifetimeTrades;

function candidates() {
  const out = [];
  const add = (r, kind) => {
    if (isBotRow(r) || r.resolved_markets < CFG.minResolvedMarkets) return;
    if (utc(r.last_seen) < now - CFG.activeWithinHours * H) return;
    const prev = state.lastProfiled[r.proxy_wallet];
    const fresh = !prev || utc(r.last_seen) > Date.parse(prev);
    if (!fresh) return;
    out.push({ row: r, kind });
  };
  for (const r of state.pool?.winners || []) if (r.realized_pnl_usd > 0) add(r, 'winner');
  for (const r of state.pool?.losers || []) if (r.realized_pnl_usd <= CFG.fadeMaxLifetimePnlUsd) add(r, 'loser');
  // Biggest proven edge (either direction) first.
  out.sort((a, b) => Math.abs(b.row.realized_pnl_usd) - Math.abs(a.row.realized_pnl_usd));
  return out;
}

// ---------- 2. Polymarket market info (kickoff time, outcomes) ----------
async function loadMarkets(slugs) {
  const missing = [...new Set(slugs)].filter((s) => !(s in state.markets));
  for (let i = 0; i < missing.length; i += 20) {
    const chunk = missing.slice(i, i + 20);
    const qs = chunk.map((s) => 'slug=' + encodeURIComponent(s)).join('&');
    let rows = [];
    try {
      const res = await fetch(`${GAMMA}/markets?${qs}&limit=50`);
      if (res.ok) rows = await res.json();
    } catch {}
    const bySlug = Object.fromEntries((rows || []).map((m) => [m.slug, m]));
    for (const s of chunk) {
      const m = bySlug[s];
      let outcomes = null;
      try { outcomes = m && JSON.parse(m.outcomes); } catch {}
      state.markets[s] = m
        ? {
            kickoff: m.gameStartTime ? new Date(utc(m.gameStartTime)).toISOString() : null,
            question: m.question || null,
            eventSlug: m.events?.[0]?.slug || null,
            outcomes,
          }
        : { kickoff: null, question: null, eventSlug: null, outcomes: null };
    }
  }
}

// ---------- 3. evaluate one wallet ----------
function walletStats(p, row) {
  const sports = (p.category_breakdown || []).find((c) => c.category === 'Sports');
  // Net over the most recent resolved markets: walk the daily P&L back until it covers >= N markets.
  let last10Net = 0, last10Markets = 0;
  for (let i = (p.equity_curve || []).length - 1; i >= 0 && last10Markets < CFG.last10MinMarkets; i--) {
    last10Net += p.equity_curve[i].daily_pnl;
    last10Markets += p.equity_curve[i].markets;
  }
  const tags = [...(row.tags || []), ...(p.tags || []).map((t) => t.label)];
  return {
    sportsPnl: sports ? sports.realized_pnl_usd : row.realized_pnl_usd,
    sportsResolved: row.resolved_markets,
    resolvedAll: p.resolved_markets,
    tradesAll: p.trades_all,
    bot: tags.includes('bot') || p.trades_all >= CFG.maxLifetimeTrades,
    last10Net,
    last10Markets,
    usual: p.markets_count ? p.usd_spent_buying / p.markets_count : null,
  };
}

function sportRecord(p, sport) {
  const ms = (p.markets || []).filter((m) => m.resolved && m.slug?.startsWith(sport + '-'));
  return { n: ms.length, pnl: ms.reduce((s, m) => s + (m.realized_pnl || 0), 0) };
}

function earlyCheck(p, pos, kick) {
  const cutoff = kick - CFG.earlyHoursBeforeKickoff * H;
  const last = utc(pos.last_trade_ts);
  const buys = (p.trades || []).filter(
    (t) => t.condition_id === pos.condition_id && t.side === 'BUY' && t.outcome === pos.outcome_label,
  );
  const first = buys.length ? Math.min(...buys.map((t) => utc(t.ts))) : last;
  if (last <= cutoff) return { pass: true, first, last };
  const usd = buys.reduce((s, t) => s + t.usd, 0);
  const earlyUsd = buys.filter((t) => utc(t.ts) <= cutoff).reduce((s, t) => s + t.usd, 0);
  return { pass: usd > 0 && earlyUsd / usd >= 0.5, first, last };
}

const money = (x) => (x < 0 ? '-$' : '$') + Math.abs(Math.round(x)).toLocaleString('en-US');
const hrs = (ms) => (ms / H).toFixed(1) + 'h';

const funnel = { wallets: 0, openPositions: 0, sportsUpcoming: 0, bigEnough: 0, follow: 0, near: 0, fade: 0, failedBy: {} };

function evaluate(p, row, kind) {
  const ws = walletStats(p, row);
  funnel.wallets++;
  funnel.openPositions += (p.open_positions || []).length;
  const signals = [];
  for (const pos of p.open_positions || []) {
    const m = state.markets[pos.slug];
    if (!m?.kickoff || !(pos.net_shares > 0) || !(pos.cost_basis_usd > 0)) continue;
    const kick = Date.parse(m.kickoff);
    if (kick + CFG.signalKeepHoursAfterKickoff * H < now) continue;
    funnel.sportsUpcoming++;
    const stake = pos.cost_basis_usd;
    const ratio = ws.usual ? stake / ws.usual : 0;
    const entry = stake / pos.net_shares;
    const mid = pos.current_mid;
    const edge = mid - entry;
    const sport = pos.slug.split('-')[0];
    const sr = sportRecord(p, sport);
    const early = earlyCheck(p, pos, kick);
    const started = now >= kick;
    const mult = kind === 'winner' ? CFG.sizeMultiple : CFG.fadeSizeMultiple;
    const sizePass = ratio >= mult && stake >= CFG.minStakeUsd;
    if (ratio < mult - 1 || stake < CFG.minStakeUsd / 2) continue; // not interesting at all
    funnel.bigEnough++;

    const checks = [
      { key: 'resolved', label: `${CFG.minResolvedMarkets}+ resolved sports markets`, pass: ws.sportsResolved >= CFG.minResolvedMarkets, detail: `${ws.sportsResolved}` },
      { key: 'notbot', label: `Not a bot (<${CFG.maxLifetimeTrades / 1000}K trades)`, pass: !ws.bot, detail: `${ws.tradesAll.toLocaleString('en-US')} trades` },
      {
        key: 'size',
        label: `${mult}× usual size, ${money(CFG.minStakeUsd)}+`,
        pass: sizePass,
        detail: `${money(stake)} vs usual ${money(ws.usual || 0)} = ${ratio.toFixed(1)}×`,
      },
    ];
    if (kind === 'winner') {
      const sportOk = sr.n >= CFG.minSportMarketsForSportPnl;
      checks.push(
        {
          key: 'sport',
          label: `Profitable in ${sport.toUpperCase()}`,
          pass: sportOk ? sr.pnl > 0 : ws.sportsPnl > 0,
          detail: sportOk
            ? `${money(sr.pnl)} over its ${sr.n} biggest ${sport.toUpperCase()} markets`
            : `thin ${sport.toUpperCase()} sample (${sr.n}); all sports ${money(ws.sportsPnl)}`,
        },
        { key: 'last10', label: 'Positive over last 10 bets', pass: ws.last10Net > 0, detail: `${money(ws.last10Net)} over last ${ws.last10Markets} resolved` },
        {
          key: 'early',
          label: `Early (${CFG.earlyHoursBeforeKickoff}h+ before kickoff)`,
          pass: early.pass,
          detail: `first buy ${hrs(kick - early.first)} before, last ${hrs(kick - early.last)} before`,
        },
        {
          key: 'price',
          label: `Good price (+${Math.round(CFG.goodPriceMinEdge * 100)}¢ to +${Math.round(CFG.goodPriceMaxEdge * 100)}¢)`,
          pass: edge >= CFG.goodPriceMinEdge && edge <= CFG.goodPriceMaxEdge,
          detail: `entry ${(entry * 100).toFixed(1)}¢ → now ${(mid * 100).toFixed(1)}¢ (${edge >= 0 ? '+' : ''}${(edge * 100).toFixed(1)}¢)`,
        },
      );
    } else {
      checks.push(
        { key: 'loser', label: `Lifetime sports loss ≤ ${money(CFG.fadeMaxLifetimePnlUsd)}`, pass: ws.sportsPnl <= CFG.fadeMaxLifetimePnlUsd, detail: money(ws.sportsPnl) },
        { key: 'pregame', label: 'Game not started', pass: !started, detail: started ? 'in play' : `kickoff in ${hrs(kick - now)}` },
      );
    }
    const fails = checks.filter((c) => !c.pass).length;
    let type = null;
    if (kind === 'winner') type = fails === 0 ? 'follow' : fails === 1 ? 'near' : null;
    else type = fails === 0 ? 'fade' : null;
    for (const c of checks) if (!c.pass) funnel.failedBy[c.key] = (funnel.failedBy[c.key] || 0) + 1;
    if (!type) continue;
    funnel[type]++;

    const opp = (m.outcomes || []).find((o) => o !== pos.outcome_label) || null;
    signals.push({
      type,
      wallet: p.proxy_wallet,
      name: p.pseudonym || row.pseudonym || null,
      sport,
      slug: pos.slug,
      url: `https://polymarket.com/event/${m.eventSlug || pos.slug}`,
      profile: `https://polymarket.com/profile/${p.proxy_wallet}`,
      title: pos.title || m.question,
      outcome: pos.outcome_label,
      opposite: opp,
      stake,
      usual: ws.usual,
      ratio,
      entry,
      mid,
      edge,
      kickoff: m.kickoff,
      started,
      lifetimeSportsPnl: ws.sportsPnl,
      checks,
      seenAt: new Date().toISOString(),
    });
  }
  return signals;
}

// ---------- run ----------
async function main() {
  await refreshPool();
  const queue = candidates();
  const cap = CFG.maxProfilesPerRun; // the credit budget is enforced inside vike()
  let profiled = 0;
  for (const { row, kind } of queue.slice(0, cap)) {
    let p;
    try {
      p = await vike(`/wallets/${row.proxy_wallet}`, { window: 'all' });
    } catch (e) {
      if (e.message === 'budget') break;
      console.error(e.message);
      break;
    }
    if (!p || p.error) continue;
    profiled++;
    state.lastProfiled[row.proxy_wallet] = new Date().toISOString();
    await loadMarkets((p.open_positions || []).map((x) => x.slug));
    state.signals[row.proxy_wallet] = evaluate(p, row, kind);
  }

  // Drop signals whose game is long over; keep the rest from earlier runs.
  const all = [];
  for (const [w, list] of Object.entries(state.signals)) {
    const keep = (list || []).filter((s) => Date.parse(s.kickoff) + CFG.signalKeepHoursAfterKickoff * H >= now);
    for (const s of keep) s.started = now >= Date.parse(s.kickoff);
    if (keep.length) state.signals[w] = keep;
    else delete state.signals[w];
    all.push(...keep);
  }
  // Trim market cache to markets still referenced or recent.
  const used = new Set(all.map((s) => s.slug));
  for (const [s, m] of Object.entries(state.markets)) {
    if (!used.has(s) && (!m.kickoff || Date.parse(m.kickoff) < now - 24 * H)) delete state.markets[s];
  }

  const byPreGameThen = (k) => (a, b) => a.started - b.started || b[k] - a[k];
  const data = {
    generatedAt: new Date().toISOString(),
    follow: all.filter((s) => s.type === 'follow').sort(byPreGameThen('ratio')),
    near: all.filter((s) => s.type === 'near').sort(byPreGameThen('ratio')),
    fade: all.filter((s) => s.type === 'fade').sort(byPreGameThen('stake')),
    meta: {
      creditsUsed,
      quotaRemaining,
      quotaReset,
      walletsProfiled: profiled,
      funnel,
      walletsWaiting: Math.max(0, queue.length - profiled),
      poolWinners: state.pool?.winners?.length || 0,
      poolLosers: state.pool?.losers?.length || 0,
      poolFetchedAt: state.pool?.fetchedAt || null,
      rules: CFG,
    },
  };

  fs.mkdirSync(path.dirname(OUT_PATH), { recursive: true });
  fs.writeFileSync(OUT_PATH, JSON.stringify(data));
  fs.mkdirSync(path.dirname(STATE_PATH), { recursive: true });
  fs.writeFileSync(STATE_PATH, JSON.stringify(state));
  console.log(
    `profiled ${profiled}/${queue.length} wallets, credits ${creditsUsed}, quota left ${quotaRemaining}; ` +
      `follow ${data.follow.length}, near ${data.near.length}, fade ${data.fade.length}`,
  );
}

main().catch((e) => {
  console.error(e);
  process.exit(1);
});
