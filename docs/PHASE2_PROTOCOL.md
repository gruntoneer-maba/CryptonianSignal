# Phase 2 test protocol

**Status: PROPOSED on 25 December 2026, before any strategy was run. Not in force until the owner approves it.**

The point of writing this first is that nobody can move the goalposts after seeing a result. Once
approved, a change here means starting again with a fresh holdout.

## Data, in time order

| Stage | Data | Period | Use |
|---|---|---|---|
| Walk-forward | PROXY (Coinbase spot) | From 2016 to 17 July 2025 | Choose settings on 3 years, test on the next year, 30-day gap between them, then roll forward one year |
| Confirmation | NATIVE (the futures) | 18 July 2025 to 30 June 2026 | Rules frozen. No choices are made here |
| Holdout | NATIVE | 1 July 2026 onwards | Opened once, for the one final candidate |

The holdout is short. It can expose a broken strategy, but it is far too small to prove a good one.

## What is tested

- A (trend), B (breakout with volume, without open interest), C (pullback) and F (volatility squeeze).
- D needs funding and open interest history that does not exist yet. It waits for recorded data.
- E is a cost study only.
- 4h and 1d candles. 1h only for a rule that has already passed on 4h.
- At most 12 settings for each strategy, so at most **48 variants**. Every one is counted.
- Longs and shorts are tested and judged separately. The same rule and settings apply to BTC and ETH.
- Simulated account: $50,000, 0.25% risk for each trade, 0.33x total leverage.

## Pass or fail

A strategy must pass **every** line, measured on walk-forward test years only, after all costs.

| # | Test | Pass |
|---|---|---|
| 1 | Simulated liquidations | None |
| 2 | 30% gap at every hour with an open position, stops useless | Never loses more than 10% of the account, never liquidates |
| 3 | Net return at normal costs, and again at doubled costs | Above zero both times |
| 4 | Expectancy for each trade | At least +0.10 of the amount risked |
| 5 | Profit factor | At least 1.2 |
| 6 | Number of test trades, BTC and ETH together | At least 100, and at least 40 for each direction that is to be used |
| 7 | Deflated Sharpe ratio, counting all variants | At least 95% |
| 8 | Sharpe ratio against cash, spot BTC and the simple trend rule at equal risk | Higher than all three |
| 9 | Maximum drawdown | Below 10%, so the emergency stop is never reached |
| 10 | Chance of a 10% drawdown in the next 100 trades | At most 5% |
| 11 | Neighbouring settings | At least 70% are also profitable after costs |
| 12 | Spread over time | Profitable in at least 60% of the years, and no year supplies more than half of the profit |
| 13 | Both markets | BTC and ETH each above zero |
| 14 | Outages (exchange down 4 hours, at 50 random times) and funding at 0.1% an hour for 24 hours | Still above zero, no liquidation |
| 15 | Confirmation on the futures themselves | Net above zero, and expectancy inside the 90% range expected from the walk-forward |
| 16 | Holdout, opened once | No liquidation, and expectancy not below the 5th percentile expected |

If nothing passes, the answer is that no edge was found, and paper trading does not start.

## Known weaknesses of this plan

- Spot prices stand in for the futures before July 2025. Price moves match closely, but funding is assumed.
- Passing 16 tests still does not prove an edge. Paper trading for at least 8 weeks and 30 signals comes next.
- The strategies are well-known ideas, picked with hindsight about crypto. No statistic removes that bias.
