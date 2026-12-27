# Test plan: buying spikes on Coinbase spot

**Status: APPROVED by the owner on 27 December 2026, before any spike was looked at. In force.** Nothing below may change
after the first result. The question: does buying a coin after it spikes, and selling while it still rises, make money after
all costs? This is separate from the [futures tests](PHASE2_PROTOCOL.md). Nothing found here may change their rules.

## The trade

1. **Spike.** The rule in `cryptonian/spikes.py`, the same code as the app's alert: up at least 5%, 8% or 12% in 5 minutes, at
   least $50,000 and 10 times the usual volume in those minutes, at least $250,000 in the day before, at least 7 days since
   listing, then 6 quiet hours for that coin. Prices are looked at every 5 seconds, as in the app.
2. **Delay.** The purchase follows 2 minutes after the spike. 30 seconds and 5 minutes are shown too.
3. **Exit.** A target of +4% or +8% with a stop at -5%, or a trailing exit 4% or 8% below the highest price since the purchase.
   Target and stop wait on the exchange. The trailing exit is done by hand, with the same delay as the purchase.
4. **Time limit.** Whatever is still open 60 minutes after the purchase is sold.
5. **Hours.** Only spikes from 07:00 to 23:00 Irish time. Night spikes are shown separately.
6. **One trade at a time**, with 0.25% of the account at risk. A spike during an open trade is skipped.

## Costs and fills

- Fee: 0.50% to buy and 0.50% to sell, also for the target.
- An order is $100. It fills at the prices of the real trades that follow, buys at prices others paid to buy, sales at prices others got
  for selling, until $100 is filled. A purchase that takes longer than 5 minutes is dropped.
- A stop is a market sale at the trades after the stop was touched. A target fills only once enough was bought at that price or above.
- If trading stops during a trade, the sale happens at the first trades after it restarts. If it never restarts, all is lost.
- Doubled costs: twice the fee, and twice the distance between each fill and the middle of the last purchase and the last sale before it.

## Coins and periods

Every dollar pair that Coinbase's public list names, delisted ones included. Left out: stablecoins, gold, and every coin named "wrapped"
or "staked" (the list is in `cryptonian/spike_history.py`).

There are **12 settings**, three spike sizes times four exits, and no others.

| Step | Choose the setting on | Test it on |
|---|---|---|
| 1 | 2021 to 2023 | 2024 |
| 2 | 2022 to 2024 | 2025 |
| 3 | 2023 to 2025 | January to June 2026 |
| Final check, opened once | Setting of step 3 | July to December 2026, without the 24 futures coins until the futures holdout has been opened |

The chosen setting has the highest average profit per trade among those with at least 100 trades. If none made money, the
test fails, and that period has no trades.

## Pass or fail

Every line must pass, on the test periods together, after all costs, with the 2-minute delay. Profits are shares of the amount bought.

| # | Test | Pass |
|---|---|---|
| 1 | Number of trades | At least 200, in at least 30 coins |
| 2 | Average profit per trade | At least +0.5% |
| 3 | Money won divided by money lost | At least 1.2 |
| 4 | Chance that luck alone did it, resampled by whole weeks | At most 5% after allowing for 12 settings, so 0.4167% |
| 5 | Costs doubled | Average above zero |
| 6 | Buying 5 minutes after the spike | Average above zero |
| 7 | Without the best 2% of trades (rounded up) | Average above zero |
| 8 | Test periods | At least 2 of the 3 make money |
| 9 | One coin | Supplies at most a third of the profit |
| 10 | Neighbouring settings: one step in spike size, or the other width of the same exit | Each one's average over the three periods is above zero |
| 11 | Same coins and exits, bought at a random time in the week before, within the same hours | The spike does better |
| 12 | Largest fall of the account | Below 10% |
| 13 | Final check | At least 30 trades, average above zero and inside the 90% range expected from the test periods |

With fewer than 30 trades, the final check waits for more months. If every line passes, paper trading follows for at least 8 weeks
and 30 signals. If any line fails, spike alerts stay information only.

## Known weaknesses

- Old trades don't show the order book. The order could have moved a thin coin further.
- Two minutes is a guess about the owner. The app itself needs a few seconds.
- Coins that Coinbase removed completely from its public list would be missing, which flatters the result.
- In thin coins, Coinbase's trade times are sometimes a minute or two off its own candles. In a first sample, 79% to 98% of the
  money, depending on the year, was in the same minute in both.
- The fee comes from secondary sources, because Coinbase's fee page refuses automated reading.
