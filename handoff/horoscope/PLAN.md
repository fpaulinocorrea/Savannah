# Conviction: Horoscope (Buffet) and the features under it

Agreed with Felipe on Dec 8, 2026. Five features, built in this order:

1. **Principles**: one plain-text page; every save is a version.
2. **Decisions**: the why behind every buy, sell, trim, add or pass.
3. **News**: daily news per holding and watchlist ticker, auto-labeled, editable.
4. **Horoscope**: chat with Buffet, a strict long-term investor who judges ideas against the principles.
5. **Ticker chart**: decisions, overrides and important news as markers on the holding chart.

## 1. Principles
- A single plain-text document. Every save stores a new version (text + time). Nothing is overwritten.
- Buffet numbers each line or paragraph as a rule and answers ✓/✗ per rule.
- Each Decision stores the principles version it was judged against.

## 2. Decisions
- Fields: ticker/security, date, action (buy, add, trim, sell, pass, hold), rationale, principles version, per-rule ✓/✗, Buffet's verdict, override flag + broken rules + one-line reason, source (consultation, manual, after the fact), link to the consultation, linked trades.
- **Override**: when a trade breaks a principle it is saved with a red Override tag, the broken rules, and a required one-line reason. Buffet can recall past overrides ("the last 3 times you broke rule 4...").
- **Needs a decision**: a Plaid buy/sell with no Decision a few days after it arrives gets a "Needs a decision" badge (Decisions page + holding page). A rationale written then is tagged **After the fact**. Skipped: 401k contributions, dividend reinvestment, transfers (e.g. Merrill→Schwab ACAT), crypto rewards. No flags for trades before the feature shipped.

## 3. News
- Sources (all free):
  - **Finnhub** (free key): daily company news.
  - **Massive/Polygon** (free key): about 2 years of backfill.
  - **SEC EDGAR 8-K** filings (no key): full 3 years, official material events. US-listed companies only.
  - Not used: yfinance news (only about 10 current items) and Alpha Vantage.
- Coverage: holdings + a watchlist. A ticker is added to the watchlist by hand, or automatically when Felipe asks Buffet about it. Adding one starts its 2-year backfill. Sold tickers can stay on the watchlist.
- Schedule: weekdays at 9:30 ET (market open).
- Labels:
  - Sentiment: positive, neutral or negative.
  - Importance: Not important, Normal, Important or Imminent threat.
  - Both are editable by Felipe; the app records who set each label (AI or Felipe).
- Labeling pipeline: Haiku 5.5 gives every item a first pass (the Batch API for the backfill), and Buffet (Sonnet) re-checks items marked Important or Imminent threat.

## 4. Horoscope (Buffet)
- Models: Buffet and his researchers use `claude-sonnet-5-5`; news triage uses `claude-haiku-5-5`.
- Estimated cost: about $0.25–0.50 per consultation, about $5–10 once for the news backfill, about $1–2/month for daily news.
- Conversations:
  - One chat per consultation: one ticker + intention, or a general one ("review my portfolio").
  - Closing works like this:
    1. Felipe presses **Close & save**.
    2. Buffet drafts the Decision.
    3. Felipe edits or approves it.
    4. It is saved with a link back to the chat.
  - A general chat can be closed without a Decision.
  - Consultations are listed per ticker on the holding page.
- Memory: Buffet recalls past Decisions and overrides from the database, not from chat text.
- Character: methodical, strict, extremely concise, direct. A teacher: uses analogies and in-chat visuals (principles checklist, position weight, price vs average cost).
- Research:
  - Free data: yfinance fundamentals, SEC 10-K/10-Q/8-K + XBRL, saved news, Conviction's own trades and positions.
  - Anthropic web search (about $10 per 1,000 searches).
  - Buffet cites his sources and never invents figures.
- Skills (approved), copied from github.com/anthropics/financial-services into `server/skills/`, with only the needed sections given to each role:

| Role | Skills |
|---|---|
| Buffet, portfolio manager | `buffet` (custom), `thesis-tracker`, `ic-memo` |
| News analyst | `earnings-analysis`, `catalyst-calendar` |
| Business analyst | `competitive-analysis`, `unit-economics` |
| Valuation analyst | `dcf-model`, `comps-analysis` (method only) |
| Portfolio analyst | `returns-analysis`, `portfolio-monitoring` |

## 5. Ticker chart
- Toggle chips above the holding chart:
  - Buys/Sells: the dots that exist today.
  - Decisions: ◆, linking to the Decision.
  - Overrides: red ring.
  - Important news: amber tick.
  - Imminent threat: red tick.
- Normal and Not-important news are never drawn.
- Default on each chart open: trades only. Felipe switches the rest on.

## Claude Code skills used to build it
- **claude-api**: Buffet's tool loop, caching, streaming, batches.
- **skill-creator**: the `buffet` skill.
- **fastapi / sqlmodel**: backend.
- **hallmark**: Horoscope page design.
- **dataviz**: chart markers and in-chat visuals.
- **run / built-in browser**: verification.
- **code-review**: after each feature.
