# The Android app

One app that records the market, runs the approved strategies on the phone and sends alerts to the phone and by
email. It also watches spot coins for spikes and follows a few ideas on paper. It never places an order. If you like, it reads your own Coinbase account with a key that may only view.

**It says stand aside until a strategy has passed.** `cryptonian/approved.py` lists the strategies that have passed
the [approved rules](PHASE2_PROTOCOL.md) on real prices. The list is empty, and no strategy or benchmark touches
real prices while it is. A test makes the build fail if one does. To see the screens in use, switch on made-up
prices in Settings. They are random and marked on every screen.

## How it fits together

```
app/        screens: Preact and TypeScript in a Capacitor WebView
android/    the phone: wake-ups, notifications, files, encrypted keys
cryptonian/ the engine: Python, copied into the app unchanged by Chaquopy
```

- **One strategy code.** `live.py` is the backtester itself, run up to the current hour. Paper trading and backtest
  can't drift apart, because there is nothing separate to drift. Tests check that later candles never change earlier
  signals.
- **The same result on the phone.** Settings has an engine check. It runs all four strategies on made-up prices and
  compares every signal, trade and account value with the computer's. The emulator test repeats it for each change.
- **Recording comes first.** Every ten minutes the phone saves quotes, and only then looks for signals, on a separate
  thread. A failure there can't delay or damage the recording, which has a database of its own.
- **Signals need no live feed.** They come from closed 4-hour candles, so asking every ten minutes loses nothing. Only
  the spike alerts below keep a connection open, and only if you turn them on.

## The first screen

It looks like a trading desk: dark panels, a price ticker, candles, a ring and an orbit of coins. Every figure comes from
the engine. The 48 spokes of the ring are BTC's last 48 hourly moves, the coins show their last 24 hours, and the needle
moves only when there is a signal you may follow. The threads between them and the slow ripple are decoration. Nothing on it is a forecast
or a probability. A stamp at the top says "Paper only", or "Simulation" when the prices are made up. Movement stops
off screen, when the phone asks for less motion, with the switch in Settings, or by itself on a phone that draws fewer
than 25 pictures a second.

## Euros

Coinbase quotes these markets in dollars, and the engine, the recording and the journal keep dollars. Only what the owner reads is in euros:

- **The rate** is Coinbase's own bitcoin price in dollars divided by the one in euros (`watch.update_eurusd`), renewed every six hours. Settings
  shows it with its time. After a day without a new one every screen says so. Without any rate the app shows dollars, marked as such, and never guesses.
- **On the screens** `format.ts` turns dollars into euros. Prices to look up or type at Coinbase keep the dollar figure in small print, and a
  price field can be switched between the two currencies. A typed number is stored exactly as typed in dollars, or converted once.
- **In alerts and emails** `euro.py` does the same, with the dollar price in brackets.
- **The spot budget** is kept in euros since it is typed in euros, so it doesn't drift with the rate. One typed in dollars earlier goes on until it is replaced.
- Percentages, signals and stop alerts follow the dollar price. Charts use today's rate for older prices, a closed trade that of its last day.

## Signals, risk and the two markets

The Signals page has a tab for futures and one for spot. A future can be long or short with borrowed money. A coin can only be bought
and sold. The spot tab is empty by rule until a way of trading spot has passed a test: spikes and ideas are kept out of it.
The risk is added up across both, with one figure for all coins falling 10% at once. It uses the coins that Coinbase reports, or those in the journal
if they are worth more.

Every card on these tabs and on the first screen that has a page behind it shows a › and opens that page wherever it is tapped. The magnifying
glass finds a coin among all dollar pairs and the 24 futures. The hourly list keeps every pair for that, also those too thin to be watched. Their
pages say so. There is no order by the day's rise, because that invites chasing.

## Check before you buy

`buycheck.py` reads one coin's order book and 30 days of hourly candles when the page opens, and then answers for any amount and stop without asking again.
It lists reasons against, in two groups. Stop: the account can't trade the coin, Coinbase will stop trading it, a loss limit is in force, buyers within 1% of the
price want less than the amount, or the amount is above the owner's limits at that stop. Think again: selling is costly (fewer than ten times the amount wanted within
1%, over 0.5% lost to the book, or under $250,000 traded a day), it rose 10% in a day or 25% in a week, the stop is closer than the coin's normal daily range, it is new, or
it takes limit orders only. These lines are judgement, not test results, and the page never says that buying is a good idea.

## Alerts

| Alert | When |
|---|---|
| Signal | An approved strategy enters or exits, once |
| Your limits | A daily, weekly or 10% loss limit is reached |
| Your open trade | Funding is expensive, margin went up, or the weekly closure is near |
| Spike | A spot coin jumps, see below. News, not a signal |
| Unusual volume | A spot coin trades many times its usual volume in five minutes, see below. News, not a signal. Off at first |
| Stop of a coin you own | A coin in the connected Coinbase account traded at or below the price you chose. Checked every ten minutes, and live while spike or volume alerts are on |
| No stop alert | A new coin worth more than €1 appears in that account. Asked once |
| Your spot coin | The price reaches your target or stop, turns back from its high, or the hour is over |
| Recording stalled | Nothing saved for 45 minutes |

