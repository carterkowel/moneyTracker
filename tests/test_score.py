"""The eating-out score and the API that serves it to a desk gadget. Every transaction here is made up."""
import datetime as dt
import json

import pytest

from config import settings
from core import repo, score
from support import texts, transactions

import api

CONFIG = score.load_config()
KEY = "k" * 24
FILES = [{"name": "a.csv", "card": "scotia_scene"}]


def test_score_formula():
    # On target is a 7; each 10% of the target under or over moves it a point
    assert score.score(400, 400, CONFIG) == 7
    assert score.score(440, 400, CONFIG) == 6
    assert score.score(360, 400, CONFIG) == 8
    assert score.score(280, 400, CONFIG) == 10  # 30% under
    assert score.score(0, 400, CONFIG) == 10
    assert score.score(640, 400, CONFIG) == 1  # 60% over
    assert score.score(2000, 400, CONFIG) == 1
    assert score.score(463, 400, CONFIG) == 5
    # Half a point rounds up, as people expect, floating point or not: 6.5 is a 7
    assert score.score(420, 400, CONFIG) == 7


def test_labels_fit_a_small_screen():
    labels = [text for _, text in CONFIG["labels"]] + [CONFIG["no_target_label"], CONFIG["no_data_label"]]
    assert all(len(text) <= score.MAX_LABEL for text in labels), labels
    assert [score.label(v, CONFIG) for v in (10, 9, 8, 7, 6, 5, 4, 3, 2, 1)] == [
        "Great month", "Great month", "Under target", "On target", "A bit over", "A bit over",
        "Over target", "Over target", "Way over", "Way over"]


@pytest.mark.parametrize("newest, today, month", [
    ("2026-12-12", "2026-12-13", "2026-11-01"),  # data into this month: last month is covered
    ("2026-11-28", "2026-12-13", "2026-11-01"),  # into November's last week: covered
    ("2026-11-20", "2026-12-13", "2026-10-01"),  # November's statement isn't in yet
    ("2026-12-31", "2027-01-02", "2026-12-01"),
])
def test_the_month_scored_is_the_latest_one_covered(newest, today, month):
    d = dt.date.fromisoformat
    assert score.scored_month(d(newest), d(today)) == d(month)


def half_year():
    """June to November: eating out, groceries, a trip in November and some rides; December so far."""
    rows = []
    for month, eating_out in [(6, 300), (7, 320), (8, 380), (9, 350), (10, 330), (11, 480)]:
        rows += [(f"2026-{month:02d}-12", float(eating_out), "SUSHI", "scotia_scene", "Restaurants"),
                 (f"2026-{month:02d}-14", 300.0, "SAFEWAY", "scotia_scene", "Groceries")]
    rows += [("2026-11-02", 2400.0, "AIR CANADA", "scotia_scene", "Travel"),
             ("2026-11-20", 77.0, "EVO CAR SHARE", "scotia_scene", "Rides"),
             ("2026-12-03", 100.0, "PIZZA", "scotia_scene", "Restaurants"),
             ("2026-12-12", 20.0, "BC LIQUOR", "scotia_scene", "Restaurants")]
    repo.import_transactions(FILES, transactions(rows))


def compute(today, config=None):
    with score.db.connect() as conn:
        return score.compute(conn, today, config)


def test_no_data(data_dir):
    result = compute(dt.date(2026, 12, 13))
    assert result["score"] is None and result["label"] == "No data"


def test_last_month_against_your_typical_month(data_dir):
    half_year()
    result = compute(dt.date(2026, 12, 13))
    # November: $480 eating out. The trip and the groceries don't count.
    assert (result["period"], result["spent"]) == ("2026-11", 480.0)
    # No target set: the middle of the months before, June to October (330 of 300, 320, 330, 350, 380)
    assert (result["target"], result["target_source"], result["typical"]) == (330.0, "typical", 330.0)
    assert result["score"] == score.score(480, 330, CONFIG) == 2 and result["label"] == "Way over"
    assert result["prev_score"] == 7, "October was the typical month itself"
    assert result["streak"] == 0
    assert (result["so_far"], result["as_of"], result["import_due"]) == (120.0, "2026-12-12", False)
    assert result["rides"] == 77.0


