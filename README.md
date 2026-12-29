# CryptonianSignal

Research tools for the perpetual-style crypto futures listed on Coinbase Derivatives: BTC, ETH, 21
smaller coins from SOL and XRP to ZEC, and gold-backed PAXG. The goal is to find out honestly whether
any simple strategy survives its costs. The Android app records the market and will signal only for
strategies that pass. Until then it says to stand aside. It also reports spikes in spot coins and follows a few ideas on paper, and calls neither a signal.

**Status: preparing Phase 2 of 5. Four strategies are written but have run on made-up prices only, so there
is no evidence of an edge.**

This software never places orders or holds funds. The app can read your own Coinbase account with a key that may only view, and refuses any other. It is not financial advice.
Futures can lose more than you expect, and quickly.

## What is here

| Part | What it does |
|---|---|
| `contracts` `funding` `margin` `costs` | Contract maths, checked against Coinbase's published examples |
| `risk` | Sizes from the stop distance first. Blocks trades that break the limits. All coins in one direction count as one bet, gold apart |
| `coinbase` `store` `recorder` `health` `sessions` | Read-only market data, stored in UTC, with gap, bad-tick, stale-feed and contract-change checks |
| `strategy` `backtest` `causality` | One strategy interface for backtest, paper and live, and a check that no strategy sees the future |
| `stress` `metrics` `validation` | Gaps, outages, funding spikes, ruin, walk-forward windows, a holdout that opens once, and a count of every variant tried |
| `strategies` `rehearsal` | The four Phase 2 strategies with their 24 fixed settings, and a dress rehearsal on made-up prices |
| `evaluate` `judge` | Applies the approved pass and fail rules from start to finish, with real prices locked until the coin list is frozen |
| `live` `approved` `scene` `app` `watch` `desk` | The app's engine: the backtester run up to this hour, what each screen shows, alerts, the owner's limits and journal |
| `spot` `spikes` `fast` | Which spot coins are watched, what counts as a spike, and the live connection. Buying spikes failed its backtest |
| `bursts` | Coins that trade far more than their usual in five minutes. Information only, not tested |
| `urges` | Coins the owner was tempted to buy, and what that would have brought |
| `spike_history` `spike_test` `breakout_test` `panic_test` | Tests of three ideas for spot on past prices: buying spikes, buying breakouts to hold for days, and buying after panic selling. All three failed |
| `ideas` | Why some coins could succeed, what speaks against them, and their results on paper |
| `account` | Reads the owner's Coinbase account with a view-only key |
| `phone` `app/` `android/` | The Android app: recorder, screens in English and Romanian, phone and email alerts. It runs the same Python code |
| `universe` | Which coins are liquid enough to test, and what one contract costs |
| `benchmarks` `regime` `proxy` `rolls` | What a strategy must beat, market conditions, spot-against-futures comparison, and joining dated contracts |

## Use

Python 3.9 or newer. There are no other packages to install, except `tzdata` on Windows
(`pip install tzdata`).

```sh
python -m cryptonian fetch     # download candle history, about 15 minutes the first time, or name coins: fetch BTC ETH
python -m cryptonian health    # gaps and bad data
python -m cryptonian proxy     # how far spot differs from the futures
python -m cryptonian smoke --contract BTC --data NATIVE   # random trades, to check the accounts
python -m cryptonian size --contract ETH --direction long --entry 2000 --stop 1900 --equity-eur 10000 --eurusd 1.1
python -m cryptonian universe --eurusd 1.1   # liquidity checks, contract value, smallest account
python -m cryptonian calibrate # use recorded spreads and margins instead of placeholders
python -m cryptonian rehearse  # all Phase 2 settings on made-up prices, a few minutes
python -m cryptonian evaluate --data MADE-UP --trend 0.2   # the full verdict, on made-up prices with a planted edge
python -m cryptonian freeze    # freeze the coin list, once, after 14 days of recorded quotes
python -m cryptonian evaluate --data REAL   # locked until the list is frozen
python -m cryptonian record    # save funding and open interest every minute
python -m cryptonian import F  # take in a recording saved by the phone app
```

Tests: `pip install pytest`, then `python -m pytest`.

- [The Android app](docs/APP.md)
- [The recorder, and how to install it](docs/RECORDER.md)
- [Approved pass and fail rules for Phase 2](docs/PHASE2_PROTOCOL.md)
- [The Phase 2 strategies and their fixed settings](docs/PHASE2_STRATEGIES.md)
- [How the approved rules are applied](docs/PHASE2_EVALUATION.md)

## Rules the backtester follows

- Signals use closed candles and fill at the next open, or not at all if price has moved too far.
- If one candle touches both the stop and the target, the stop was hit first.
- A stop that price jumps over fills at the open on the far side.
- Every fill pays the spread, slippage and fees, rounded to the tick against you.
- Liquidation uses the candle's worst price, with overnight margin at all times.
- A 1% daily or 3% weekly loss stops new trades. A 10% drawdown closes everything.
- Bad or missing data blocks signals for 24 hours.

## Assumptions to replace with your own

Fees, spreads, slippage, margin rates and the liquidation level in `cryptonian/config.py` are
cautious guesses, not quotes. Copy `config.example.json` to `config.local.json` and edit it. Git
ignores that file, along with all market data.

## Market data

Coinbase's terms restrict redistributing its data and figures derived from it. This repository
contains neither. Each user downloads their own copy.

## Licence

MIT, see [LICENSE](LICENSE).
