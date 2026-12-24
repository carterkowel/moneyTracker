"""
What the Help page says: the routine once or twice a month, the newer parts of
the app with what to look for in each, and tips. The demo gets its own
version: its statements come from Demo Bank, and it has no backups, copies or
desk gadget to talk about.
"""
import os
import sys

from dash import dcc, html

from config import settings
from core import db, score_mqtt
from core.overview import load_habits

REPO_ROOT = os.path.dirname(settings.SRC_DIR)
COLUMNS = (60, 68, 55, 86, 70, 57, 49, 45)  # the drawn year of months, as a share of the drawing's height
DESK_GADGET = "Your desk gadget gets the new eating-out score by itself within a few minutes."


def _link(text, href):
    return dcc.Link(text, href=href)


def _where(text, href):
    """Where a thing to check is, as a link to it."""
    return dcc.Link(text, href=href, className="mt-help-where")


def _names(names):
    """['Restaurants', 'Rides', 'Transit'] -> 'restaurants, rides and transit'."""
    names = [n.lower() for n in names]
    return names[0] if len(names) == 1 else ", ".join(names[:-1]) + " and " + names[-1]


def start_command():
    """Starts the app from the repository root, with its virtual environment."""
    return r".venv\Scripts\python.exe src\app.py" if sys.platform == "win32" else ".venv/bin/python src/app.py"


def backups_folder():
    """Where backups go: from the repository root when they're inside it."""
    try:
        path = os.path.relpath(settings.BACKUP_DIR, REPO_ROOT)
    except ValueError:  # on another drive
        return settings.BACKUP_DIR
    return settings.BACKUP_DIR if path.startswith("..") else path


# ---------- Drawings of the app, with made-up numbers ----------

def _pic(*children):
    return html.Div(children, className="mt-help-pic", **{"aria-hidden": "true"})


def files_pic(formats):
    return _pic(*[html.Div(html.B(f), className="mt-help-file") for f in formats])


def import_pic(demo):
    if demo:
        name, card = "statement.csv", "Demo Bank"
        check = html.P("3 transactions already in your data, skipped", className="mt-help-muted")
    else:
        name, card = "statement.pdf", "BMO CashBack"
        check = html.P([html.I(className="bi bi-check-circle me-1"), "Adds up to the statement's subtotal"],
                       className="mt-help-ok")
    return _pic(html.Div([
        html.P([html.B(name), html.Span(f" · {card}", className="mt-help-muted")]),
        html.P("Oct 14 – Nov 13 · 46 new transactions", className="mt-help-muted"),
        check,
    ], className="mt-help-mini"))


def review_pic():
    return _pic(html.Div([
        html.P([html.B("SQ *CORNER CAFE #12"), html.Span("$14.75")], className="mt-help-row"),
        html.Div([html.Span("Restaurants", className="mt-help-on"), html.Span("Groceries"), html.Span("Shopping")],
                 className="mt-help-chips"),
    ], className="mt-help-mini"))


def months_pic():
    return _pic(html.Div([*[html.I(style={"height": f"{h}%"}) for h in COLUMNS],
                          html.Span("Typical month", className="mt-help-typical")], className="mt-help-cols"))


# ---------- What it says ----------

def lead(demo):
    if demo:
        return ("Import a statement from Demo Bank, sort out the few transactions it wasn't sure about, then see "
                "how the month went.")
    return ("Once or twice a month: download your card statements, import them, sort out the few transactions it "
            "wasn't sure about, then see how the month went.")


def steps(demo):
    """The routine, as (title, drawing, [points])."""
    if demo:
        start = [
            ("Get a statement from Demo Bank", files_pic(["CSV"]), [
                ["On ", _link("Import", "/import"), ", pick a card and a statement from Demo Bank, the demo's "
                 "made-up bank."],
                [html.B("Download CSV"), " and drop the file in, or ", html.B("Send to the preview"),
                 " to skip the file."],
            ]),
            ("Import it", import_pic(demo), [
                ["The preview shows the category it picked for each transaction, and why. The demo made the data, "
                 "so it also says how many came out right."],
                ["Press Import. ", html.B("Undo this import"), " takes it all back."],
            ]),
        ]
    else:
        start = [
            ("Download your statements", files_pic(["CSV", "PDF"]), [
                [html.B("BMO CashBack Mastercard:"), " the CSV, which only goes back about 3 months, or the PDF "
                 "statement."],
                [html.B("Scotia Momentum or Scene Visa:"), " the CSV. Put momentum or scene in the file name and it "
                 "won't ask which card."],
            ]),
            ("Import them", import_pic(demo), [
                ["On ", _link("Import", "/import"), ", drop the files in. Each shows its card, its dates and how many "
                 "transactions are new. Ones you already have are skipped."],
                ["Check the preview, then press Import. ", html.B("Undo this import"), " takes it all back."],
            ]),
        ]
    month = [
        [_link("Overview", "/"), ": last month against your typical month, your habits, eating out and budgets. "
         "Click a column or a name to list its transactions."],
        [_link("Month in review", "/review"), ": last month on one page. Leave a note for next month and the next "
         "review shows it to you."],
    ]
    if not demo and score_mqtt.broker_from_env() is not None:
        month.append([DESK_GADGET])
    return start + [
        ("Sort out the unsure ones", review_pic(), [
            ["On ", _link("Transactions", "/transactions?view=review"), ", ", html.B("To review"),
             " lists what it wasn't sure about. Click the right category."],
            ["Tick ", html.B("Also the other ones from …"), " to set that merchant's others too, or ",
             html.B("Always use it for …"), " to make a rule."],
            ["All look right? ", html.B("Accept the suggested categories."), " Each one you set or accept teaches it."],
        ]),
        ("See how the month went", months_pic(), month),
    ]


