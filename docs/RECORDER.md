# The recorder

Coinbase shows the current funding rate and open interest but keeps no public history of either.
An hour that nobody records is gone. The recorder saves them every minute, with spread, order-book
depth, margin rates and hourly candles. It needs no key and cannot trade.

There are two ways to run it. The owner uses the **phone app**. The computer version does the same job every
minute and also saves candles.

## On an Android phone

The app in `android/` runs the same Python code. It needs Android 8 or newer on a 64-bit phone, uses roughly
400 MB of data a month if it never has Wi-Fi, and about 1.5 MB of storage a day.

1. Install the APK and tap **Start recording**.
2. Allow notifications and background use when the app asks. Without background use, Android stops it at night.
3. For an email when the phone goes silent, create a free check at [healthchecks.io](https://healthchecks.io) with
   a period of 30 minutes and a grace time of 1 hour, then paste its ping address into the app. A notification
   cannot do this job, because a dead phone sends none.
4. Every week or two, tap **Save a copy** and bring the file to a computer:

```sh
python -m cryptonian import recording-2026-01-08.sqlite.gz
```

The import skips what it already has and shows how many complete days each coin has.

What to expect:

- One pass every ten minutes. Android allows an app about one exact alarm in nine minutes while the phone sleeps.
- It starts again by itself after a restart or an update. After **Force stop** in the settings it stays off until
  you open it.
- Some makers, such as Xiaomi, Huawei, Oppo and Samsung, stop background apps more aggressively than plain Android.
  If you see gaps, [dontkillmyapp.com](https://dontkillmyapp.com) lists the setting to change for each brand.
- Uninstalling the app deletes the recording. Save a copy first.

To build it: Android SDK 36, JDK 17 or newer and Python 3.13, then `cd android && ./gradlew :app:assembleDebug`.
Release builds read `CRYPTONIAN_KEYSTORE` and `CRYPTONIAN_KEYSTORE_PASSWORD`. The key is never in this repository.

## On a computer

### What it needs

- Any machine that is always on, with Debian or Ubuntu, Python 3.9 or newer and an internet connection.
- No extra Python packages, at most 200 MB of memory, and about 2.5 GB of disk a year for all 24 contracts.
- An old ARM box is good enough for recording. The live signal engine in Phase 3 should run on something sturdier.

### Install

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

### What it does when things go wrong

| Problem | Behaviour |
|---|---|
| Network or Coinbase failure | Retries, logs it once, carries on at the next minute |
| Restart or power cut | Starts again by itself, logs the gap, fetches missed candles. Missed funding and open interest cannot be recovered |
| Coinbase corrects a candle or a funding rate | Keeps the new value and logs the old one |
| Contract size, tick or status changes | Logs `CONTRACT_CHANGED` or `NOT_TRADABLE` |
| The machine's clock is wrong | Logs `CLOCK_DRIFT` |

The database is Coinbase market data. Do not publish it or put it in this repository.
