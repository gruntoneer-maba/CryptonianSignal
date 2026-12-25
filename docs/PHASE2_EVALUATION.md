# How the approved rules are applied

**Status: settled on 25 December 2026, before any strategy or benchmark was run on real prices.**

The [approved rules](PHASE2_PROTOCOL.md) say what must pass. This page says exactly how each line is
measured, so that nothing is left to decide after seeing a result. The code is `cryptonian/evaluate.py` (the
procedure) and `cryptonian/judge.py` (the 16 checks).

## Order of work

1. Every setting runs on BTC and ETH, in all training and test windows. All of them are logged as attempts.
2. For each test year, one setting is chosen from the three years before it, with a gap of 30 days.
3. Lines 1 to 12 are checked on BTC and ETH. **A strategy that fails here is finished.** Its results in other coins are
   never calculated.
4. The same settings run on the whole coin list, and lines 1 to 14 are checked.
5. The setting chosen from the last three years before July 2025 runs on the futures themselves (line 15).
6. The strongest strategy left may open the holdout, once (line 16). This is a separate command.

There are six test years, from the end of January 2019 to the end of January 2025.

## What the rules left open

| Question | Answer | Why |
|---|---|---|
| Which score picks a setting? | The highest Sharpe ratio after costs, among settings with at least 50 trades in the three training years | 50 in three years is the pace needed for 100 in six. A setting that rarely trades cannot be chosen |
| What if every setting lost money in training? | The least bad one is still traded | Sitting out the bad years would flatter the result |
| On which coins is it picked? | BTC and ETH only, then used for all coins | One set of settings, and smaller coins cannot influence it |
| Which coin goes first if several signal together? | The order in `contracts.py`, BTC first | It was fixed in Phase 1 |
| How are longs and shorts judged separately? | One run uses both, and each direction needs 40 trades. A run with only one direction is possible, but its settings count as new attempts | A second chance must cost something |
| How many attempts count? | All settings of all strategies, and never fewer than planned | |
| What is a year? | A test year, not a calendar year | |
| Which neighbours does line 11 look at? | Those one step from the final setting, over all six test years | |
| When does the funding spike of line 14 hit? | Each year, when the position was largest. The 50 outages hit in the same run | The worst moment, not a lucky one |
| How is the expected range of lines 15 and 16 found? | By drawing blocks of 20 neighbouring trades from the test years, 4,000 times | Trades of one spell win or lose together |

Line 15 also fails a result that is **better** than expected, because the approved rule asks for a result inside the
range. That can reject a good strategy.

## The lock on real prices

- `freeze` writes the coin list once. It refuses until every coin with quotes has 14 days of them, each with
  at least 20 different hours, and it stores the recorded spreads and margins with the list.
- `evaluate --data REAL` refuses without that list, and never loads prices from the holdout.
- `holdout` refuses a strategy that did not pass, or that is not the strongest candidate, and works once.

## Changes to the engine that this work led to

- **More room under the sudden-gap limit.** Positions grow with the price, so a book filled to the 10% limit could break it
  an hour later. New positions now fill at most 80% of it. This is stricter than before: at most 0.27x in BTC and ETH,
  and 0.16x in smaller coins.
- **Coins with very low prices paid too much in the stand-in data.** Prices were rounded to 0.0001 dollars, which is 10% of the
  price of a coin at 0.001. No real result was affected, because none exists.


## Trial runs on made-up prices

Eight-coin markets over the full calendar, all four strategies on 4h candles. **None of this says anything about real profits.**

| Made-up market | Strategy tests | Passed |
|---|---|---|
| Twelve without any edge | 48 | 0 |
| Four with a small planted trend | 16 | 0 |
| Four with a stronger planted trend | 16 | 4 |

The first row is what the rules are for. Zero of 48 is good, but it cannot prove that the true rate is zero. The other
two rows show the price. A small real edge would almost certainly be rejected, because six years are too short to tell
it from luck. Even a stronger one was missed 12 times out of 16.

**How line 7 estimates luck.** The published formula uses the spread between all attempts. If one idea works and another
does not, that spread is large for a good reason, and the formula mistakes it for luck. With it, all 16 tests in the
third row failed, and in 10 of them line 7 was the only failure on BTC and ETH.

The owner therefore chose a second estimate on 25 December 2026, before any real price was used. It assumes that no attempt
has an edge and uses only the length of the test. It asks for a Sharpe ratio of about 1.5 over six years with 24 attempts.
If all 24 were worthless and unrelated, one would get there by luck about once in 300 full tests. The table shows the results with
this estimate. It is the looser of the two, so line 7 matters more: in one market without an edge, it was the
only line that stopped a strategy on BTC and ETH. That strategy reached 39%, and the line asks for 95%.
