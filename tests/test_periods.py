"""Date ranges and monthly averages (core/periods.py), shared by every page."""
import pandas as pd
import pytest

from core.periods import filter_period, monthly_average, monthly_totals
from support import ROOT_COLUMNS, year_of_data


def frame(rows):
    df = pd.DataFrame(rows, columns=ROOT_COLUMNS)
    df["Date"] = pd.to_datetime(df["Date"])
    return df


def test_months_without_spending_count_as_zero():
    rows, months = filter_period(frame(year_of_data(2025)), "all")
    assert len(months) == 12

    averages = monthly_average(rows, months, by="Category")
    assert averages["Travel"] == pytest.approx(100.0), "one $1,200 trip is $100 a month, not $1,200"
    assert averages["Groceries"] == pytest.approx(100.0)

    totals = monthly_totals(rows, months, by="Category")
    assert len(totals) == 24 and (totals["Amount"] == 0).sum() == 11


def test_by_year_and_custom_ranges():
    df = frame(year_of_data(2025))

    rows, months = filter_period(df, "by_year", 2025)
    assert len(rows) == 13 and len(months) == 12

    rows, months = filter_period(df, "by_year", 2024)
    assert rows.empty and len(months) == 0

    rows, months = filter_period(df, "custom", start="2025-03-01", end="2025-08-31")
    assert len(months) == 6 and monthly_average(rows, months) == pytest.approx(300.0)

    rows, months = filter_period(df, "custom", start="2025-11-01", end=None)
    assert len(rows) == 2 and [str(m) for m in months] == ["2025-11", "2025-12"]


def test_months_outside_the_data_dont_count():
    df = frame(year_of_data(2025))
    _, months = filter_period(df[df["Date"].dt.month.between(3, 10)], "by_year", 2025)
    assert [str(m) for m in months] == [f"2025-{m:02d}" for m in range(3, 11)]


def test_last12_is_the_last_12_full_months():
    this_month = pd.Timestamp.today().to_period("M")
    dates = [(this_month - k).to_timestamp() + pd.Timedelta(days=3) for k in range(15)]
    df = pd.DataFrame({"Date": dates, "Amount": 10.0, "Category": "Groceries"})

    rows, months = filter_period(df, "last12")
    assert len(months) == 12
    assert months[0] == this_month - 12 and months[-1] == this_month - 1
    assert len(rows) == 12


def test_a_group_column_with_no_values():
    df = pd.DataFrame({
        "Date": pd.to_datetime(["2025-01-05", "2025-03-05"]),
        "Amount": [1.0, 2.0],
        "Necessity": [None, None],
    })
    rows, months = filter_period(df, "all")
    assert list(monthly_totals(rows, months, by="Necessity").columns) == ["Month", "Necessity", "Amount"]
    assert monthly_average(rows, months, by="Necessity").get("Needs", 0.0) == 0.0
