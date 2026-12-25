# Phase 2 strategies and their settings

**Status: fixed on 25 December 2026, before any strategy or benchmark was run on real prices.**

This page fills in the [approved test rules](PHASE2_PROTOCOL.md). It does not change them. The code is in
`cryptonian/strategies.py`, and a test fails if any number below is altered.

These are old, public ideas. The honest starting assumption is that none of them survives its costs.

## What all four share

- A decision uses closed 4h or 1d candles only, and fills at the next open or not at all.
- Shorts follow the long rule turned upside down. One set of settings serves both directions and every coin.
- The strategy proposes a direction and a stop. The risk engine sets the size from the stop distance, so
  a wilder market gives a smaller position. The strategy cannot ask for more leverage.
- "Range" below means the average true range of the last 20 candles.
- Stops only ever tighten.
- No new trade in a **stressed** market: volatility in the top 5% of the last 180 candles and more than 1.5
  times its median. Strategy A also needs a **trending** market: over 30 candles, the net move is at
  least 30% of the path walked.
- At least 195 candles of history are needed. A hole of more than two days means no signal until enough
  new candles exist, and closes an open position.
- At a signal, the program records the numbers behind it and the strongest argument against the trade.

## A. Trend

| | |
|---|---|
| Enter | The fast average is above the slow one, the close is above both, and the market is trending |
| Leave | Close below the slow average, or a stop that trails the best close |
| Why it might work | News and money reach crypto slowly, and rising prices attract more buyers |
| Who loses | Traders who sell winners early or bet on a quick reversal, and forced sellers |
| Against it | Averages react late. Sideways markets cause one small loss after another |
| Settings tried | Slow average 50, 100 or 200 candles; stop 2 or 3 ranges |
| Fixed | The fast average is a fifth of the slow one |

## B. Breakout with volume

| | |
|---|---|
| Enter | Close above the highest price of the previous candles, on unusually high volume |
| Leave | A stop 3 ranges behind the best close |
| Why it might work | Stops and liquidations sit just outside a range. Heavy volume suggests that they were hit |
| Who loses | Traders who sold at the edge of the range and must buy back |
| Against it | Most breakouts fail, and the entry is at the worst price of the recent range |
| Settings tried | Range of 20, 40 or 80 candles; volume 1.5 or 2 times the usual |
| Fixed | Usual volume is the average of the last 20 days at the same time of day, because some hours are always busier |

Open interest is missing from this test, because no history of it exists. That makes B weaker than the
version in the brief.

## C. Pullback

| | |
|---|---|
| Enter | The trend average is rising, price fell from its best close of 20 candles, then closed above the previous candle's high |
| Leave | Stop at 2 ranges, target at 4 ranges, or a close below the trend average |
| Why it might work | Short-term profit taking pushes price down for a while without ending the trend |
| Who loses | Late buyers who are shaken out by an ordinary dip |
| Against it | Every trend that ends looks like a pullback first |
| Settings tried | Trend average of 50, 100 or 200 candles; dip of at least 1.5 or 2.5 ranges |
| Fixed | The average must have risen over 10 candles |

## F. Squeeze

| | |
|---|---|
| Enter | The range of the last candles was among the narrowest of the last 120, and price closes outside it |
| Leave | A stop 3 ranges behind the best close |
| Why it might work | Calm and wild periods alternate, and few traders are positioned for the change |
| Who loses | Traders who earn small amounts by betting that the calm continues |
| Against it | The first move is often false. Calm predicts a big move, but not its direction |
| Settings tried | Range of 10, 20 or 40 candles; narrowest 10% or 25% |

D waits for recorded funding and open interest. E is a cost study and has no signals.

## Count of attempts

Three values, times two values, times two candle lengths, is 12 settings for each strategy and **48** in
total. All 48 count when luck is taken into account, whether or not they are ever chosen.

## Dress rehearsal on made-up prices

`python -m cryptonian rehearse` runs all 48 settings on random prices that contain no edge: BTC and ETH, four
made-up histories, each with six test years. **It says nothing about profit on real markets.** It checks the program, and
whether a setting trades often enough to be judged.

| | Settings | Runs that reach 100 trades, with 40 in each direction |
|---|---|---|
| All four strategies on 4h candles | 24 | 96 of 96 |
| C on daily candles | 6 | 15 of 24 |
| A, B and F on daily candles | 18 | 2 of 72 |

- Averaged over all settings, trades lost about their costs, as they should. No run was liquidated.
- On 4h candles, fees and funding cost about 0.05 of the amount risked on each trade. The approved rules demand
  at least 0.10 after costs, so a 4h strategy needs about 0.15 before them.
- **Daily candles are mostly a wasted attempt.** On two coins they trade too rarely to pass, yet each one still raises
  the bar for the others. Real markets trend more than random prices, so the counts can differ.

## Limits of this test

- **Daily candles need 195 days to warm up.** The futures have existed only since July 2025, and spot prices may
  not be joined to them. So the confirmation stage sees only about five months of daily signals.
- **Volume in B is spot volume** before July 2025. It can behave differently from futures volume.
- **All coins in one direction share one risk budget**, so the first signal often blocks the others until its
  stop has moved up. More coins therefore add fewer trades than it seems.
- **XRP has a hole of about two and a half years.** The test program must start XRP after the hole, so that no
  trade is carried across it.

## Still to be fixed before the first real run

The test rules leave these open. They will be written down here before any real price is used.

1. The score that picks a setting in each three-year training window.
2. Which coin comes first when several signal in the same hour. The proposal is the order of the frozen list, by
   traded volume.
3. How longs and shorts are judged separately. The proposal is to pick settings on both together. If only one
   direction is then kept, that counts as a further attempt.