def test_your_target_and_a_streak(data_dir):
    half_year()
    repo.set_setting(score.TARGET_SETTING, 400.0)
    result = compute(dt.date(2026, 12, 13))
    assert (result["target"], result["target_source"]) == (400.0, "set")
    assert (result["score"], result["label"]) == (5, "A bit over")
    assert result["prev_score"] == 9, "October's $330 was well under $400"

    repo.set_setting(score.TARGET_SETTING, 500.0)
    assert compute(dt.date(2026, 12, 13))["streak"] == 6, "June to November, all under $500"


def test_a_statement_not_in_yet(data_dir):
    half_year()
    # January 10th, the data stops on December 12th: December isn't covered, so November is scored
    result = compute(dt.date(2027, 1, 10))
    assert result["period"] == "2026-11" and result["import_due"] is True


def test_not_enough_data_yet(data_dir):
    repo.import_transactions(FILES, transactions([("2026-12-05", 40.0, "PIZZA", "scotia_scene", "Restaurants")]))
    result = compute(dt.date(2026, 12, 6))
    assert result["score"] is None and result["label"] == "No data" and result["so_far"] == 40.0

    # A whole month, but nothing before it for a typical month, and no target
    repo.import_transactions(FILES, transactions([("2026-11-28", 40.0, "PIZZA", "scotia_scene", "Restaurants")]))
    result = compute(dt.date(2026, 12, 6))
    assert result["score"] is None and result["label"] == "Set target" and result["period"] == "2026-11"


def test_rides_without_a_rides_category(data_dir):
    half_year()
    assert compute(dt.date(2026, 12, 13), {**CONFIG, "rides_categories": ["Scooters"]})["rides"] is None


def test_settings_counts_the_months_under_your_target(client, monkeypatch):
    """Settings says how many recent months were at or under the target. The gadget still gets its streak."""
    half_year()
    repo.set_setting(score.TARGET_SETTING, 400.0)
    monkeypatch.setattr(score.dt, "date", _Today)
    result = repo.spending_score()
    assert [(f"{m:%b}", hit) for m, hit in result["hits"]] == [
        ("Jun", True), ("Jul", True), ("Aug", True), ("Sep", True), ("Oct", True), ("Nov", False)]
    assert result["streak"] == 0 and "hits" not in compute(dt.date(2026, 12, 13)), "the gadget's fields as before"
    words = texts(client.visit("/settings"))
    assert "At or under the target in 5 of the last 6 months." in words
    assert not any("in a row" in w for w in words)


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
    half_year()
    repo.set_setting(score.TARGET_SETTING, 400.0)
    monkeypatch.setattr(score.dt, "date", _Today)

    response = api_client.get("/api/spending-score", headers={"X-API-Key": KEY})
    assert response.status_code == 200 and response.headers["Cache-Control"] == "no-store"
    body = response.get_data(as_text=True)
    assert len(body) < 220 and " " not in body.replace("A bit over", "")  # small and compact
    data = json.loads(body)
    assert list(data) == list(score.API_FIELDS)
    assert data == {"score": 5, "label": "A bit over", "period": "2026-11", "spent": 480.0, "target": 400.0,
                    "prev_score": 9, "streak": 0, "so_far": 120.0, "as_of": "2026-12-12", "import_due": False,
                    "rides": 77.0}


def test_api_without_a_database(tmp_path, api_client, monkeypatch):
    monkeypatch.setattr(settings, "DB_PATH", str(tmp_path / "missing.db"))
    response = api_client.get("/api/spending-score", headers={"X-API-Key": KEY})
    assert response.status_code == 200 and response.get_json() == {"score": None, "label": "No data"}
    assert not (tmp_path / "missing.db").exists()


def test_api_only_reads(data_dir, api_client):
    half_year()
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
