"""
Checks for demo mode, the setup of the live demo. test_demo_mode.py runs this
file in a process of its own, because demo mode is chosen when the app starts.

Expects MONEYTRACKER_MODE=demo, MONEYTRACKER_SANDBOX_DIR set to an empty
folder, and MONEYTRACKER_DATA_DIR set to a folder that must not get created.
"""
import base64
import contextlib
import datetime as dt
import glob
import json
import os
import sys
import time
from urllib.parse import urlencode

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(os.path.dirname(HERE), "src"))
sys.path.insert(0, HERE)

import app as app_module  # noqa: E402
from components.period_filter import period_ids  # noqa: E402
from config import settings  # noqa: E402
from core import repo  # noqa: E402
from core.cards import catalog as card_catalog  # noqa: E402
from core.demo import bank, generator, sandbox  # noqa: E402
from support import BMO_CSV, DashClient, data_url, find_props, id_key, texts  # noqa: E402

PAGES = ["/", "/transactions", "/import", "/settings", "/tools/cards", "/tools/50_30_20", "/review",
         "/tools/cards/yours", "/tools/whatif", "/merchant", "/help"]
SERVER = app_module.app.server
TODAY = dt.date.today()


def new_visitor(cookies=True):
    return DashClient(SERVER.test_client(use_cookies=cookies))


def token_of(client):
    cookie = client.http.get_cookie(sandbox.COOKIE)
    return cookie.value if cookie else None


@contextlib.contextmanager
def as_visitor(client):
    """Read and change data as this visitor's requests do: in their sandbox."""
    headers = {"Cookie": f"{sandbox.COOKIE}={token_of(client)}"} if token_of(client) else {}
    with SERVER.test_request_context("/_dash-update-component", method="POST", headers=headers):
        SERVER.preprocess_request()
        yield


def refused(change):
    try:
        change()
    except PermissionError:
        return True
    return False


def check_template():
    """Outside a visitor's request, the data is the day's template, read-only."""
    df = repo.load_transactions()
    assert len(df) > 800, len(df)
    assert set(df["Card"]) == set(generator.CARDS)
    assert df["Date"].min().date() >= generator.first_day(TODAY)
    assert df["Date"].max().date() <= bank.starting_data_end(TODAY)
    assert (df["Category"] != repo.UNCATEGORIZED).all()
    assert not repo.writable()
    assert refused(lambda: repo.set_category([int(df["id"].iloc[0])], "Travel"))
    assert refused(lambda: repo.add_rule("air", "Travel"))
    return len(df)


def check_cookie(client):
    cookie = client.http.get_cookie(sandbox.COOKIE)
    assert cookie is not None and sandbox.TOKEN.fullmatch(cookie.value)
    assert cookie.http_only and cookie.same_site == "Lax"
    # A visitor keeps their token
    response = client.http.get("/transactions")
    assert "Set-Cookie" not in response.headers
    assert token_of(client) == cookie.value


def check_controls_are_on(client):
    page = client.visit("/import")
    assert not find_props(page, "import-upload")["disabled"]
    assert "Demo Bank statements" in str(page)

    page = client.visit("/transactions")
    for component_id in ("bulk-category", "bulk-apply", "details-open"):
        assert not find_props(page, component_id)["disabled"], component_id
    columns = {c["field"]: c for c in find_props(page, "tx-grid")["columnDefs"]}
    assert columns["Category"]["editable"] and columns["Notes"]["editable"]

    page = client.visit("/settings")
    for component_id in ("category-add", "rule-pattern", "rule-add", "auto-threshold"):
        assert not find_props(page, component_id)["disabled"], component_id

    layout = client.http.get("/_dash-layout").get_json()
    assert find_props(layout, "demo-reset") is not None
    assert "This copy is yours" in str(layout)


def add_rule(client, pattern, status=200):
    client.call(("rule-add", "n_clicks"), {("rule-add", "n_clicks"): 1, ("rule-pattern", "value"): pattern,
                                           ("rule-category", "value"): "Travel", ("rule-apply", "value"): False},
                status=status)


def check_sandboxes_are_separate(first, second):
    add_rule(first, "seaplane")
    with as_visitor(first):
        assert repo.writable()
        assert list(repo.rules()["pattern"]) == ["seaplane"], repo.rules()
    with as_visitor(second):
        assert repo.rules().empty
    assert repo.rules().empty  # nor the template
    assert token_of(first) != token_of(second)


def upload(client, raw, name):
    out = client.call(("import-upload", "contents"), {("import-upload", "contents"): [data_url(raw)],
                                                      ("import-upload", "filename"): [name]})
    return out["import-store"]["data"], " ".join(texts(out["import-problems"]["children"] or []))


