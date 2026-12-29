# Test plan: buying breakouts on Coinbase spot and holding for days

**Status: APPROVED by the owner on 28 December 2026, before any signal was counted. In force.** Nothing below may change after
the first result. The question: does buying a coin that jumps out of a quiet week, and holding it for up to 14 days, make money
after all costs? This is separate from the [spike test](SPIKE_PROTOCOL.md) and the [futures tests](PHASE2_PROTOCOL.md). Nothing
found here may change their rules.

## The trade

1. **Quiet week.** In the 168 hours before the signal hour, the highest price was at most 20% above the lowest. The coin traded on
   each of those 7 days and has been listed for at least 30 days.
2. **Signal.** An hour closes at least 10% or 25% above the highest price of that week. In that hour at least $50,000 traded, and at
   least 10 times the week's average hour.
3. **Purchase.** 10 minutes after the hour closes, at no more than 5% above the closing price of the signal hour. If $100 can't be
   bought at or below that price within an hour, there is no trade.
4. **Stop.** 15% or 30% below the purchase price, from the moment of the purchase.
5. **Raising it.** At 08:00 and 20:00 Irish time the stop goes to 15% or 30% below the highest price since the purchase. It never goes
   down. The new stop works 10 minutes later. If the price is already at or below it, the coin is sold at the market then.
6. **Time limit.** Whatever is still open 14 days after the purchase is sold at the market.
7. **Hours.** Only signals from 07:00 to 23:00 Irish time. Night signals are shown separately.
8. **Repeats.** After a signal, the same coin gives no other signal of that size for 14 days.

## Costs and fills

- Fee: 0.50% to buy and 0.50% to sell.
- An order is $100. It fills at the prices of the real trades that follow in the same direction, and takes at most a quarter of each.
- The stop is a stop-limit order with its limit 5% below the stop. What it can't sell at or above the limit is sold at the market 10
  minutes after the next 08:00 or 20:00.
- If trading halts, the sale happens at the first trades after it. If there are none, all is lost.
- Doubled costs: twice the fee, and twice the distance between each fill and the middle of the last purchase and the last sale before it.
- Hourly candles, then minute candles, find the moment a stop is touched. Individual trades set every price paid or received.

## Coins and periods

Every dollar pair that Coinbase's public list names, delisted ones included. Left out: coins tied to something else, coins named
"wrapped" or "staked", and HOME, whose chart gave the idea.

There are **8 settings**, and no others: a breakout of 10% or 25%, a stop of 15% or 30%, and thin coins ($10,000 to $250,000 a day in the
quiet week) or busy coins (more than that).

| Step | Choose the setting on | Test it on |
|---|---|---|
| 1 | 2021 to 2023 | 2024 |
| 2 | 2022 to 2024 | 2025 |
| 3 | 2023 to 2025 | January to June 2026 |
| Final check, opened once | Setting of step 3 | July to November 2026, without the 24 futures coins until the futures holdout has been opened |

December 2026 is left out because the idea came from it. Signals in the last 15 days of the choosing years are not used, because their
trades would reach into the test period. Nor are signals in the last 15 days of June 2026, because theirs would reach into the
final check.

The chosen setting has the highest average profit per trade among those with at least 50 trades. If none made money, the test
fails, and that period has no trades.

**The signals are counted before any profit is looked at.** If every setting has fewer than 150 in the three test periods together, the
work stops and the owner decides.

## Pass or fail

Every line must pass, on the test periods together, after all costs. Profits are shares of the amount bought. Lines 1 to 12 count every
daytime signal of the chosen setting. Line 13 counts only the trades that fit when two may be open at once.

| # | Test | Pass |
|---|---|---|
| 1 | Number of trades | At least 150, in at least 40 coins |
| 2 | Average profit per trade | At least +2% |
| 3 | Money won divided by money lost | At least 1.3 |
| 4 | Chance that luck alone did it, resampled in blocks of 4 weeks | At most 5% after allowing for 8 settings, so 0.625% |
| 5 | Costs doubled | Average above zero |
| 6 | Buying 1 hour later | Average above zero |
| 7 | Without the best 2% of trades (rounded up) | Average above zero |
| 8 | Test periods | At least 2 of the 3 make money |
| 9 | One coin | Supplies at most a third of the profit |
| 10 | Neighbouring settings: the other breakout size, and the other stop | Each one's average over the three periods is above zero |
| 11 | Holding Bitcoin over the same hours, after the same fee | The breakout does better |
| 12 | Same coins and exits, bought at five random daytime moments in the 90 days before | The breakout does better |
| 13 | The account, two trades at once, 0.25% risk each | Ends higher, and never falls 10% from its peak |
| 14 | Final check | At least 20 trades, average above zero and inside the 90% range expected from the test periods |

With fewer than 20 trades, the final check waits for more months. If every line passes, paper trading follows for at least 8 weeks
and 30 signals. If any line fails, breakouts stay information only.

## Known weaknesses

- The spike test already used 2021 to June 2026, for a different rule. These years are not fresh.
- Old trades don't show the order book. The order could have moved a thin coin further.
- The owner must raise the stop twice a day. Missed days change the result.
- Coins that Coinbase removed completely from its public list would be missing, which flatters the result.
- The fee comes from secondary sources, because Coinbase's fee page refuses automated reading.

## Repeated on 29 December 2026

Some hourly candles were really those of a whole week or month (see [the panic-selling test](PANIC_PROTOCOL.md)). The test was run again
without them, with the same rules. It failed again.
