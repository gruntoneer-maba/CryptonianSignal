# Phase 0: venue verification

Checked 25 December 2026. Research only: no account, API key or order was used.

This is the public version. It leaves out personal details, and all Coinbase market data and figures calculated from it, because Coinbase's market data terms restrict redistribution. Nothing here is financial advice, and **no strategy has been tested, so there is no evidence of an edge.**

## Gate status: STOP, conditional pass

An account check confirmed that the BTC and ETH contracts are offered by CBFSE, and that they match the API listing. The fee after the current promotion, the close-out level and negative balance protection are not verified, so the gate stays closed for real money. Phase 1 goes ahead as **research and paper trading only**.

**Labels**

- **VERIFIED**: read directly in the primary source, or tested on the live API.
- **EXCERPT**: stated on an official Coinbase page, but seen only through search excerpts, because coinbase.com and help.coinbase.com refuse automated reading. Treat as unverified.
- **UNVERIFIED**: sources conflict or are silent.
- **NOT AVAILABLE**: not offered or not published.

## Access from Ireland

| Item | Status | Finding |
|---|---|---|
| Legal entity | VERIFIED | Coinbase Financial Services Europe Ltd (CBFSE), CySEC licence 374/19 ([register](https://www.cysec.gov.cy/en-GB/entities/investment-firms/cypriot/84044/)) |
| Permission to serve Ireland | VERIFIED | Ireland is on CBFSE's cross-border list (same register) |
| Availability | VERIFIED for both contracts by an account check | Coinbase [announced 26 European countries](https://www.coinbase.com/blog/futures-contracts-europe), but no list naming Ireland was found |
| Products | EXCERPT | Crypto futures listed on Coinbase Derivatives (CDE). No commodity futures or prediction markets for EEA clients ([help](https://help.coinbase.com/en/coinbase/derivatives/us-derivatives-intro)) |
| Entry conditions | EXCERPT | Coinbase Luxembourg spot account, identity checks, appropriateness and target-market assessments |

## Contracts

| ID | Type | Size | Tick |
|---|---|---|---|
| `BIP-20DEC30-CDE` | BTC perpetual-style | 0.01 BTC | $5 |
| `ETP-20DEC30-CDE` | ETH perpetual-style | 0.1 ETH | $0.50 |

- **Dated contracts:** monthly BTC (`BIT`) and ETH (`ET`) futures also exist. They are out of scope, which avoids rolls.
- **Expiry of the perpetual-style contracts:** UNVERIFIED. Official sources conflict.
- **Hours:** VERIFIED. 24/7, with a weekly closure on Friday 16:00 to 17:00 US Central, moved to Thursday before a Friday holiday, plus a quarterly window of 3 to 4 hours ([docs](https://docs.cdp.coinbase.com/derivatives/introduction/market-hours)).
- **Price limits:** VERIFIED. 10% against an hourly reference price, then a two-minute halt. A stop cannot fill during a halt (same docs).

## Margin, liquidation, fees and funding

| Item | Status | Finding |
|---|---|---|
| Margin rates for EEA accounts | VERIFIED overnight, UNVERIFIED intraday | The overnight rate matches the public API. Intraday and overnight rates differ, and overnight is stricter |
| Liquidation | EXCERPT | Margin ratio is maintenance margin divided by equity. The standard trigger is 100%, but EEA retail clients [may be closed out at 66%](https://help.coinbase.com/en/coinbase/derivatives/us-derivatives-risk-management-and-liquidations) |
| Negative balance protection | EXCERPT | Stated for EEA retail clients |
| Standard fees for EEA accounts | UNVERIFIED | A promotional rate applies during the beta. Part of the fee is fixed per contract, so it weighs most on the small ETH contract |
| Funding formula | EXCERPT | Hourly, 75% current premium and 25% previous rate ([help](https://help.coinbase.com/en/coinbase/derivatives/us-perpetual-futures-overview)) |
| Funding payment time | UNVERIFIED | Official pages conflict |
| Funding history | NOT AVAILABLE | The exchange endpoint needs a participant key |

## API

Use the [Advanced Trade API](https://docs.cdp.coinbase.com/api-reference/advanced-trade-api/rest-api/introduction), `https://api.coinbase.com/api/v3/brokerage`. The Global Derivatives API at `drb.coinbase.com/api/v2` carries different contracts and must never be mixed in.

- **Keys:** public products, candles, order book, trades and WebSocket ticker need none (VERIFIED).
- **History:** native candles start in July 2025 (VERIFIED).
- **Open interest:** current value only. No history was found.
- **Limits:** fewer than 350 candles per request. [WebSocket](https://docs.cdp.coinbase.com/coinbase-app/advanced-trade-apis/websocket/websocket-rate-limits): 8 connections and 8 unauthenticated messages per second per IP (VERIFIED).
- **Terms:** personal and research use, no redistribution of data or works derived from it ([terms](https://www.coinbase.com/legal/market_data), EXCERPT).

## Regulatory risk

[ESMA said on 24 February 2026](https://www.esma.europa.eu/sites/default/files/2026-02/ESMA35-243228190-8024_-_Public_statement_on_derivatives_in_scope_of_the_CFD_product_intervention_measures.pdf) that products marketed as perpetual futures are likely to fall under national CFD rules. The [Irish CFD measure](https://www.centralbank.ie/docs/default-source/regulation/industry-market-sectors/investment-firms/mifid-firms/regulatory-requirements-and-guidance/central-bank-cfd-intervention-measure.pdf?sfvrsn=8) requires 50% initial margin on crypto, but excludes futures. A reclassification could raise margin sharply.

## Design decisions

**Approved**

1. Total effective leverage is capped at 0.33x, so that a 30% gap costs no more than the 10% drawdown limit.
2. Coinbase spot may stand in for price before native history begins. It must always be labelled as a proxy.
3. This repository is public under the MIT licence.
4. Futures work is research and paper trading only until a strategy passes and an account can hold one contract within the risk rules.

**Proposed, not yet approved**

1. Trade the perpetual-style contracts only.
2. Assume overnight margin and the 66% close-out at all times.
3. Research 4h and 1d before 1h.
4. Record funding, open interest, spread and depth from the first day of Phase 1. The volume and open interest breakout and the crowded-position reversal cannot be fully tested without that history.
5. Run the engine on a small VPS, with the old ARM device as an independent watchdog only. [Debian 11 support ended on 31 August 2026](https://www.debian.org/News/2026/20260831).

## Rules for this repository

Never commit market data, figures or charts derived from it, account details, personal details, API keys or other secrets.

Alerts can arrive late or not at all. They are not a substitute for a stop order resting on the exchange, and even a stop can slip.