def checks(demo):
    """The newer parts of the app, as (key, what to look for). The browser remembers the keys ticked."""
    if demo:
        first = ("bank", [_where("Import → a Demo Bank statement.", "/import"),
                          " How many did it get right? Are the ones it asks you to check the ones you'd have doubted?"])
    else:
        first = ("bmo", [_where("Import → a BMO PDF statement.", "/import"),
                         " It should say it adds up to the statement's subtotal, even with purchases dated before "
                         "the statement starts."])
    items = [
        first,
        ("gaps", [_where("Import → Have you imported everything?", "/import"),
                  " Do the marks match the statements you've imported, and does the list under them name only real "
                  "gaps? ", html.B("Didn't use it"), " hides one you know about."]),
        ("month", [_where("Overview → Month in review.", "/review"),
                   " Step back through the months with ‹ and ›. Does ", html.B("Worth a look"),
                   " catch what you'd want to know? Is the count of months at or under your eating-out target right?"]),
        ("yours", [_where("Card comparison → Your cards in use.", "/tools/cards/yours"),
                   " Is the card it picks for each kind of spending the one you'd reach for? Under ", html.B("Missed"),
                   ", are the purchases ones you'd pay with another card next time?"]),
        ("split", [_where("Card comparison → Compare cards.", "/tools/cards"),
                   " Costco takes only Mastercard, and No Frills, Superstore and FreshCo don't take Amex. Does the "
                   "best split keep that spending on a card they take?"]),
        ("whatif", [_where("Tools → What-if planner.", "/tools/whatif"),
                    " Do the savings look believable: eating out less, transit instead of some rides, cancelling a "
                    "subscription?"]),
        ("merchant", [_where("A merchant's page.", "/"),
                      " Click a name in the Overview's top merchants. Are the totals, the busiest days and the card "
                      "that earns most there right?"]),
    ]
    if not demo:
        items.append(("copies", [_where("Settings → Copies.", "/settings#copies"),
                                 " For a pair that's really one purchase, ", html.B("Keep one"),
                                 " shows which stays before it deletes anything, and backs up first. Otherwise, ",
                                 html.B("They're different"), "."]))
    items.append(("learn", [_where("Settings → Categorizer.", "/settings#categorizer"),
                            " It learns only from categories you set or accepted, never from its own guesses. ",
                            html.B("Run the backtest"), ": how often is it right?"]))
    return items


def check_keys(demo):
    return [key for key, _ in checks(demo)]


def tips(demo):
    """Short tips, as (title, text)."""
    trips = load_habits().get("trips", {})
    out = []
    if trips.get("categories"):
        out.append(("Going away?", [
            "Add the trip in ", _link("Settings → Trips", "/settings#trips"),
            f". On those days, {_names(trips['categories'])} count as {trips.get('count_as', 'Travel').lower()}, "
            "so they don't skew your habits or your score."]))
    if demo:
        mistake = ["Changes on Transactions have an Undo. ", html.B("Start over"),
                   ", in the banner, puts the demo back as it was."]
    else:
        mistake = ["Changes on Transactions have an Undo. A copy of your data is saved before every import, in ",
                   html.Code(backups_folder()), f" (the newest {db.KEEP_BACKUPS} are kept)."]
    out += [
        ("Split a bill?", ["Use ", html.B("Split"), " on ", _link("Transactions", "/transactions"),
                           ". Mark your friends' share ", html.B("Paid back"), " and it isn't counted as your spending."]),
        ("Work expenses?", ["Tag them on Transactions, then turn on ", html.B("Not my spending"), " for that tag in ",
                            _link("Settings → Tags", "/settings#tags"), "."]),
        ("Budgets and subscriptions", ["Give a category a monthly budget in ",
                                       _link("Settings → Categories", "/settings#categories"),
                                       " and the Overview keeps track. ", _link("Recurring charges", "/tools/recurring"),
                                       " lists your subscriptions, with any price rises."]),
        ("Made a mistake?", mistake),
        ("Want a spreadsheet?", [html.B("Export CSV"), " on ", _link("Transactions", "/transactions"),
                                 " downloads everything."]),
        ("Light or dark?", ["The half-circle at the end of the navigation bar."]),
    ]
    if not demo:
        out += [
            ("Starting it next time", ["From the moneyTracker folder, run ", html.Code(start_command()), " and open ",
                                       html.Code("127.0.0.1:8050"), ". Ctrl+C in the terminal stops it."]),
            ("Your data stays on this computer", ["The app has no login, so never put it online with your data."]),
        ]
    return out
