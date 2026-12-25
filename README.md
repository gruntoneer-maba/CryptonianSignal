# CryptonianSignal

Research tools for two Coinbase-listed futures, `BIP-20DEC30-CDE` (BTC) and `ETP-20DEC30-CDE` (ETH).
The goal is to find out honestly whether any simple strategy survives its costs. Signals and an
Android app come later, and only if something does.

**Status: Phase 1 of 5. No strategy has been tested, so there is no evidence of an edge.**

This software never places orders, holds funds or asks for an API key. It is not financial advice.
Futures can lose more than you expect, and quickly.

## What is here

| Part | What it does |
|---|---|
| `contracts` `funding` `margin` `costs` | Contract maths, checked against Coinbase's published examples |
| `risk` | Sizes from the stop distance first. Blocks trades that break the limits |
| `coinbase` `store` `recorder` `health` `sessions` | Read-only market data, stored in UTC, with gap, bad-tick, stale-feed and contract-change checks |
| `strategy` `backtest` `causality` | One strategy interface for backtest, paper and live, and a check that no strategy sees the future |
| `stress` `metrics` `validation` | Gaps, outages, funding spikes, ruin, walk-forward windows, a holdout that opens once, and a count of every variant tried |
| `benchmarks` `regime` `proxy` `rolls` | What a strategy must beat, market conditions, spot-against-futures comparison, and joining dated contracts |

## Use

Python 3.9 or newer. There are no other packages to install, except `tzdata` on Windows
(`pip install tzdata`).

```sh
python -m cryptonian fetch     # download candle history, about 4 minutes the first time
python -m cryptonian health    # gaps and bad data
python -m cryptonian proxy     # how far spot differs from the futures
python -m cryptonian smoke --contract BTC --data NATIVE   # random trades, to check the accounts
python -m cryptonian size --contract ETH --direction long --entry 2000 --stop 1900 --equity-eur 10000 --eurusd 1.1
python -m cryptonian record    # save funding and open interest every minute
```

Tests: `pip install pytest`, then `python -m pytest`.

- [The recorder, and how to install it](docs/RECORDER.md)
- [Proposed pass and fail rules for Phase 2](docs/PHASE2_PROTOCOL.md)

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
