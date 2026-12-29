import urllib.error

import pytest

from cryptonian.bars import DAY, HOUR
from cryptonian.coinbase import CoinbasePublic, DataError
from tests.fakes import FakeCoinbase, product


def client(fake):
    return CoinbasePublic(transport=fake, clock=lambda: fake.now, sleep=lambda s: None)


def test_only_closed_candles_are_returned_oldest_first():
    fake = FakeCoinbase(now=1_000_000)  # 277 hours and 2,800 seconds: hour 277 is still forming
    bars = client(fake).candles("BIP-20DEC30-CDE", 270 * HOUR, 300 * HOUR)
    assert [b.start // HOUR for b in bars] == list(range(270, 277))
    assert bars[0].close == 100.5


def test_long_history_is_split_into_allowed_requests_without_gaps_or_repeats():
    fake = FakeCoinbase(now=1_000 * HOUR)
    bars = client(fake).candles("BTC-USD", 0, 1_000 * HOUR)
    assert [b.start for b in bars] == [i * HOUR for i in range(1_000)]


MONDAY = 4 * DAY                               # 5 January 1970


def test_the_candle_of_a_whole_week_is_not_an_hour():
    fake = FakeCoinbase(now=30 * DAY)
    fake.wrong = {MONDAY: 900}
    starts = [b.start for b in client(fake).candles("XRP-USD", MONDAY - 2 * HOUR, MONDAY + 3 * HOUR)]
    assert starts == [MONDAY - 2 * HOUR, MONDAY - HOUR, MONDAY + HOUR, MONDAY + 2 * HOUR]
    fake.day_volume = 0                                         # no trade on that day at all
    assert MONDAY not in [b.start for b in client(fake).candles("XRP-USD", MONDAY, MONDAY + DAY)]


def test_a_busy_first_hour_stays_and_days_are_asked_only_when_needed():
    fake = FakeCoinbase(now=30 * DAY)
    client(fake).candles("XRP-USD", 0, 20 * DAY)
    assert not any("ONE_DAY" in url for url in fake.calls)
    fake.wrong, fake.day_volume = {MONDAY: 900}, 900 + 23 * 7
    assert client(fake).candles("XRP-USD", MONDAY, MONDAY + DAY)[0].volume == 900


def test_candles_are_split_before_a_range_that_is_not_hour_aligned():
    fake = FakeCoinbase(now=1_000 * HOUR)
    assert client(fake).candles("BTC-USD", 10, 2 * HOUR + 10)[0].start == HOUR


def test_snapshot_reads_funding_open_interest_spread_and_depth():
    s = client(FakeCoinbase()).snapshot("BIP-20DEC30-CDE")
    assert (s.funding_rate, s.funding_time, s.open_interest) == (0.00001, 997_200, 1000)
    assert (s.bid, s.ask, s.index_price) == (99_995, 100_005, 99_990)
    assert s.spread_bps == pytest.approx(1.0)
    assert (s.bid_depth_25bps, s.ask_depth_25bps) == (53, 4)
    assert (s.overnight_long, s.overnight_short) == (0.2, 0.25)


def test_missing_funding_is_none_never_zero():
    fake = FakeCoinbase()
    fake.products["BIP-20DEC30-CDE"] = product(funding="", funding_time=None)
    s = client(fake).snapshot("BIP-20DEC30-CDE")
    assert s.funding_rate is None and s.funding_time is None


def test_temporary_failure_is_retried():
    fake = FakeCoinbase()
    fake.fail = [urllib.error.URLError("down"), urllib.error.HTTPError("u", 503, "busy", {}, None)]
    assert client(fake).snapshot("BIP-20DEC30-CDE").last == 100_000


def test_permanent_refusal_is_not_retried():
    fake = FakeCoinbase()
    fake.fail = [urllib.error.HTTPError("u", 404, "no", {}, None)] * 9
    with pytest.raises(DataError):
        client(fake).snapshot("BIP-20DEC30-CDE")
    assert len(fake.calls) == 1


def test_retries_give_up_eventually():
    fake = FakeCoinbase()
    fake.fail = [urllib.error.URLError("down")] * 99
    with pytest.raises(DataError):
        client(fake).snapshot("BIP-20DEC30-CDE")
    assert len(fake.calls) == 5


def test_a_reply_without_prices_is_an_error_not_a_zero():
    fake = FakeCoinbase()
    fake.products["BIP-20DEC30-CDE"] = {"product_id": "BIP-20DEC30-CDE"}
    with pytest.raises(DataError):
        client(fake).snapshot("BIP-20DEC30-CDE")


def test_a_malformed_candle_reply_is_a_data_error():
    fake = FakeCoinbase()
    c = CoinbasePublic(transport=lambda url: ({"candles": [{"start": "x"}]}, 0), clock=lambda: fake.now, sleep=lambda s: None)
    with pytest.raises(DataError):
        c.candles("BTC-USD", 0, 2 * HOUR)


def test_all_products_are_read_with_one_request_plus_one_book_each():
    fake, ids = FakeCoinbase(), ["BIP-20DEC30-CDE", "ETP-20DEC30-CDE"]
    c = client(fake)
    together = c.live(ids)
    assert len(fake.calls) == 3
    assert {i: r[0] for i, r in together.items()} == {i: c.snapshot(i) for i in ids}


def test_one_bad_product_in_a_batch_leaves_the_others_usable():
    fake = FakeCoinbase()
    fake.products["BIP-20DEC30-CDE"]["price"] = "n/a"
    found = client(fake).live(["BIP-20DEC30-CDE", "ETP-20DEC30-CDE", "GONE"])
    assert isinstance(found["BIP-20DEC30-CDE"], DataError) and isinstance(found["GONE"], DataError)
    assert found["ETP-20DEC30-CDE"][0].last == 2_000


def test_a_malformed_batch_reply_is_a_data_error():
    c = CoinbasePublic(transport=lambda url: ({"products": None}, 0), clock=lambda: 0, sleep=lambda s: None)
    with pytest.raises(DataError):
        c.live(["BIP-20DEC30-CDE"])
