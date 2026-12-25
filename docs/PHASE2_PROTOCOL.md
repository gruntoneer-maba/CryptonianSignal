# Phase 2 test protocol

**Status: APPROVED by the owner on 25 December 2026, before any strategy was run. In force.**

Changed by the owner later the same day, still before any real price was used:

- Daily candles were dropped, which halves the settings from 48 to 24. On made-up prices, daily settings traded too
  rarely to be judged.
- Line 7 now estimates luck as if no attempt had an edge, instead of from the spread between the attempts. This
  **loosens** the line. The old way rejected even strong edges planted in made-up prices.
  [Details](PHASE2_EVALUATION.md)

The point of writing this first is that nobody can move the goalposts after seeing a result. From
now on, a change here means starting again with a fresh holdout.

## Data, in time order

| Stage | Data | Period | Use |
|---|---|---|---|
| Walk-forward | PROXY (Coinbase spot) | From 2016 to 17 July 2025 | Choose settings on 3 years, test on the next year, 30-day gap between them, then roll forward one year |
| Confirmation | NATIVE (the futures) | 18 July 2025 to 30 June 2026 | Rules frozen. No choices are made here |
| Holdout | NATIVE | 1 July 2026 onwards | Opened once, for the one final candidate |

The holdout is short. It can expose a broken strategy, but it is far too small to prove a good one.

## Which coins

1. `python -m cryptonian universe` applies fixed limits: median spread at most 15 bps, at least $10,000
   resting within 25 bps on each side, at least $1 million traded on a median day, round-trip costs at
   most 15% of the loss at a 4h stop, and at least 2 years of spot history.
2. The limits are applied again once the recorder has 14 complete days of quotes. A UTC day is complete when at
   least 20 of its 24 hours have a quote; the days need not be consecutive. (The owner approved this definition
   on 25 December 2026, before any strategy was run.) The list is then frozen, before any
   strategy runs. A coin is never added or dropped because of its results.
3. Shorts are not tested in a coin whose overnight short margin is 100% of the position or more.
4. Coins that fail are still recorded, so they can be reconsidered in a later round.

**More coins must not mean more chances to get lucky.** So every rule uses one set of settings for all
coins, and the coins are judged as one portfolio. Choosing settings or coins from results counts as a new
variant every time.

**Why BTC and ETH come first.** Today's coin list contains only survivors. Coins that collapsed are missing,
which flatters any rule that buys. A rule must therefore pass on BTC and ETH alone, and again on the whole
list. Good results in smaller coins cannot rescue a rule that fails on BTC and ETH.

## What is tested

- A (trend), B (breakout with volume, without open interest), C (pullback) and F (volatility squeeze).
- D needs funding and open interest history that does not exist yet. It waits for recorded data.
- E is a cost study only.
- 4h candles. 1h only for a rule that has already passed on 4h.
- At most 6 settings for each strategy, so at most **24 variants**. Every one is counted.
- Longs and shorts are tested and judged separately.
- Simulated account: $50,000, 0.25% risk for each trade, 0.33x total leverage.
- All coins in the same direction share **one** 0.25% risk budget, because they tend to fall together. Gold-backed PAXG has its own budget.
- A sudden gap, 30% in BTC, ETH and PAXG and 50% in any other coin, may cost at most 10% of the account. That
  limits smaller coins to 0.20x in total.

## Pass or fail

A strategy must pass **every** line, measured on walk-forward test years only, after all costs. Lines 1 to
12 must pass twice: on BTC and ETH alone, and on the whole list.

| # | Test | Pass |
|---|---|---|
| 1 | Simulated liquidations | None |
| 2 | 30% gap in BTC and ETH and 50% in the others, all at once, at every hour with an open position, stops useless | Never loses more than 10% of the account, never liquidates |
| 3 | Net return at normal costs, and again at doubled costs | Above zero both times |
| 4 | Expectancy for each trade | At least +0.10 of the amount risked |
| 5 | Profit factor | At least 1.2 |
| 6 | Number of test trades | At least 100, and at least 40 for each direction that is to be used |
| 7 | Deflated Sharpe ratio, counting all variants, with luck estimated as if none had an edge | At least 95% |
| 8 | Sharpe ratio against cash, spot BTC and the simple trend rule at equal risk | Higher than all three |
| 9 | Maximum drawdown | Below 10%, so the emergency stop is never reached |
| 10 | Chance of a 10% drawdown in the next 100 trades | At most 5% |
| 11 | Neighbouring settings | At least 70% are also profitable after costs |
| 12 | Spread over time | Profitable in at least 60% of the years, and no year supplies more than half of the profit |
| 13 | Spread over coins | BTC and ETH each above zero, at least 60% of all coins above zero, and no coin supplies more than a third of the profit |
| 14 | Outages (exchange down 4 hours, at 50 random times) and funding at 0.1% an hour for 24 hours | Still above zero, no liquidation |
| 15 | Confirmation on the futures themselves | Net above zero, and expectancy inside the 90% range expected from the walk-forward |
| 16 | Holdout, opened once | No liquidation, and expectancy not below the 5th percentile expected |

If nothing passes, the answer is that no edge was found, and paper trading does not start.

## Known weaknesses of this plan

- Spot prices stand in for the futures before July 2025, and longer for coins listed later. Price moves match closely in BTC and ETH, but funding is assumed.
- Smaller coins join the test later, when their history starts. XRP has a gap of about two and a half years on Coinbase.
- Passing 16 tests still does not prove an edge. Paper trading for at least 8 weeks and 30 signals comes next.
- The strategies are well-known ideas, picked with hindsight about crypto. No statistic removes that bias.
