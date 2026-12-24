"""The statement check (core/coverage.py, on the Import page). Every transaction here is made up."""
import datetime as dt

import pandas as pd

from core import coverage, repo
from core.coverage import BEFORE, FULL, NONE, OPEN, PARTIAL
from core.parsers import card_label
from pages.import_statements.statement_check import UNUSED_ID
from support import find_props, id_key, texts, transactions

TODAY = dt.date(2026, 12, 15)
NO_IMPORTS = pd.DataFrame(columns=["card", "period_start", "period_end"])


def rows_for(card, dates):
    return pd.DataFrame({"Date": pd.to_datetime(list(dates)), "Card": card})


def bmo_without_august():
    """Four transactions a month in 2026, none in August, the last on Dec 10."""
    dates = []
    for m in range(1, 12):
        if m == 8:
            continue
        last = pd.Period(f"2026-{m:02d}", freq="M").end_time.day
        dates += [f"2026-{m:02d}-{d:02d}" for d in (1, 11, 21, last)]
    return rows_for("bmo_cashback", dates + ["2026-12-01", "2026-12-10"])


def scene_with_a_hole():
    """Every 5 days from May 8 to Sep 5, then Oct 5 to Nov 24."""
    dates = list(pd.date_range(end="2026-09-05", periods=25, freq="5D")) + \
        list(pd.date_range("2026-10-05", periods=11, freq="5D"))
    return rows_for("scotia_scene", dates)


def momentum_stopped():
    """Weekly from Jan 5 to Mar 30, 2025, and then never again."""
    return rows_for("scotia_momentum", pd.date_range("2025-01-05", "2025-03-30", freq="7D"))


def by_card(checks):
    return {c.card: c for c in checks}


def states(check):
    return [cell.state for cell in check.cells]


def spans(check):
    return [(g.start.isoformat(), g.end.isoformat(), g.trailing) for g in check.gaps]


# ---------- What's covered ----------

def test_a_month_with_nothing_in_it_is_missing():
    check = coverage.check(bmo_without_august(), NO_IMPORTS, today=TODAY)[0]
    assert check.card == "bmo_cashback" and check.through == dt.date(2026, 12, 10)
    assert [str(cell.month) for cell in check.cells][::11] == ["2026-01", "2026-12"]
    assert states(check) == [FULL] * 7 + [NONE] + [FULL] * 3 + [OPEN]
    assert spans(check) == [("2026-08-01", "2026-08-31", False), ("2026-12-11", "2026-12-15", True)]
    assert check.gaps[0].whole_months() == [pd.Period("2026-08", freq="M")]
    assert not check.weekly, "four transactions a month"


def test_weeks_missing_inside_months():
    check = coverage.check(scene_with_a_hole(), NO_IMPORTS, today=TODAY)[0]
    assert check.through == dt.date(2026, 11, 24)
    assert states(check) == [BEFORE] * 4 + [FULL] * 4 + [PARTIAL, PARTIAL, PARTIAL, OPEN]
    assert [cell.missing for cell in check.cells[8:11]] == [25, 4, 6]
    assert spans(check) == [("2026-09-06", "2026-10-04", False), ("2026-11-25", "2026-12-15", True)]
    assert check.gaps[0].whole_months() == []
    assert check.weekly, "a transaction every 5 days"


def test_an_imports_period_counts_even_without_transactions():
    imports = pd.DataFrame([
        {"card": "scotia_scene", "period_start": "2026-11-01", "period_end": "2026-11-30"},
        {"card": "scotia_scene", "period_start": None, "period_end": None},
        {"card": "scotia_scene", "period_start": "not a date", "period_end": "2026-12-01"},
    ])
    check = coverage.check(scene_with_a_hole(), imports, today=TODAY)[0]
    assert check.through == dt.date(2026, 11, 30)
    assert states(check)[10] == FULL
    assert spans(check)[-1] == ("2026-12-01", "2026-12-15", True)


def test_days_you_didnt_use_a_card_count_as_covered():
    rows = pd.concat([bmo_without_august(), scene_with_a_hole()])
    unused = [["bmo_cashback", "2026-08-01", "2026-08-31"],
              ["scotia_scene", "2026-09-06", None],  # until the card's next transaction
              ["bmo_cashback", "not a date", None], ["too short"]]
    checks = by_card(coverage.check(rows, NO_IMPORTS, unused, today=TODAY))
    assert states(checks["bmo_cashback"])[7] == FULL
    assert spans(checks["bmo_cashback"]) == [("2026-12-11", "2026-12-15", True)]
    assert spans(checks["scotia_scene"]) == [("2026-11-25", "2026-12-15", True)]
    assert states(checks["scotia_scene"])[8:10] == [FULL, FULL]


