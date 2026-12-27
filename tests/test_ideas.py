import copy
import datetime as dt
import json
import pkgutil

import pytest

from cryptonian import ideas, spot
from cryptonian.bars import DAY, HOUR
from cryptonian.coinbase import CoinbasePublic, seconds
from cryptonian.desk import Desk
from cryptonian.spikes import after_costs
from tests.fakes import FakeCoinbase
from tests.test_app import NOW, filled, phone  # noqa: F401

RAW = json.loads(pkgutil.get_data("cryptonian", "ideas.json"))
FOLLOW = NOW + 2 * DAY


def note(coin, group="picks", follow=FOLLOW, **kw):
    words = {p: "Some words." for p in ideas.PARTS}
    at = dt.datetime.fromtimestamp(follow, dt.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
    return dict({"coin": coin, "name": coin.title(), "group": group, "written": "2030-01-01", "follow": at, "en": words, "ro": words, "sources": [["A page", "https://example.com"]]}, **kw)


def pages(*notes, updated="2030-01-01"):
    return {"format": 1, "updated": updated, "ideas": list(notes)}


def book(mid, half=0.05):
    return {"bids": [(mid * (1 - half / 100), 1e9)], "asks": [(mid * (1 + half / 100), 1e9)]}


def bar(at, opened):
    return (at, opened, opened, opened, opened, 5)


@pytest.fixture
def world(filled):  # noqa: F811
    fake = FakeCoinbase(now=FOLLOW + HOUR)
    fake.ideas = pages(note("AAA"), note("BBB"), note("NEW", "new", FOLLOW + DAY))
    fake.bars = {"AAA-USD": [bar(FOLLOW - 60, 1.0), bar(FOLLOW + 120, 10.0), bar(FOLLOW + 180, 11.0)], "BBB-USD": [bar(FOLLOW + 7 * HOUR, 4.0)], "BTC-USD": [bar(FOLLOW, 200.0)],
                 "NEW-USD": [bar(FOLLOW + DAY, 1.0)]}
    fake.books = {"AAA-USD": book(12.0), "BBB-USD": book(4.0), "BTC-USD": book(220.0), "NEW-USD": book(1.0)}
    source, desk = CoinbasePublic(fake, clock=lambda: fake.now, sleep=lambda s: None, attempts=1), Desk(filled.paths[1])

    def at(moment):
        fake.now = moment
        ideas.update(desk, source, moment, lambda: False)
    return fake, desk, at


# Texts ---------------------------------------------------------------------------------------------
def test_the_texts_that_come_with_the_app_are_complete():
    known = ideas.parse(RAW)
    assert [i["coin"] for i in known["ideas"] if i["group"] == "picks"] == ["STRK", "ALGO", "ENA", "VVV", "HYPE"]
    assert {i["follow"] for i in known["ideas"] if i["group"] == "picks"} == {int(seconds("2026-12-27T09:40:00Z"))}
    for i in known["ideas"]:
        assert i["written"] <= known["updated"] and i["en"]["against"] and i["ro"]["against"] != i["en"]["against"], i["coin"]


@pytest.mark.parametrize("spoil", [
    lambda r: r.update(format=2), lambda r: r.update(ideas=[]), lambda r: r.update(updated="soon"), lambda r: r["ideas"][0].update(group="best"), lambda r: r["ideas"][0].update(coin="../x"),
    lambda r: r["ideas"][0].update(sources=[]), lambda r: r["ideas"][0].update(sources=[["x", "javascript:alert(1)"]]), lambda r: r["ideas"][0].update(sources=[["x", "http://a.b"]]),
    lambda r: r["ideas"][0]["ro"].pop("against"), lambda r: r["ideas"][0]["en"].update(why=" "), lambda r: r["ideas"][0]["en"].update(why=7), lambda r: r["ideas"][0].update(follow="later"),
    lambda r: r["ideas"].append(r["ideas"][0]), lambda r: r["ideas"][0]["en"].update(why="x" * 1501)])
def test_odd_texts_are_refused(spoil):
    raw = copy.deepcopy(RAW)
    spoil(raw)
    with pytest.raises(ValueError):
        ideas.parse(raw)


@pytest.mark.parametrize("raw", [None, [], "x", {}, {"format": 1}, {"format": 1, "updated": "2026-12-27", "ideas": [None]}])
def test_something_else_entirely_is_refused(raw):
    with pytest.raises(ValueError):
        ideas.parse(raw)


def test_newer_texts_are_read_once_a_day_and_older_ones_are_ignored(world):
    fake, desk, at = world
    reads = lambda: sum("githubusercontent" in c for c in fake.calls)  # noqa: E731
    at(FOLLOW + HOUR)
    assert [i["coin"] for i in ideas.texts(desk)["ideas"]] == ["AAA", "BBB", "NEW"]
    at(FOLLOW + 2 * HOUR)
    assert reads() == 1
    fake.ideas = pages(note("OLD"), updated="2026-01-01")
    at(FOLLOW + HOUR + DAY)
    assert reads() == 2 and ideas.texts(desk)["ideas"][0]["coin"] == "STRK"          # the copy that came with the app is newer


@pytest.mark.parametrize("answer", [None, {"format": 9}, "<html>"])
def test_without_new_texts_the_old_ones_stay_and_it_tries_again_after_six_hours(world, answer):
    fake, desk, at = world
    at(FOLLOW + HOUR)
    fake.ideas = answer
    at(FOLLOW + HOUR + DAY)
    assert ideas.texts(desk)["ideas"][0]["coin"] == "AAA" and desk.get("ideas.next") == FOLLOW + HOUR + DAY + 6 * HOUR


# On paper ------------------------------------------------------------------------------------------
def test_the_start_is_the_first_trade_after_the_time_in_the_text_and_never_moves(world):
    fake, desk, at = world
    at(FOLLOW + HOUR)
    assert ideas.result(desk, "AAA")["start"] == 10.0                                 # not 1.0, which was traded a minute too early
    assert ideas.result(desk, "BBB")["start"] is None and ideas.group(desk, "picks", fake.now)["result"] is None
    fake.bars["AAA-USD"] = [bar(FOLLOW, 5.0)]
    fake.ideas = pages(note("AAA", follow=FOLLOW + 5 * HOUR), note("BBB"), updated="2030-01-02")
    at(FOLLOW + 25 * HOUR)
    assert ideas.result(desk, "AAA")["start"] == 10.0 and ideas.result(desk, "AAA")["at"] == FOLLOW
    assert ideas.result(desk, "BBB")["start"] == 4.0                                  # it was first traded seven hours later


def test_results_are_after_costs_and_next_to_bitcoin_from_the_same_moment(world):
    fake, desk, at = world
    at(FOLLOW + 8 * HOUR)
    a, b, both, fee = ideas.result(desk, "AAA"), ideas.result(desk, "BBB"), ideas.group(desk, "picks", fake.now), spot.fee(desk)["share"]
    assert a["result"] == pytest.approx(after_costs(0.2, a["book"], fee)) and 0 < a["result"] < 0.2 and a["bitcoin"] == pytest.approx(after_costs(0.1, a["book"], fee), abs=1e-6)
    assert b["result"] < 0                                                            # same price, but both fees and the order book are paid
    assert both["result"] == pytest.approx((a["result"] + b["result"]) / 2) and both["n"] == 2 and both["ahead"] == 1 and both["early"]
    assert ideas.group(desk, "new", fake.now)["n"] == 0


def test_a_coin_stays_in_the_count_when_its_text_or_its_price_goes(world, filled):  # noqa: F811
    fake, desk, at = world
    at(FOLLOW + 8 * HOUR)
    fake.ideas, fake.books = pages(note("AAA"), updated="2030-01-02"), {k: v for k, v in fake.books.items() if k != "BBB-USD"}
    fake.books["BBB-USD"] = {"bids": [], "asks": []}
    at(FOLLOW + 33 * HOUR)
    assert ideas.group(desk, "picks", fake.now)["n"] == 2 and ideas.result(desk, "BBB")["ts"] == FOLLOW + 8 * HOUR and ideas.result(desk, "BBB")["result"] is not None
    rows = {r["coin"]: r for r in filled("ideas")["rows"]}
    assert "en" not in rows["BBB"] and rows["BBB"]["paper"]["start"] == 4.0 and rows["AAA"]["en"]["why"]


def test_the_line_starts_at_the_cost_and_grows_every_three_hours(world):
    fake, desk, at = world
    for h in range(8, 21):
        at(FOLLOW + h * HOUR)
    line = desk.get("ideas.line")
    assert [t for t, *_ in line] == [FOLLOW] + [FOLLOW + h * HOUR for h in (8, 11, 14, 17, 20)]
    assert -0.02 < line[0][1] < -0.009 and line[0][2] == pytest.approx(line[0][1])


def test_without_a_connection_it_stops_asking(world):
    fake, desk, at = world
    at(FOLLOW + 8 * HOUR)
    before = ideas.group(desk, "picks", fake.now)
    fake.fail, fake.calls = [OSError("down")] * 99, []
    at(FOLLOW + 10 * HOUR)
    assert len(fake.calls) == 3 and ideas.group(desk, "picks", fake.now) == before


def test_the_screen_works_before_anything_was_read(filled):  # noqa: F811
    d = filled("ideas")
    assert len(d["rows"]) == 9 and all(r["paper"] is None for r in d["rows"]) and d["groups"]["picks"]["n"] == 0 and d["line"] == []


def test_the_screen_warns_about_coins_that_coinbase_will_drop(world, filled):  # noqa: F811
    _, desk, at = world
    at(FOLLOW + 8 * HOUR)
    desk.put("spot.ends", {"ts": NOW, "coins": {"AAA": {"at": NOW + 30 * DAY, "link": None}}})
    d = filled("ideas")
    assert d["rows"][0]["ends"]["at"] == NOW + 30 * DAY and d["rows"][1]["ends"] is None and d["groups"]["picks"]["result"] is not None and len(d["line"]) == 2
