# The recorder

Coinbase shows the current funding rate and open interest but keeps no public history of either.
An hour that nobody records is gone. The recorder saves them every minute, with spread, order-book
depth, margin rates and hourly candles. It needs no key and cannot trade.

## What it needs

- Any machine that is always on, with Debian or Ubuntu, Python 3.9 or newer and an internet connection.
- No extra Python packages, at most 200 MB of memory, and about 2.5 GB of disk a year for all 24 contracts.
- An old ARM box is good enough for recording. The live signal engine in Phase 3 should run on something sturdier.

## Install

As root on that machine:

```sh
apt install -y git python3 tzdata
git clone https://github.com/gruntoneer-maba/CryptonianSignal.git
cd CryptonianSignal
sh deploy/install-recorder.sh
```

Check it after two minutes:

```sh
cd /opt/cryptonian
runuser -u cryptonian -- python3 -m cryptonian --db /var/lib/cryptonian/market.sqlite status
```

`status` ends with exit code 1 when nothing was saved for five minutes, so another machine can use it
to raise an alarm. To update, run `git pull` and the install script again. Recorded data is kept.

## What it does when things go wrong

| Problem | Behaviour |
|---|---|
| Network or Coinbase failure | Retries, logs it once, carries on at the next minute |
| Restart or power cut | Starts again by itself, logs the gap, fetches missed candles. Missed funding and open interest cannot be recovered |
| Coinbase corrects a candle or a funding rate | Keeps the new value and logs the old one |
| Contract size, tick or status changes | Logs `CONTRACT_CHANGED` or `NOT_TRADABLE` |
| The machine's clock is wrong | Logs `CLOCK_DRIFT` |

The database is Coinbase market data. Do not publish it or put it in this repository.
