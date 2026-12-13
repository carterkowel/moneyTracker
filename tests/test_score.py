"""The spending score and the API that serves it to a desk gadget."""
import datetime as dt
import json

import pytest

from config import settings
from core import repo, score
from support import transactions

import api

CONFIG = score.load_config()
KEY = "k" * 24


def test_score_formula():
    # On pace is a 7; each 5% of the budget over pace costs a point
    assert score.score(750, 1500, 0.5, CONFIG) == 7
    assert score.score(825, 1500, 0.5, CONFIG) == 6
    assert score.score(675, 1500, 0.5, CONFIG) == 8
    assert score.score(525, 1500, 0.5, CONFIG) == 10   # 15% under pace
    assert score.score(1200, 1500, 0.5, CONFIG) == 1   # 30% over
    assert score.score(0, 1500, 1.0, CONFIG) == 10
    assert score.score(5000, 1500, 0.1, CONFIG) == 1
    # Early in the month a little over pace is only a little: $200 by the 2nd of a 30-day, $1,500 month
    assert score.score(200, 1500, 2 / 30, CONFIG) == 6
    # Half a point rounds up, as people expect: 6.5 is a 7 (Python's round would give 6)
    assert score.score(787.5, 1500, 0.5, CONFIG) == 7


def test_labels_fit_a_small_screen():
    labels = [text for _, text in CONFIG["labels"]] + [CONFIG[k] for k in ("stale_label", "no_budget_label",
                                                                            "no_data_label")]
    assert all(len(text) <= score.MAX_LABEL for text in labels), labels
    assert [score.label(v, CONFIG) for v in (10, 9, 8, 7, 6, 5, 4, 3, 2, 1)] == [
        "Well under", "Well under", "On track", "On track", "A bit over", "A bit over",
        "Over budget", "Over budget", "Way over", "Way over"]


def history(months, amount=1000.0):
    """`amount` spent in each month of 2026 listed in `months`."""
    return [(f"2026-{m:02d}-10", amount, "SAVE ON FOODS", "bmo_cashback") for m in months]


def compute(today):
    with score.db.connect() as conn:
        return score.compute(conn, today)


def test_no_data(data_dir):
    result = compute(dt.date(2026, 12, 13))
    assert result["score"] is None and result["label"] == "No data"


def test_budget_is_your_average_month(data_dir):
    # Jan-Nov: $1,000 a month, except nothing in June (counted as $0). December so far: $500 by the 12th.
    rows = history([1, 2, 3, 4, 5, 7, 8, 9, 10, 11]) + [("2026-12-12", 500.0, "SAFEWAY", "bmo_cashback")]
    repo.import_transactions([{"name": "a.csv", "card": "bmo_cashback"}], transactions(rows))
    result = compute(dt.date(2026, 12, 13))
    average = 10000 / 11
    assert result["budget"] == round(average, 2) and result["average"] == round(average, 2)
    assert result["period"] == "2026-12" and result["as_of"] == "2026-12-12" and not result["stale"]
    assert result["spent"] == 500.0 and result["expected"] == round(average * 12 / 31, 2)
    # $500 by the 12th against $352 expected: 16% of the budget over pace
    assert result["score"] == score.score(500, average, 12 / 31, CONFIG) == 4
    assert result["label"] == "Over budget"


def test_set_budget_and_stale_data(data_dir):
    rows = history(range(1, 12)) + [("2026-12-02", 900.0, "IKEA", "bmo_cashback")]
    repo.import_transactions([{"name": "a.csv", "card": "bmo_cashback"}], transactions(rows))
    repo.set_setting(score.BUDGET_SETTING, 1500.0)

    result = compute(dt.date(2026, 12, 4))
    assert result["budget"] == 1500.0 and result["average"] == 1000.0
    assert result["score"] == score.score(900, 1500, 2 / 31, CONFIG) == 1 and result["label"] == "Way over"

    # Nothing imported for over a week: the label asks for an import, the score stays what the data says
    result = compute(dt.date(2026, 12, 20))
    assert result["stale"] and result["label"] == "Import due" and result["as_of"] == "2026-12-02"

    # Early in a month with nothing yet: last month's result, until this month's data comes in
    result = compute(dt.date(2027, 1, 2))
    assert result["period"] == "2026-12"


def test_first_month_has_no_average(data_dir):
    repo.import_transactions([{"name": "a.csv", "card": "bmo_cashback"}],
                             transactions([("2026-12-05", 40.0, "SAFEWAY", "bmo_cashback")]))
    result = compute(dt.date(2026, 12, 6))
    assert result["score"] is None and result["label"] == "Set budget"


# ---------- The API ----------

@pytest.fixture
def api_client():
    return api.create_app(KEY).test_client()


def test_api_needs_the_key(data_dir, api_client):
    assert api_client.get("/api/spending-score").status_code == 401
    assert api_client.get("/api/spending-score", headers={"X-API-Key": "wrong"}).status_code == 401
    assert api_client.get("/api/spending-score", headers={"X-API-Key": KEY[:-1]}).status_code == 401
    assert api_client.post("/api/spending-score", headers={"X-API-Key": KEY}).status_code == 405


def test_api_response(data_dir, api_client, monkeypatch):
    rows = history(range(1, 12)) + [("2026-12-12", 400.0, "SAFEWAY", "bmo_cashback")]
    repo.import_transactions([{"name": "a.csv", "card": "bmo_cashback"}], transactions(rows))
    monkeypatch.setattr(score.dt, "date", _Today)

    response = api_client.get("/api/spending-score", headers={"X-API-Key": KEY})
    assert response.status_code == 200 and response.headers["Cache-Control"] == "no-store"
    body = response.get_data(as_text=True)
    assert len(body) < 200 and " " not in body.replace("On track", "")  # small and compact
    data = json.loads(body)
    assert list(data) == list(score.API_FIELDS)
    assert data == {"score": 7, "label": "On track", "spent": 400.0, "budget": 1000.0, "expected": 387.1,
                    "period": "2026-12", "as_of": "2026-12-12", "stale": False}


def test_api_without_a_database(tmp_path, api_client, monkeypatch):
    monkeypatch.setattr(settings, "DB_PATH", str(tmp_path / "missing.db"))
    response = api_client.get("/api/spending-score", headers={"X-API-Key": KEY})
    assert response.status_code == 200 and response.get_json() == {"score": None, "label": "No data"}
    assert not (tmp_path / "missing.db").exists()


def test_api_only_reads(data_dir, api_client):
    repo.import_transactions([{"name": "a.csv", "card": "bmo_cashback"}], transactions(history([11])))
    before = (data_dir / "moneytracker.db").read_bytes()
    api_client.get("/api/spending-score", headers={"X-API-Key": KEY})
    assert (data_dir / "moneytracker.db").read_bytes() == before


def test_api_refuses_to_start_without_a_long_key(monkeypatch):
    monkeypatch.setenv("MONEYTRACKER_API_KEY", "short")
    with pytest.raises(SystemExit, match="at least 16"):
        api.main()


class _Today(dt.date):
    @classmethod
    def today(cls):
        return cls(2026, 12, 13)