def check_uploads(client, starting_count):
    # Only Demo Bank statements: a real bank's export is refused unread, and nothing is written
    store, problems = upload(client, BMO_CSV, "../../pwned.csv")
    assert store is None and "only takes statements from Demo Bank" in problems, problems
    assert not glob.glob(os.path.join(os.path.dirname(settings.SANDBOX_DIR), "**", "pwned*"), recursive=True)

    period = bank.statement_periods(TODAY)[0]
    genuine = bank.statement_csv(generator.EVERYDAY, period)
    lines = genuine.split(b"\n")
    lines[4] = lines[4].replace(b".", b"9", 1)  # change an amount
    store, problems = upload(client, b"\n".join(lines), "demobank.csv")
    assert store is None and "changed after it was downloaded" in problems, problems
    store, problems = upload(client, bank.FIRST_LINE.encode() + b"\nhello\n", "fake.csv")
    assert store is None and "isn't a Demo Bank statement" in problems, problems

    store, problems = upload(client, genuine, "demobank.csv")
    assert store and not problems, problems
    rows = store["transactions"]
    assert rows and all(r["Truth"] for r in rows)
    assert not any(r["Description"].startswith("PAYMENT RECEIVED") for r in rows)
    with as_visitor(client):
        assert len(repo.load_transactions()) == starting_count  # nothing imported until asked


def check_demo_bank(client, starting_count):
    page = client.visit("/import")
    options = find_props(page, "demo-bank-period")["options"]
    default = find_props(page, "demo-bank-period")["value"]
    assert [o["value"] for o in options] == [p.key for p in bank.statement_periods(TODAY)]
    states = {("demo-bank-card", "value"): generator.EVERYDAY, ("demo-bank-period", "value"): default}

    summary = client.call(("demo-bank-card", "value"), states)["demo-bank-summary"]["children"]
    assert "Not imported yet." in str(summary), summary

    # The download is a signed statement Demo Bank can read back
    out = client.call(("demo-bank-download-button", "n_clicks"),
                      {("demo-bank-download-button", "n_clicks"): 1, **states})
    download = out["demo-bank-download"]["data"]
    raw = base64.b64decode(download["content"]) if download.get("base64") else download["content"].encode()
    card, period, rows = bank.read(raw)
    assert card == generator.EVERYDAY and period.key == default and rows
    assert download["filename"] == bank.file_name(card, period)

    # Send it to the preview, see how the categorizer did, then import it
    out = client.call(("demo-bank-import", "n_clicks"), {("demo-bank-import", "n_clicks"): 1, **states})
    store = out["import-store"]["data"]
    new = [r for r in store["transactions"] if not r["Duplicate"]]
    assert new
    preview = client.call(("import-store", "data"), {("import-store", "data"): store})["import-preview"]["children"]
    check = next(t for t in texts(preview) if t.startswith("How it did"))
    print("   ", check)

    out = client.call(("import-button", "n_clicks"), {("import-button", "n_clicks"): 1,
                                                      ("import-store", "data"): store})
    assert "Added" in str(out["import-result"]["children"])
    batch = out["import-batch"]["data"]
    with as_visitor(client):
        df = repo.load_transactions()
        assert len(df) == starting_count + len(new)
        assert df.head(len(new))["Source"].isin(["memory", "model", "seed", "rule"]).any()

    summary = client.call(("demo-bank-card", "value"), states)["demo-bank-summary"]["children"]
    assert "Already in your data" in str(summary), summary

    # The same statement again: every transaction is already there
    out = client.call(("demo-bank-import", "n_clicks"), {("demo-bank-import", "n_clicks"): 2, **states})
    assert all(r["Duplicate"] for r in out["import-store"]["data"]["transactions"])

    # Undo
    client.call(("import-undo", "n_clicks"), {("import-undo", "n_clicks"): 1, ("import-batch", "data"): batch})
    with as_visitor(client):
        assert len(repo.load_transactions()) == starting_count


def check_start_over(client, starting_count):
    add_rule(client, "gondola")
    out = client.call(("demo-reset", "submit_n_clicks"), {("demo-reset", "submit_n_clicks"): 1})
    assert out["demo-reset-done"]["data"] == 1
    with as_visitor(client):
        assert repo.rules().empty and len(repo.load_transactions()) == starting_count


