# Test plan: buying after panic selling on Coinbase spot

**Status: APPROVED by the owner on 29 December 2026, before any crash was counted. In force.** Nothing below may change after the
first result. The question: does buying a heavily traded coin after a crash, once the selling has dried up, make money after all
costs? This is the third idea for spot, after the [spike test](SPIKE_PROTOCOL.md) and the [breakout test](BREAKOUT_PROTOCOL.md), which both
failed. It is separate from the [futures tests](PHASE2_PROTOCOL.md). Nothing found here may change their rules.

## The trade

1. **Heavily traded coin.** At least $5 million a day on average in the 30 days before the 24 hours of the crash.
2. **Crash.** An hour closes at least 15% or 25% below the highest price of the last 24 hours, that hour included. In those 24 hours at
   least 3 times the normal daily amount of those 30 days was traded.
3. **The selling dries up.** At the close of an hour, within 48 hours after the crash hour: the last 6 hours made no price below the lowest
   one before them, and the last 3 hours traded on average at most a quarter of the busiest hour since the crash's 24 hours began.
4. **Purchase.** Not if that hour closes with half of the fall already won back, or more. Otherwise 10 minutes after it closes, at no more
   than 3% above its closing price. If $100 can't be bought like that within an hour, or if the stop price is touched before the
   purchase, there is no trade.
5. **Stop.** 3% below the lowest price of the crash. It never moves.
6. **Time limit.** 1 day or 5 days after the purchase, the coin is sold at the market.
7. **Hours.** Only signals from 07:00 to 23:00 Irish time. Night signals are shown separately.
8. **Repeats.** After a signal, the same coin gives no other signal of that size for 5 days.

Details written down before any crash was counted:

- The highest price of a crash is fixed at the crash hour. The lowest price of a crash is the lowest one since that highest price. Inside
  the hour of the highest price, minute candles decide which came first.
- An hour without any trade is a halt, not calm. The last 6 hours must all have trades.
- Added on 29 December 2026, after the first count and before any profit was looked at: where the first hour of a week or month has no
  trades, Coinbase sometimes answers with the candle of that whole week or month. Such an hour holds more trading than its day, and is
  left out. The first count had included them.
- Each crash gives at most one signal, at the first hour that fits step 3. If step 4 or the 5 days forbid it, that crash is over.
- Random purchases (line 13) have no stop. They are held as long as the trade they are compared with really lasted.
- The averages of lines 12 and 13 are taken per crash week, like line 2.

## Costs and fills

The same as in the breakout test: 0.50% to buy and 0.50% to sell, an order of $100 filled at the prices of the real trades that follow
and taking at most a quarter of each, a stop-limit order with its limit 5% below the stop, and the rest sold at the market 10 minutes after
the next 08:00 or 20:00. After a halt, the sale happens at the first trades. If there are none, all is lost. Doubled costs: twice the
fee, and twice the distance between each fill and the middle of the market before it.

## Coins and periods

Every dollar pair that Coinbase's public list names, delisted ones included. Left out: coins tied to something else, and coins named
"wrapped" or "staked".

There are **4 settings**, and no others: a crash of 15% or 25%, held for 1 day or 5 days.

| Step | Choose the setting on | Test it on |
|---|---|---|
| 1 | February 2020 to 2021 | 2022 |
| 2 | February 2020 to 2022 | 2023 |
| 3 | 2021 to 2023 | 2024 |
| 4 | 2022 to 2024 | 2025 |
| 5 | 2023 to 2025 | January to June 2026 |
| Final check, opened once | Setting of step 5 | July to November 2026 |

Signals in the last 8 days of the choosing years, and of June 2026, are not used, because their trades would reach into the next period.

**One crash week counts once.** Coins crash together. All trades whose signals fall in the same week, Monday to Sunday in UTC, are averaged
into one result.

The chosen setting has the highest average per crash week among those with at least 15 crash weeks. If none made money, that period
has no trades.

**The crash weeks are counted before any profit is looked at.** If every setting has fewer than 60 in the five test periods together, the
work stops and the owner decides.

The 24 futures coins are included up to June 2026. The final check stays closed until the futures holdout has been opened, or the
futures tests have ended without it.

## Pass or fail

Every line must pass, on the test periods together, after all costs. Profits are shares of the amount bought. Lines 1 to 13 count every
daytime signal of the chosen setting. Line 14 counts only the trades that fit when two may be open at once, the most traded coin first.

| # | Test | Pass |
|---|---|---|
| 1 | Number of results | At least 60 crash weeks and 100 trades, in at least 30 coins |
| 2 | Average per crash week | At least +1.5% |
| 3 | Average per trade | Above zero |
| 4 | Money won in good weeks divided by money lost in bad weeks | At least 1.3 |
| 5 | Chance that luck alone did it, resampled in blocks of 4 weeks | At most 5% after allowing for all 24 settings tried on spot (12, 8 and 4), so 0.208% |
| 6 | Costs doubled | Average per crash week above zero |
| 7 | Buying 1 hour later | Average per crash week above zero |
| 8 | Without the best 3 crash weeks | Average per crash week above zero |
| 9 | Test periods | At least 4 of the 5 make money |
| 10 | One coin | Supplies at most a third of the profit |
| 11 | Neighbouring settings: the other crash size, and the other holding time | Each one's average per crash week is above zero |
| 12 | Holding Bitcoin over the same hours, after the same fee | Buying the crash does better |
| 13 | Same coins, bought at five random daytime moments in the 90 days before and held as long | Buying the crash does better |
| 14 | The account, two trades at once, 0.25% risk each | Ends higher, and never falls 10% from its peak |
| 15 | Final check | At least 10 crash weeks, average above zero and inside the 90% range expected from the test periods |

As information only, the report shows what buying at the crash itself would have done, without waiting, from hourly candles.

With fewer than 10 crash weeks, the final check waits for more months. If every line passes, paper trading follows for at least 8 weeks
and 30 signals. If any line fails, there is no BUY signal for crashes.

## Known weaknesses

- Crash weeks are rare and differ a lot, so only a large edge can be told apart from luck. A fail means "not proven".
- The first two spot tests already used 2021 to June 2026, for other rules. These years are not fresh.
- Coinbase itself can be slow or down in a panic. The test only sees that trades happened.
- Old trades don't show the order book.
- Coins that Coinbase removed completely from its public list would be missing, which flatters the result.
- The fee comes from secondary sources, because Coinbase's fee page refuses automated reading.