def test_a_card_you_stopped_using_shows_until_you_say_so():
    rows = pd.concat([bmo_without_august(), momentum_stopped()])
    check = by_card(coverage.check(rows, NO_IMPORTS, today=TODAY))["scotia_momentum"]
    assert states(check) == [NONE] * 11 + [OPEN]
    assert spans(check) == [("2025-03-31", "2026-12-15", True)]

    unused = coverage.add_unused([], "scotia_momentum", "2025-03-31", None)
    assert unused == [["scotia_momentum", "2025-03-31", None]]
    assert [c.card for c in coverage.check(rows, NO_IMPORTS, unused, today=TODAY)] == ["bmo_cashback"]


def test_saying_so_twice_is_kept_once():
    unused = coverage.add_unused(None, "bmo_cashback", "2026-08-01", "2026-08-31")
    assert coverage.add_unused(unused, "bmo_cashback", "2026-08-01", "2026-08-31") == unused
    assert len(coverage.add_unused(unused, "bmo_cashback", "2026-09-01", None)) == 2


def test_how_far_back_each_banks_csv_reaches():
    assert coverage.csv_reach("bmo_cashback") == ("BMO", 3)
    assert coverage.csv_reach("scotia_scene") == ("Scotia", 24)
    assert coverage.csv_reach("demo_everyday") is None


def test_whole_months_of_a_gap():
    gap = coverage.Gap("bmo_cashback", dt.date(2026, 7, 15), dt.date(2026, 10, 31))
    assert gap.days == 109
    assert [str(m) for m in gap.whole_months()] == ["2026-08", "2026-09", "2026-10"]


# ---------- On the Import page ----------

def recent_data():
    """
    BMO: four transactions a month for the six months before this one,
    except the fourth month back. Scotia Momentum: weekly, until 100 days ago.
    """
    today = dt.date.today()
    this_month = pd.Period(today, freq="M")
    skipped = this_month - 4
    rows = []
    for month in pd.period_range(this_month - 6, this_month - 1, freq="M"):
        if month == skipped:
            continue
        rows += [(day.date().isoformat(), 12.0, "SAFEWAY", "bmo_cashback", "Groceries")
                 for day in (month.start_time, month.start_time + pd.Timedelta(days=10),
                             month.start_time + pd.Timedelta(days=20), month.end_time.normalize())]
    rows += [((today - dt.timedelta(days=100 + 7 * k)).isoformat(), 8.0, "COMPASS", "scotia_momentum", "Transit")
             for k in range(10)]
    repo.import_transactions([{"name": "a.csv", "card": None}], transactions(rows))
    return today, skipped


def unused_id(card, start, end):
    return {"type": UNUSED_ID, "card": card, "start": start, "end": end}


def click(client, component_id):
    return client.call((component_id, "n_clicks"), {(id_key(component_id), "n_clicks"): 1})


def test_the_statement_check_says_whats_missing(client):
    today, skipped = recent_data()
    panel = find_props(client.visit("/import"), "import-card-status")
    words = texts(panel)
    assert "Have you imported everything?" in words
    assert any(w.endswith(f"Last import {today:%b} {today.day}.") for w in words)
    assert card_label("bmo_cashback") in words and card_label("scotia_momentum") in words

    month = skipped.strftime("%B")
    assert f"{card_label('bmo_cashback')}: nothing in {month}" in words
    assert ("Import its statement, or say you didn't use the card then. That's further back than BMO's CSV "
            "reaches, so use the PDF statement.") in words
    stopped = today - dt.timedelta(days=99)
    when = f"{stopped:%b} {stopped.day}" + ("" if stopped.year == today.year else f", {stopped.year}")
    assert f"{card_label('scotia_momentum')}: {when} onward not imported yet" in words
    assert "Didn't use it" in words and "Stopped using it" in words

    gap = unused_id("bmo_cashback", skipped.start_time.date().isoformat(), skipped.end_time.date().isoformat())
    words = texts(click(client, gap)["import-card-status"]["children"])
    assert not any("nothing in" in w for w in words)
    assert repo.get_setting(coverage.UNUSED_SETTING) == [["bmo_cashback", gap["start"], gap["end"]]]

    out = click(client, unused_id("scotia_momentum", stopped.isoformat(), ""))
    assert "Nothing: every card's statements are in, up to its latest import." in texts(out["import-card-status"])
    assert repo.get_setting(coverage.UNUSED_SETTING)[-1] == ["scotia_momentum", stopped.isoformat(), None]