def check_without_cookies():
    """Cookies blocked: the demo shows the data, and refuses changes on the server too."""
    client = new_visitor(cookies=False)
    for path in PAGES:
        assert client.visit(path), path
    assert find_props(client.visit("/import"), "import-upload")["disabled"] is True
    add_rule(client, "air", status=204)
    client.call(("demo-bank-import", "n_clicks"),
                {("demo-bank-import", "n_clicks"): 1, ("demo-bank-card", "value"): generator.EVERYDAY,
                 ("demo-bank-period", "value"): bank.statement_periods(TODAY)[0].key}, status=204)
    assert "allow cookies" in str(client.http.get("/_dash-layout").get_json())
    assert repo.rules().empty


def check_pages(client):
    for path in PAGES:
        assert client.visit(path), path

    page = client.visit("/")
    assert find_props(page, "demo-tips") is not None
    preset = find_props(page, period_ids("overview")["preset"])["value"]
    assert preset == "last12"
    out = client.call((period_ids("overview")["preset"], "value"), {
        (id_key(period_ids("overview")["preset"]), "value"): preset,
        ("ov-card", "value"): "all", ("ov-category", "value"): "all", ("ov-group", "value"): "Category",
    })
    bars = [trace for trace in out["ov-chart"]["figure"]["data"] if trace["type"] == "bar"]
    assert len(bars) > 1

    # The card comparison knows the demo's two cards
    cards = card_catalog.load()
    assert all(cards.card(card) is not None for card in generator.CARDS)

    out = client.call(("backtest-run", "n_clicks"), {("backtest-run", "n_clicks"): 1})
    assert texts(out["backtest-result"]["children"])[0].startswith("Replayed 12 months")
    check_new_pages(client)


def check_new_pages(client):
    """Month in review, the statement check, your cards in use, the what-if planner and a merchant's page."""
    page = client.visit("/review")
    assert any(w.endswith(" in review") for w in texts(page))
    month = find_props(page, "review-note-month")["data"]
    out = client.call(("review-note-save", "n_clicks"), {("review-note-save", "n_clicks"): 1,
                                                         ("review-note", "value"): "Cook more",
                                                         ("review-note-month", "data"): month})
    assert out["review-note-status"]["children"] == "Saved.", "a note goes in the visitor's sandbox"

    assert "Have you imported everything?" in texts(client.visit("/import"))

    wallet = period_ids("wallet")
    out = client.call((wallet["preset"], "value"), {
        (id_key(wallet["preset"]), "value"): "last12", (id_key(wallet["year"]), "value"): None,
        (id_key(wallet["dates"]), "start_date"): None, (id_key(wallet["dates"]), "end_date"): None})
    assert "Which card to use" in texts(out["wallet-body"]["children"]), "the demo's cards are in the catalog"

    assert find_props(client.visit("/tools/whatif"), "whatif-basis") is not None

    with as_visitor(client):
        name = repo.load_transactions()["Merchant"].value_counts().index[0]
    page = client.visit("/merchant", "?" + urlencode({"name": name}))
    assert find_props(page, "merchant-category") is not None
    assert find_props(page, "merchant-merge") is None, "merging names isn't offered in the demo"

    # Help starts from Demo Bank, and leaves out what only your own data has
    page = client.visit("/help")
    shown = json.dumps(page, ensure_ascii=False)
    assert "Get a statement from Demo Bank" in shown and "Start over" in shown
    assert not any(word in shown for word in ("BMO CashBack Mastercard", "backups", "desk gadget", "Copies"))
    keys = [option["value"] for option in find_props(page, "help-checks")["options"]]
    assert keys == ["bank", "gaps", "month", "yours", "split", "whatif", "merchant", "learn"]
    out = client.call(("help-checks", "value"), {("help-checks", "value"): ["bank", "copies"]})
    assert out["help-tally"]["children"] == "1 of 8 checked"


def check_cleanup(visitors):
    paths = [sandbox._path(token_of(v)) for v in visitors]
    assert all(os.path.exists(p) for p in paths)
    sandbox.cleanup(now=time.time() + sandbox.LIFETIME.total_seconds() + 60)
    assert not any(os.path.exists(p) for p in paths)
    assert os.path.exists(sandbox.template_path())


def main():
    assert settings.DEMO_MODE, "run with MONEYTRACKER_MODE=demo"
    starting_count = check_template()

    first, second = new_visitor(), new_visitor()
    check_cookie(first)
    check_controls_are_on(first)
    check_sandboxes_are_separate(first, second)
    check_uploads(first, starting_count)
    check_demo_bank(first, starting_count)
    check_start_over(first, starting_count)
    check_without_cookies()
    check_pages(second)
    check_cleanup([first, second])

    # Nothing was written for personal data
    assert not os.path.exists(settings.PERSONAL_DIR), settings.PERSONAL_DIR
    print("demo checks passed")


if __name__ == "__main__":
    main()
