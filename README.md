# moneyTracker

**moneyTracker** is a multipage interactive dashboard built with [Dash](https://dash.plotly.com/) that makes tracking your expenses and analyzing spending habits effortless.  

It allows you to upload your credit card statements, categorize transactions, explore spending patterns, and use tools like a credit card comparison and a budget check — all in one place.

---

## Live Demo  

[Try the live demo here](https://ckowel01.pythonanywhere.com)  

The demo runs on **made-up spending**: 18 months of it, ending today, on two cards from Demo Bank, a bank that doesn't exist. It's written the way real statements read (`SQ *JJ BEAN #7165 VANCOUVER BC`), with subscriptions, a summer trip, December shopping, refunds, and a few places you haven't been before every month.

- **The copy is yours.** Each visitor gets a private copy of the data, so you can import, recategorize, add rules and change settings. Nobody else sees your changes, and the copy is deleted a day after you start. **Start over** in the banner puts it back as it was.
- **Try an import.** Its newest statements haven't been imported yet. On the Import page, pick a card and a statement from Demo Bank, then download it as a CSV and drop it in, or send it straight to the preview. Because the demo made the data, it knows the right category for every transaction, so the preview says how many the categorizer got right.
- **It only takes Demo Bank statements.** Each one is signed when it's made, and the demo refuses any other file, so a real statement is never read or stored.
- Without cookies, the demo still works but can't keep changes.

---

## Features

### Overview
The home page. One row of filters (period, cards, categories, and what to group by) applies to everything on it.
- **The figures across the top:** what you spent in the latest complete month against your monthly average, the average itself, how your spending splits between needs and wants, and how many transactions are waiting for review.
- **Monthly spending:** a column for each month, stacked by category (needs at the bottom, wants on top), by need or want, or by card, with your average as a dashed line. Hover a month for its breakdown, or click it to list its transactions.
- **By category:** each category's average month, its latest month, and the change between them. Click a name to list its transactions.
- **Top merchants** for the period, by how much you spent.
- A month with no spending counts as $0 in every average. Averages leave out months that aren't complete: the current month, and the month your data stops in, unless it stops in that month's last week (a statement you haven't imported yet would otherwise look like a cheap month). Those months are drawn lighter.
- Each category keeps its color in every chart, and cards are shown by name.

---

### Import
- Drag-and-drop or upload your statements (see [Supported statements](#supported-statements)).
- For each file it shows the card, the dates, how many transactions are new, and, for a PDF, whether they add up to the statement's subtotal.
- Refunds are kept, so they reduce your spending; card payments and cashback redemptions are left out.
- Skips transactions you've already imported, so overlapping statements are safe to import.
- A preview shows the category suggested for each new transaction and why, with the ones to check first. See [How categorizing works](#how-categorizing-works).
- **Undo this import** removes everything the import added.
- Shows how recently each card's data was updated.

---

### Transactions
- **To review** lists the transactions the categorizer wasn't sure about, with its suggestions as buttons. Tick "Also the other ones from …" to set a merchant's other transactions too, or "Always use it for …" to make a rule.
- **Accept the suggested categories** confirms all its guesses at once.
- A table of every transaction, with search, filters and sorting. Click a category or a note to change it, tick several transactions to set one category for all of them, or use **Edit details** for the date and amount.
- Every change is saved right away, with an **Undo**. Each category you set teaches the categorizer.
- **Export CSV** downloads all your transactions.
- The Overview's lists link here with the search box filled in, so you can change what you found.

---

### Tools / Card comparison
- Ranks credit cards by what you'd keep in a year, rewards less the annual fee, on your own spending for the period you pick.
- Sorts your spending into the kinds cards reward: groceries, dining, food delivery, gas, transit, recurring bills, drugstores and so on. Merchant names come first (Safeway is a Sobeys-family store, Costco isn't counted as groceries), then your categories.
- Works month by month, so a cap like "3% on the first $500 a month" counts only in the months you go over it.
- Shows what your cards earn the way you use them now, the best way to split your spending between the cards you hold, and the best pair of cards overall.
- Type over any amount to try a what-if, and tick "First year" to count welcome offers and fee waivers. It leaves out offers you can't get, such as one only for people new to a bank whose card you hold.
- A side-by-side table shows where each card earns, with how close you come to each cap, and the spending at which a fee card pays for itself.
- Add a card of your own; it's kept in your browser.
- The cards and their rates are in `src/config/card_catalog.json`, each with the page the rates came from and the date they were checked. Rates change, so check the issuer's site before applying. The kinds of spending, and which merchants and categories go in each, are in `src/config/reward_categories.json`.

---

### Tools / Budget (50/30/20)
- Compares your month with the **50/30/20 rule**: 50% of your take-home pay on needs, 30% on wants, 20% saved.
- Card spending on needs and wants comes from your data, as an average month over the period you pick. Add housing and other costs, or enter all your own numbers.
- Savings is what's left of your pay, unless you enter it.
- A bar for each part shows its share of your pay against its target, and a chart shows needs and wants month by month against your take-home pay.
- What you type is remembered in your browser, not on the server.

---

### Settings
- **Categories:** add, rename, merge or delete them, mark each as a need or a want, and pick its color in the charts.
- **Rules:** "when the description has *jj bean*, set the category to *Restaurants*", optionally only on one card or for some amounts, or written as a regular expression. A new rule can also relabel the past transactions it matches, except ones you categorized yourself.
- **Categorizer:** how sure it must be to label a transaction without asking you, what it has learned from, and a backtest of how well it does on your own data.
- **Spending score:** your monthly budget, and this month's score from 1 to 10. See [Spending score API](#spending-score-api).

---

## How categorizing works

Every new transaction gets a suggested category, how sure the categorizer is (0 to 100%), and the reason. In order:

1. **Your rules** (Settings) always win.
2. **Your past labels for the same merchant.** Descriptions are cleaned to a merchant name first, so `SQ *JJ BEAN #23 VANCOUVER BC` and `JJ BEAN #8` are both JJ BEAN. Categories you set yourself outweigh the ones from the old CSV.
3. **A small model** for merchants it hasn't seen. It learns from pieces of merchant names, so "PIZZ" or "SUSHI" carry over to a new restaurant, and it says which merchant you've labeled is most similar. It starts once you have 20 categorized transactions, and it needs scikit-learn (see [Installation](#3-install-dependencies)).
4. **Seed keywords** in `src/config/rule_mapping.json`, matched as whole words: "pho" finds "PHO HOA 123" but not "ROGERS PHONE". They do most of the work until there's history to learn from.

When it's at least 85% sure, the transaction is labeled. From 50% up to that, it's labeled and put on the **To review** list. Below 50% it's left uncategorized, with its best suggestions on the list. The 85% can be changed in Settings.

**The backtest** replays your last 12 months in order. For each month it learns only from the months before, then compares its suggestions with the categories you have now. It reports, for each threshold, how many transactions would have been labeled without asking you and how many of those were right. Run it from Settings, or from `src/`:

```bash
python -m core.categorize.backtest --months 12
```

---

## Spending score API

A score from 1 to 10 for a small screen, such as a desk gadget: 10 is well under budget, 7 is on pace, 1 is far over. It compares what you've spent this month with where your budget says you should be by now.

**How it's worked out**

1. *Expected so far* is the budget times the share of the month gone by. On December 17, with a $1,500 budget, that's $1,500 × 17/31 = $822.58.
2. *Gap* is how far ahead of that you are, as a share of the whole budget: ($812.40 − $822.58) / $1,500 = −0.7%.
3. *Score* is 7 minus one point for every 5% of the budget you're ahead of pace, rounded and kept between 1 and 10: 7 + 0.14 rounds to **7, On track**.

So 15% of the budget under pace is a 10, and 30% over is a 1. Comparing the gap with the whole budget, not with what's expected so far, keeps the first days of a month steady: a $200 grocery run on the 2nd doesn't read as "double the pace".

- **The budget** is the one you set in Settings. Without one, it's your average month over the 12 complete months before this one, counting months with no spending as $0.
- **"This month"** is the month of your newest transaction, so the score doesn't drop to "nothing spent" while a statement is waiting to be imported. When that transaction is more than 7 days old, the label says **Import due** and `stale` is true.
- **Labels** are at most 12 characters: Well under (9–10), On track (7–8), A bit over (5–6), Over budget (3–4), Way over (1–2). Also Import due, Set budget and No data.
- **To tune it**, edit `src/config/spending_score.json`: the score for being on pace, how much of the budget a point is worth, how many months the average uses, when the data counts as old, and the labels.

**Running it**

1. Add a key to `.env`, a random string of at least 16 characters. To make one: `python -c "import secrets; print(secrets.token_urlsafe(24))"`
   ```
   MONEYTRACKER_API_KEY=your-random-string
   ```
2. From the repository root: `python src/api.py`
3. Ask for `http://<this computer's address>:8051/api/spending-score` with the key in an `X-API-Key` header:
   ```bash
   curl -H "X-API-Key: your-random-string" http://192.168.1.20:8051/api/spending-score
   ```
   ```json
   {"score":7,"label":"On track","spent":812.4,"budget":1500.0,"expected":822.58,"period":"2026-12","as_of":"2026-12-17","stale":false}
   ```
   A wrong or missing key gets a 401 with `{"error":"bad key"}`. Without any data, `score` is null and the label is No data.

- It's a separate small server that only serves the score, so the app itself, which has no login, stays on your computer alone. It opens your data read-only.
- It answers on every network the computer is on (`MONEYTRACKER_API_HOST=0.0.0.0`). Set it to `127.0.0.1` to keep it to this computer, or change the port with `MONEYTRACKER_API_PORT`.
- Requests are plain HTTP, so someone on the same network who can watch its traffic could read the key and the score. Use it on a network you trust, such as your home Wi-Fi, and don't forward the port to the internet.
- The gadget can only get a score while this computer is on and `src/api.py` is running. Polling every 15 to 30 minutes is plenty: the score only changes when your data or budget does.
- It doesn't run in demo mode.

---

## Tech Stack
- **[Dash](https://dash.plotly.com/)** — multipage dashboard framework.
- **[Plotly](https://plotly.com/python/)** — interactive data visualization.
- **[Dash AG Grid](https://dash.plotly.com/dash-ag-grid)** — the transactions table.
- **[PythonAnywhere](https://www.pythonanywhere.com/)** — python cloud hosting tool.
- **SQLite** (built into Python) — stores your transactions.
- **Pandas** — transaction parsing and data wrangling.
- **[PyMuPDF](https://pymupdf.readthedocs.io/)** — reads PDF statements.
- **[RapidFuzz](https://github.com/rapidfuzz/RapidFuzz)** — spots transactions you've already imported.
- **[scikit-learn](https://scikit-learn.org/)** (optional) — the categorizer's model.
- **Bootstrap (via dash-bootstrap-components)** — responsive layout and styling.

---

## Installation

Requires **Python 3.11 or 3.12**. The pinned PyMuPDF version has no Python 3.13 build.

### Supported statements

| Card | CSV export | PDF statement |
|---|---|---|
| BMO CashBack Mastercard | Yes | Yes |
| Scotia Momentum Visa | Yes | Not yet |
| Scotia Scene Visa | Yes | Not yet |

Scotiabank's CSV export doesn't say which card it came from, so the Import page asks, and suggests the card you chose last time. A file name with `momentum` or `scene` in it (for example `scene_2025-11.csv`) answers for you.

---

### 1. Clone the repository
```bash
git clone https://github.com/your-username/moneyTracker.git
cd moneyTracker
```

### 2. Create and activate a virtual environment
On **macOS/Linux**:  
```bash
python -m venv .venv
source .venv/bin/activate
```

On **Windows**:  
```bash
python -m venv .venv
.venv\Scripts\activate
```

### 3. Install dependencies
```bash
pip install -r requirements.txt
```

Everything installed takes about 440 MB. scikit-learn and SciPy are about 150 MB of that, and they're optional: to leave them out, delete the `scikit-learn` line from `requirements.txt` before installing. The categorizer then works from your rules, past labels and keywords, without the model.

On PythonAnywhere's free plan (512 MB of disk), install with `pip install --no-cache-dir -r requirements.txt`, so pip doesn't keep a second copy of everything it downloads.

### 4. Settings (optional)
Copy `.env.example` to `.env`. The main settings:
- `MONEYTRACKER_MODE`: `prod` (the default) uses your own data. `demo` runs on made-up data, the way the live demo does (see [Hosting the demo](#hosting-the-demo)).
- `MONEYTRACKER_DATA_DIR`: the folder for your data. Defaults to `src/data/personal/`.
- `MONEYTRACKER_API_KEY`, `MONEYTRACKER_API_HOST`, `MONEYTRACKER_API_PORT`: for the [spending score API](#spending-score-api).

### 5. Run the app
From the repository root:
```bash
python src/app.py
```

### 6. Open in browser
Once running, open your browser and go to:  
```
http://127.0.0.1:8050/
```
_(or use the link provided in your terminal after running the app)_

The app has no login, so keep it on your own computer: don't host it with your own data.

---

## Hosting the demo

Set `MONEYTRACKER_MODE=demo` before the app is imported (on PythonAnywhere, in the WSGI file, with `os.environ["MONEYTRACKER_MODE"] = "demo"`). In demo mode the app never opens `src/data/personal/`.

- Each visitor's copy of the data is a small SQLite file (about 270 KB) in `MONEYTRACKER_SANDBOX_DIR`, which defaults to a `moneytracker-demo` folder in the system's temp folder (`/tmp` on PythonAnywhere). A visitor's cookie lasts a day, and a copy is deleted a day after it last changed. When there are more than `MONEYTRACKER_MAX_SANDBOXES` (200), the oldest go first, so the folder stays under about 60 MB.
- Demo Bank statements are signed with a key that's made the first time and kept in that folder. If the folder is cleared, statements downloaded before then are refused. Set `MONEYTRACKER_DEMO_SECRET` to a long random string to keep them valid.
- scikit-learn is optional here too. Without it the demo still labels transactions from past labels and keywords.

---

## Your data

- Your transactions are stored in a SQLite database, `src/data/personal/moneytracker.db` (or in the folder `MONEYTRACKER_DATA_DIR` names). The folder is created on first run and is gitignored, so your data stays out of the repository.
- Before every import, undo of an import, or merge of two categories, a copy of the database goes in the `backups` folder next to it. Editing makes a copy too, at most once every 10 minutes, so a burst of changes doesn't push out older copies. The newest 20 are kept. To restore one, stop the app and copy it over `moneytracker.db`.
- **Export CSV** on the Transactions page downloads every transaction, for a spreadsheet or your own backups.
- A database from an earlier version of the app is upgraded the first time the new version starts, after a copy is saved in `backups`.
- **Coming from the CSV version?** On its first start, the app moves your transactions from `root.csv` into the database, checks that the number of transactions and every month's total match, and renames the file to `root.migrated-<date>.csv`. Keep that file until you're happy with the result. An older version of the app only reads `root.csv`, so to go back to one, rename the file back (changes made since won't be in it).
- On import, a credit is left out if its description contains one of the phrases in `src/config/statement_rules.json` (card payments, cashback redemptions). Every other credit is kept as a refund. If a payment line gets through, add its wording there.
- The categories you start with, and whether each is a need or a want, come from `src/config/necessity_mapping.json` the first time the app starts. After that, change them on the Settings page.
- The seed keywords are in `src/config/rule_mapping.json`. Your own rules are kept in the database and changed on the Settings page.

---

## Running the tests

```bash
pip install -r requirements-dev.txt
pytest
```

The tests use made-up statements and temporary folders, so they never read or change your data.

---

## Acknowledgements

This project was inspired and guided by several excellent resources:

- [Bradley Erickson’s Dash App Structure Repository](https://github.com/bradley-erickson/dash-app-structure) and his [Dash App Best Practices Blog Post](https://community.plotly.com/t/structuring-a-large-dash-application-best-practices-to-follow/62739) were both extremely useful in getting started with Dash and in keeping the project clean and organized. Thank you for your contributions to the community.  
- [Dylan Castillo’s Real Python article on Dash](https://realpython.com/python-dash/) was a great introduction to the framework and provided the idea to utilize PythonAnywhere for deployment.  