Alerts can be late or missing. **They don't replace a stop order at Coinbase.** Quiet hours remove the sound, not the
alert. Spike and volume alerts rest in quiet hours, except for a spot coin you hold.

Email goes from the phone straight to [resend.com](https://resend.com), with a key of your own that may only send.
Resend's test sender delivers only to the address of your own account. The key is encrypted by the Android Keystore
and is not in the backup. A dead phone can't send anything, so silence is reported by
[healthchecks.io](RECORDER.md#on-an-android-phone).

## Spot coins and spike alerts

**Buying after a spike was tested and failed.** In a backtest on past prices from 2021 to mid-2026 every version lost money on
average, before and after fees. The alert tells you what happened. It is not a LONG signal, and it says so.

- **Which coins.** `spot.py` lists by rule, every hour: dollar pairs with more than $250,000 traded in 24 hours, without
  stablecoins and wrapped coins. A coin that the connected account can't trade is left out of the alerts. Each coin
  shows how far it must rise before a $250 purchase pays for both fees and the spread. The fee is the account's own, or
  0.50% for each side until an account is connected.
- **What a spike is.** `spikes.py` holds every number: up at least 5% (8% or 12% if you prefer) within 5 minutes, at least
  $50,000 traded in those minutes, at least 10 times the usual amount, and a week of trading history. Then six hours of
  silence for that coin. The backtest imported the same functions, so its result is about these alerts.
- **How it listens.** `fast.py` follows Coinbase's public `ticker_batch` channel, which reports each coin that moved every
  five seconds. When a price is up enough, it asks for the coin's minute candles to check the volume and for the order
  book to know the cost, and then tells you. It runs on a thread and a wake lock of its own inside the recorder's service.
  The recorder's alarm restarts it if it ends or hangs.
- **What it costs.** On a computer it used about 290 MB a day on a quiet evening. Battery use on a real phone is not
  measured. "Only on Wi-Fi" is a choice on the same screen.
- **How fast it is.** The practice alert goes the same way as a real one and measures the time from a planned moment to
  the notification. The emulator test does this in Android's deep sleep. A real phone can be slower.
- **Scorecard.** `score.py` notes what a purchase two minutes after each alert was worth after an hour and after a day, costs
  paid. It is a record, not a test. It never looks up alerts before 1 January 2027 or coins that also have a future, because
  those prices stay unseen, for a later spike test and for the final check of the futures tests.
- **Why there was no alert.** The spike screen lists the day's largest rises among all dollar coins, watched or not, each
  with the alert it caused or the reason that there was none. The first screen says whether the watch is running.
- **Coins that Coinbase will stop trading** carry a warning with the date in the lists, on the account screen and in a
  spike alert. The source is the notices on [status.exchange.coinbase.com](https://status.exchange.coinbase.com), read
  every six hours. The `limit_only` mark is not used for this, because Coinbase also sets it for other reasons.
- **After you buy.** The app can't see spot purchases. You enter one, choose one of four exit rules, and get an alert when
  it is reached. The failed backtest covered all four. The budget for spot and the risk limit cap the suggested amount.

## Unusual volume

**Information, not a signal, and not tested.** `bursts.py` compares what each watched coin traded in the last five minutes with
its own average for five minutes over the last 24 hours. Large volume does not say where the price goes next, so the price change
over the same minutes always stands beside it. The spike rule is not touched by any of this.

- **The list** asks Coinbase for the minute candles of every watched coin when the page opens, one after another, which takes about
  ten seconds. From 10 times the usual and $50,000 a coin is listed as unusual. The others follow below.
- **The alerts** are off at first. `fast.py` adds up how much the 24-hour volume of a coin grew from message to message. That is
  only an estimate, so the candles are asked before anything is told. The owner chooses 20, 50 or 100 times the usual. Then six
  hours of silence for that coin, and no second alert within ten minutes of a spike alert about it.
- **The record.** While live prices are on, for either kind of alert, each burst is kept, and the scorecard shows on its second
  tab what buying after it was worth, by the same rules as for spikes. Coins with a rising and with a falling price are counted apart.

## Urges

**A mirror for impulses, not a signal.** One tap on "I'm tempted to buy" on a coin's page keeps the coin and the time, nothing
else, so it works offline and at once. `urges.py` later looks up the price in the first minute after the tap and after an hour,
a day and a week, takes off the fees and the order book, and adds the results up as if 100 euros had gone into each. Gains and
losses are shown alike, always with their number.

- Tapping the same coin again within an hour counts once. A coin that the owner really bought within a day is left out.
- The prices that the tests still need stay untouched, by the scorecard's rule: taps before 1 January 2027 are not counted, and
  coins that also have a future are kept and scored once the futures' final check has been opened.
- Urges are part of the backup. Delete my data removes them.

## Ideas

**Opinions, not signals, and not tested.** The Ideas page says for each coin what it does, why it could succeed, the strongest
argument against it, what to watch, and where that comes from.

- **The texts** are in [`cryptonian/ideas.json`](../cryptonian/ideas.json), in English and Romanian. An AI writes them from public sources. The app
  carries a copy and looks once a day for a newer one in this repository. `ideas.py` accepts only plain texts and https links.
  The aim is to renew them about once a week. After 14 days without news, the page says that they are old.
- **On paper.** Each coin gets the same made-up $100 at the first price traded at or after its `follow` time. The result is what
  selling now would leave after both fees and the order book, next to bitcoin bought at the same moments and to cash. The phone reads the prices
  itself, so this repository holds none.
- **No second chances.** A start never moves, and a coin stays in the count when its text is removed. When you edit the file, raise `updated`,
  and never set `follow` to a time that has passed.
- A handful of coins over a few weeks proves nothing. The first look back is after 28 days.

## Your Coinbase account

Optional, on the "Coinbase account" screen. Once an hour, and when you open the screen, the app reads cash, spot coins with their
last price, open positions and futures trades, and puts each trade in the journal as real. Once a day it reads your spot fee and which spot coins you may trade. The key stays on the Java side (`CoinbaseKey.java`), encrypted by the Android
Keystore. It signs a token for one address at a time, and only for GET on these seven:

`key_permissions`, `accounts`, `cfm/balance_summary`, `cfm/positions`, `orders/historical/fills`, `products`,
`transaction_summary`

- **Only a key that can do nothing but look.** The app asks Coinbase what the key may do before every reading. If it can
  trade or transfer, or Coinbase does not say clearly that it can't, the app refuses it. A key that gains such a right
  later is deleted, with an alert.
- **What it can't know, it says.** The list of trades holds no stops, so the owner writes them down, and until then the
  whole position counts as at risk. Funding is estimated from the recorded rates, or marked unknown.
- **What Coinbase doesn't show is marked as not shown.** Whether these addresses answer for a futures account in Ireland
  is not documented, and older trades may need extra confirmation that a key can't give. The
  tests use a stand-in for Coinbase with made-up accounts.
- **Spot coins are shown at the last Coinbase price** in dollars, or in euros if there is no dollar price. A coin
  without a price is listed but not counted. They are not part of the account size that limits the risk, and the
  app suggests no size while more than 5% of the money is in coins. Coinbase does
  not say whether staked or lent coins are in its list, so the screen says that they may be missing.
- Trades from before the connection count in the results, not in the loss limits.

The key must be made with the ECDSA algorithm at
[portal.cdp.coinbase.com](https://portal.cdp.coinbase.com/api-keys/secret), with only the View permission.

## Limits

Risk for each trade is 0.25% (at most 0.5%), total leverage 0.33, losses 1% a day and 3% a week, and everything stops
at a 10% fall. Making a limit tighter works at once. Making it looser waits 24 hours, also through a backup.
The journal marks broken rules by itself: no signal, too much risk or leverage, adding to a loser, a widened stop,
trading during a loss limit, going over the spot budget.

## Data

Everything stays on the phone: `market.sqlite` holds the recording, `signals.sqlite` the settings, journal, candles
and alerts. The app contacts Coinbase for public prices and notices and, if you connect it, your own account. Once a day it reads the texts of the Ideas page from
raw.githubusercontent.com. It contacts resend.com and healthchecks.io if you set them up, and nothing else. The backup holds settings, journal and stop alerts, encrypted with AES-256-GCM and a key derived from your password
(PBKDF2, 600,000 rounds). The email key and the Coinbase key are not in it. A forgotten password can't be recovered.

The weekly backup (`Backup.java`) writes the same file into a folder you choose, reads it back and keeps the last four. The phone
stores the key made from the password, encrypted by Android, never the password. It runs after a recording round between 9:00
and 21:00, or when the app is opened. A failure gives one notification and is tried again after six hours.

## Not there yet

- A warning before a contract expires. These contracts expire in December 2030.
- Paper results of strategies. They start when a strategy is approved.

## Build

Node 24, JDK 21, Android SDK 37 and Python 3.13.

```sh
cd app && npm ci && npm test && npm run sync   # screens, then copies them into android/
cd ../android && ./gradlew :app:assembleDebug
```

To see the screens in a desktop browser: `cd app && npm run build && python dev/server.py --filled`.

Release builds read `CRYPTONIAN_KEYSTORE` and `CRYPTONIAN_KEYSTORE_PASSWORD`. The signing key is never in this
repository. Build releases from `main`: the version number is the number of commits. An update keeps the recording as
long as the application ID, the signing key and the name `market.sqlite` stay the same, and
`android/smoke_test.py` tests exactly that against the version before.

## Third-party parts

Python (PSF licence), Chaquopy (MIT), Capacitor (MIT), AndroidX (Apache 2.0), Preact (MIT), Atkinson Hyperlegible Next
and JetBrains Mono (SIL OFL 1.1), certifi (MPL 2.0), OpenSSL (Apache 2.0), SQLite (public domain), tzdata (Apache 2.0)
and websockets (BSD 3-Clause).
