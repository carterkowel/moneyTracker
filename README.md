# moneyTracker

**moneyTracker** is a multipage interactive dashboard built with [Dash](https://dash.plotly.com/) that makes tracking your expenses and analyzing spending habits effortless.  

It allows you to upload your credit card statements, categorize transactions, explore spending patterns, and use tools like a credit card comparison and a budget check — all in one place.

---

## Live Demo  

[Try the live demo here](https://ckowel01.pythonanywhere.com)  

The demo runs on **made-up spending**: 18 months of it, ending today, on two cards from Demo Bank, a bank that doesn't exist. It's written the way real statements read (`SQ *JJ BEAN #7165 VANCOUVER BC`), with subscriptions (two of which go up in price), trips, December shopping, refunds, and a few places you haven't been before every month. A few budgets and the trips are already set, December's gifts are tagged, a Costco run is split between groceries and shopping, and one dinner is split with the friends who paid you back.

- **The copy is yours.** Each visitor gets a private copy of the data, so you can import, recategorize, add rules and change settings. Nobody else sees your changes, and the copy is deleted a day after you start. **Start over** in the banner puts it back as it was.
- **Try an import.** Its newest statements haven't been imported yet. On the Import page, pick a card and a statement from Demo Bank, then download it as a CSV and drop it in, or send it straight to the preview. Because the demo made the data, it knows the right category for every transaction, so the preview says how many the categorizer got right.
- **It only takes Demo Bank statements.** Each one is signed when it's made, and the demo refuses any other file, so a real statement is never read or stored.
- Without cookies, the demo still works but can't keep changes.

---

## Features

### Overview
The home page. One row of filters (period, cards, categories, and what to group by) applies to everything on it.
- **The figures across the top:** what you spent in the latest complete month against your typical month, the typical month itself, how your spending splits between needs and wants, and how many transactions are waiting for review.
- **Travel is set aside.** A trip or two a year would make every other month look cheap next to the average, so the month's figure and the typical month leave travel out, and say how much they left out. The chart still shows it. Which categories are set aside is in `src/config/habits.json`.
- **Trips** you add in Settings count as travel too: on those days, restaurants, rides, transit and recreation/entertainment move to Travel, so a week away doesn't skew your habits, budgets or eating-out score. A transaction's details say what it moved from.
- **Split transactions** count each part in its own category, and a part someone paid you back for isn't counted. Neither is a transaction with a tag that's left out of your spending (see [Settings](#settings)). A part's details say it's part of a split.
- **The typical month** is the middle one of the period's complete months (the median), so one big month doesn't move it. Under it is what travel averages a month on its own.
- **Habits:** for the latest complete month, eating out against groceries and rides against transit: what share of each pair went to the one you'd rather spend less on, against your typical share, with a small bar for each of the last 12 months. The pairs are in `src/config/habits.json`.
- **Eating out:** what's behind the latest complete month's eating out, against your typical month: what you spent, how many visits and what a visit cost, how many meals were over $40, the share of the spending that went on those and on weekends, delivery, and new places. Under it are the places you went most (twice or more) and the new ones. The $40 and the delivery services are in `src/config/habits.json`.
- **Budgets:** each category with a monthly budget, the latest complete month against it ("$93 over", "$14 left"), and the month so far against its pace: a tick marks the share of the budget those days get if spending is even across the month. Budgets are set with each category in Settings.
- **Monthly spending:** a column for each month, stacked by category (needs at the bottom, wants on top), by need or want, or by card, with your typical month as a dashed line. Hover a month for its breakdown, or click it to list its transactions.
- **By category:** each category's average month, its latest month, and the change between them. Only wants are colored as better or worse than usual; spending more on groceries or transit isn't a bad sign. Click a name to list its transactions.
- **Top merchants** for the period, by how much you spent. Click one to list its transactions, with a link to its [page](#merchant-pages).
- A month with no spending counts as $0 in every average. Averages leave out months that aren't complete: the current month, and the month your data stops in, unless it stops in that month's last week (a statement you haven't imported yet would otherwise look like a cheap month). Those months are drawn faded.
- Each category keeps its color in every chart, and cards are shown by name.

### Overview / Month in review
- A page for each complete month, in a tab next to the dashboard. **‹** and **›** step through the months.
- **The tiles:** that month's eating-out score, everyday spending against your typical month (travel and trips set aside, with what was set aside), and how many of the last 12 months you were at or under your eating-out target, with a square for each month. One month over doesn't wipe out the rest. Settings shows the same count under the score.
- **Compared with your typical month:** the categories in your habit pairs first (eating out, groceries, rides, transit), then your biggest others, with the rest as *Everything else*. The typical month is the middle of the 6 complete months before the one reviewed, worked out as for the eating-out score, so the score and the table agree; your first month has nothing to compare with. Only wants are colored as better or worse.
- **Worth a look:** a subscription whose price went up, places you hadn't been to before (travel doesn't count), the biggest purchase, and refunds, each with the purchase it paid back when one fits (the same place and amount, within 120 days).
- **A note for next month:** write one, and next month's review shows it back to you.

---

### Import
- Drag-and-drop or upload your statements (see [Supported statements](#supported-statements)).
- For each file it shows the card, the dates, how many transactions are new, and, for a PDF, whether they add up to the statement's subtotal.
- Refunds are kept, so they reduce your spending; card payments and cashback redemptions are left out.
- Skips transactions you've already imported (the same date, amount and card), so overlapping statements are safe to import, even when the bank prints a purchase differently from one download to the next.
- A preview shows the category suggested for each new transaction and why, with the ones to check first. See [How categorizing works](#how-categorizing-works).
- **Undo this import** removes everything the import added.
- **Have you imported everything?** A mark for each card's month over the past year: all in, some days missing, nothing, or not over yet. Below it is what's missing: a month with nothing on a card, or a few weeks with nothing on a card you use most weeks. The days a statement covers count, even with no purchases on them.
- **Didn't use it** stops a gap from showing, and **Stopped using it** puts a card away. For BMO, it says the date to download a CSV by, since BMO's CSV reaches back about 3 months; after that, use the PDF.

---

### Transactions
- **To review** lists the transactions the categorizer wasn't sure about, with its suggestions as buttons. Tick "Also the other ones from …" to set a merchant's other transactions too, or "Always use it for …" to make a rule.
- **Accept the suggested categories** confirms all its guesses at once.
- A table of every transaction, with search, filters and sorting. Click a category or a note to change it, tick several transactions to set one category for all of them, or use **Edit details** for the date and amount.
- **Tag** labels the transactions you tick, such as *wedding* or *gifts*, and lists the tags they have already, each with **Remove**. Each tag gets a view of its own in the list above the table, and the table has a Tags column.
- **Split** divides one transaction between categories: a Costco run that was $150 of groceries and $50 of shopping, or a dinner you paid for where friends paid you back (choose *Paid back* for their part, and it isn't counted as your spending). Leave one amount empty and it gets what's left. A split transaction shows its categories joined (Groceries + Shopping); change them with **Split** again, or **Put back in one piece**. The **Split** view lists them all.
- Every change is saved right away, with an **Undo**. Each category you set teaches the categorizer.
- **Export CSV** downloads all your transactions, with their tags and, for a split one, its parts.
- The Overview's lists link here with the search box filled in, so you can change what you found.
- A search for a merchant's name links to the [merchant's page](#merchant-pages).

---

### Merchant pages
- Open one from the Overview's top merchants, a month in review, Recurring charges, or a search on the Transactions page.
- The past 12 complete months: what you spent there and its share of the category, the average purchase against the year before, your busiest days of the week, and the latest month against your typical one, with a chart of each month and the latest purchases.
- **How it's labeled:** its category and what set it (you, a rule or the categorizer), how your statements print its name, the names merged into it, and which of your cards earns the most there.
- **Change category** sets every transaction from it and adds a rule, so future imports get it too. **Merge** makes another name read as this one (not in the demo).

---

### Tools / Recurring charges
- Finds subscriptions and bills in your transactions: three or more charges from one merchant, on a steady rhythm (weekly to yearly, a missed charge allowed), at a steady price apart from a change or two.
- For each: how often, the latest price, what it costs a year, and when it was last charged and is next due. Bills whose amount moves a little, such as a phone bill, show the middle of the latest charges.
- **Price went up** flags a rise in the last 12 months, with the old price and the date it changed.
- **Stopped** lists the ones with no charge since the last one was due, from the past year.
- Each name links to its [merchant's page](#merchant-pages). If one merchant shows up under two names, merge them there or in Settings.

---

### Tools / Card comparison
- Ranks credit cards by what you'd keep in a year, rewards less the annual fee, on your own spending for the period you pick.
- Sorts your spending into the kinds cards reward: groceries, dining, food delivery, gas, transit, recurring bills, drugstores and so on. Merchant names come first (Safeway is a Sobeys-family store, Costco isn't counted as groceries), then your categories.
- Knows which stores don't take every card. Costco and its gas bars take only Mastercard, and No Frills, Real Canadian Superstore, Loblaws and most other Loblaw grocery stores don't take Amex, nor do FreshCo (a Sobeys store) and Food Basics (a Metro store). A card those stores don't take earns nothing on what you spend there, so the best split puts that spending on a card they do take, and a pair that neither is taken at says so ("Costco takes neither card"). What your cards actually earned still counts every purchase they made.
- Works month by month, so a cap like "3% on the first $500 a month" counts only in the months you go over it.
- Shows what your cards earn the way you use them now, the best way to split your spending between the cards you hold, and the best pair of cards overall.
- Type over any amount to try a what-if, and tick "First year" to count welcome offers and fee waivers. It leaves out offers you can't get, such as one only for people new to a bank whose card you hold.
- A side-by-side table shows where each card earns, with how close you come to each cap, and the spending at which a fee card pays for itself.
- Add a card of your own; it's kept in your browser. Pick its network (Visa, Mastercard or Amex) so the stores that don't take it are counted; leave it as *Not sure* and it's counted as taken everywhere.
- The cards and their rates are in `src/config/card_catalog.json`, each with its network, the page the rates came from and the date they were checked. Rates change, so check the issuer's site before applying. The kinds of spending, which merchants and categories go in each, and which networks a store takes, are in `src/config/reward_categories.json`. Stores change what they take, so check yours.
- With many kinds of spending (more than 13), the best split keeps a few small ones on the same card as the kind they're part of, such as food delivery with dining, so it stays quick.

### Tools / Card comparison / Your cards in use
- A tab next to the comparison: which of the cards you hold to use for each kind of spending, and where to switch once a cap is used up ("Groceries, up to $500 a month: BMO CashBack, 3% back. Past $500, switch to Scotia Scene+"). It only picks a card the store takes, and says so for a store that takes only some cards, such as Costco. Paying at Costco with your only Mastercard isn't counted as a miss, even if another card earns more elsewhere.
- **Missed:** what paying with another card cost you in the period, by kind of spending and card. Caps are counted the way the bank counts them: a monthly cap fills up through the month and starts again on the 1st, a yearly one through the calendar year.
- Under each row are its purchases, latest first: the date, the place (linked to its page) and what it missed, so you can see where to reach for the other card.
- The guide's way gives each capped rate the purchases that gain the most from it. A purchase that went past a cap partway on the right card isn't a miss, since a payment can't be split between cards.
- Notes on the caps the guide relies on, and when you went past them. Refunds, and cards that aren't in the catalog, aren't counted.

---

### Tools / What-if planner
- Small changes to a typical month, priced from your own past year: eat out fewer times, take transit instead of some rides (each saves the ride less a fare), or cancel subscriptions.
- Shows what you'd keep in a year and a month, what it does to your eating-out score and to rides' share of getting around, and how many months of these savings a goal would take.
- The typical figures are the middle of your complete months, with trips left out. Subscriptions are the recurring charges still coming in categories that are wants, so a phone bill or a transit pass isn't offered. The categories and the transit fare are in `src/config/habits.json`.
- Nothing here changes your data. The goal you type is kept in your browser.

---

### Tools / Budget (50/30/20)
- Compares your month with the **50/30/20 rule**: 50% of your take-home pay on needs, 30% on wants, 20% saved.
- Card spending on needs and wants comes from your data, as an average month over the period you pick. Add housing and other costs, or enter all your own numbers.
- Savings is what's left of your pay, unless you enter it.
- A bar for each part shows its share of your pay against its target, and a chart shows needs and wants month by month against your take-home pay.
- What you type is remembered in your browser, not on the server.

---

### Settings
- **Categories:** add, rename, merge or delete them, mark each as a need or a want, pick its color in the charts, and give it a monthly budget.
- **Trips:** a name and the first and last day. The table shows how many transactions each one moves to travel. Which categories move is in `src/config/habits.json`.
- **Tags:** each tag with how many transactions have it, their total and their dates, linked to its view on the Transactions page. Rename a tag (renaming it to one you have puts the two together) or delete it. Turn on **Not my spending** for a tag whose transactions aren't yours to count, such as work expenses that get paid back: totals, budgets, the 50/30/20 budget and the eating-out score leave them out.
- **Rules:** "when the description has *jj bean*, set the category to *Restaurants*", optionally only on one card or for some amounts, or written as a regular expression. A new rule can also relabel the past transactions it matches, except ones you categorized yourself.
- **Merchant names:** names that look like one merchant (`JJ BEAN COMMERCIAL DRIV` and `JJ BEAN COMMERCIAL DRIVE`), each with **Merge** and **Not the same**, a box to merge any names you pick, and the names you've merged, each of which can be taken apart again. Merges are saved in your data folder (see [Your data](#your-data)). Not in the demo.
- **Copies:** transactions that are in your data twice, with a button to remove them (after a backup), and same-day, same-amount pairs with different names to check by hand. Mark one **They're different** and it stops showing up. If it's one purchase after all, **Keep one** says which transaction stays and which go, then keeps the one you labeled (or the oldest), after a backup; a category, note, tags or split you set on the others move to it. Not in the demo.
- **Categorizer:** how sure it must be to label a transaction without asking you, what it has learned from, and a backtest of how well it does on your own data.
- **Eating-out score:** your monthly target for eating out, and last month's score from 1 to 10. See [Spending score](#spending-score).

---

### Light or dark
- The half-circle at the end of the navigation bar chooses **Light**, **Dark** or **Match the system**, the default, which follows your computer's setting, even when it changes while the page is open. The choice is kept in your browser.
- The dark theme keeps every category's color, with three of them (Recreation/entertainment, Shopping and Miscellaneous) and the needs and wants blues made lighter so they stand out on the dark background. The colors were checked with a palette validator, for colour-blind viewers and for contrast, in both themes.

---

### Help
- How to use the app, on one page, from **Help** in the navigation bar.
- **Once or twice a month:** download your statements, import them, sort out the transactions it wasn't sure about, then see how the month went.
- **Things to check:** the newer parts of the app, each with what to look for. Tick them off as you go; your browser remembers the ticks.
- **Good to know:** short tips: trips, splitting a bill, work expenses, budgets, undo and backups, exporting, and starting the app.
- In the demo, it starts from a Demo Bank statement and leaves out what only your own data has: backups, copies and the desk gadget.

---

## How categorizing works

Every new transaction gets a suggested category, how sure the categorizer is (0 to 100%), and the reason. In order:

1. **Your rules** (Settings) always win.
2. **Your past labels for the same merchant.** Descriptions are cleaned to a merchant name first, so `SQ *JJ BEAN #23 VANCOUVER BC` and `JJ BEAN #8` are both JJ BEAN, and a merchant's other names are put together (`COMPASS WEB` and `COMPASS CARD` are both Compass Card; see [Your data](#your-data)). Categories you set yourself outweigh the ones from the old CSV.
3. **A small model** for merchants it hasn't seen. It learns from pieces of merchant names, so "PIZZ" or "SUSHI" carry over to a new restaurant, and it says which merchant you've labeled is most similar. It starts once you have 20 categorized transactions, and it needs scikit-learn (see [Installation](#3-install-dependencies)).
4. **Seed keywords** in `src/config/rule_mapping.json`, matched as whole words: "pho" finds "PHO HOA 123" but not "ROGERS PHONE". They do most of the work until there's history to learn from.

When it's at least 85% sure, the transaction is labeled. From 50% up to that, it's labeled and put on the **To review** list. Below 50% it's left uncategorized, with its best suggestions on the list. The 85% can be changed in Settings.

It learns only from labels you set: categories you picked or accepted on the **To review** list, the ones your rules set, and the ones from the old CSV. It never learns from its own guesses, however sure it was, so a wrong guess can't teach it to make the same guess again more surely. Accept or fix a guess and it learns from it then.

**The backtest** replays your last 12 months in order. For each month it learns only from the months before, then compares its suggestions with the categories you set. It reports, for each threshold, how many transactions would have been labeled without asking you and how many of those were right. Run it from Settings, or from `src/`:

```bash
python -m core.categorize.backtest --months 12
```

---

## Spending score

A score from 1 to 10 for a small screen, such as a desk gadget, on how last month's eating out went against your target: 10 is well under, 7 is on target, 1 is far over. It counts only eating out (the Restaurants category), leaving out meals on your trips, so a trip can't make a month look good or bad, and it scores a finished month: statements come in once or twice a month, so this month's numbers are never complete. It's last month's result, to beat this month.

**How it's worked out**

1. *The month* is the latest one your data covers in full: last month, once its statements are imported. As on the Overview, your data covers a month when it reaches that month's last week.
2. *Spent* is that month's Restaurants total, refunds taken off. Only your part of a split bill counts, and a transaction with a tag that's left out doesn't count. Say it's $463 against a $400 target.
3. *Score* is 7, plus a point for every 10% of the target you came in under, or minus one for every 10% over, rounded and kept between 1 and 10: $463 is 15.75% over, 7 − 1.575 = 5.425, so **5, A bit over**.

So 30% under the target is a 10, and 60% over is a 1.

- **The target** is the one you set in Settings. Without one, it's your typical month: the middle of the 6 complete months before, counting months with nothing as $0.
- **Labels** are at most 12 characters: Great month (9–10), Under target (8), On target (7), A bit over (5–6), Over target (3–4), Way over (1–2). Also Set target and No data.
- **To tune it**, edit `src/config/spending_score.json`: which categories count, the score for being on target, how much of the target a point is worth, how many months the typical month uses, and the labels.

**What it returns**

| Field | Meaning |
|---|---|
| `score`, `label` | The score and its label. `score` is null without a full month of data or a target. |
| `period` | The month scored, `YYYY-MM`. |
| `spent`, `target` | Eating out that month, and the target, in dollars. |
| `prev_score` | The month before, against the same target. |
| `streak` | Months in a row at or under the target, up to the month scored. |
| `so_far` | Eating out since the month scored, up to your newest transaction. |
| `as_of` | The date of your newest transaction. |
| `import_due` | True when last month's statements aren't imported yet, so the score is for the month before. |
| `rides` | Rides (Evo, Uber and the like) in the month scored, or null without a Rides category. |

**Sending it to a gadget (MQTT)**

The score is sent to an MQTT broker as a *retained* message: the broker keeps the latest one and hands it to the gadget whenever it connects. The gadget can be anywhere, switched off when you import, and this computer can be off when the gadget reads it. A free [EMQX Serverless](https://www.emqx.com/en/cloud/serverless-mqtt) deployment is plenty: its free monthly allowance (1M session minutes, 1 GB) is far more than one score and one gadget use. (HiveMQ's free Serverless plan closes on December 31, 2026.)

1. Create a free Serverless deployment on EMQX Cloud, and set its monthly spending limit to $0 so it can never cost anything. Under *Access Control*, add two users: one for this computer and one for the gadget, and under *Authorization* allow the gadget's user only to **subscribe** to `moneytracker/score`.
2. Install the client library: `pip install paho-mqtt` (it's in `requirements.txt`).
3. Add the cluster to `.env`:
   ```
   MONEYTRACKER_MQTT_HOST=abc123.ala.us-east-1.emqxsl.com
   MONEYTRACKER_MQTT_USER=laptop
   MONEYTRACKER_MQTT_PASSWORD=its-password
   ```
   It uses port 8883 (MQTT over TLS) and the topic `moneytracker/score` unless you set `MONEYTRACKER_MQTT_PORT` or `MONEYTRACKER_MQTT_TOPIC`.
4. Keep it running from the repository root: `python src/publish_score.py --watch`. Every 2 minutes it works out the score and sends it if it changed, or if a day has passed since it was last sent. It reads `.env` again each time and keeps trying through network outages. On Windows, have Task Scheduler start it at logon with `pythonw.exe` so no window stays open. `python src/publish_score.py` on its own sends it once.

The message is the fields below plus `sent_at`, when it was sent (UTC, ISO 8601), as compact JSON of about 250 bytes. Nothing else leaves your computer: no transactions, merchants or statements. **Settings** shows where it's sent, when it last went and any error, with a **Send now** button.

The gadget connects on port 8883 with TLS and its own user, and subscribes to the topic. A device that checks certificates, such as an ESP32, needs the root certificate the deployment's overview offers for download. For a browser or a phone app, the deployment also takes MQTT over secure WebSockets on port 8084 (`/mqtt`). EMQX stops a deployment after 30 days with no connections; the gadget connecting keeps it going.

**Or ask this computer for it (API)**

The older way: a small server on this computer that the gadget asks, on your network. It only works while this computer is on.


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
   {"score":5,"label":"A bit over","period":"2026-11","spent":463.0,"target":400.0,"prev_score":4,"streak":0,"so_far":180.0,"as_of":"2026-12-12","import_due":false,"rides":77.0}
   ```
   A wrong or missing key gets a 401 with `{"error":"bad key"}`. Without any data, `score` is null and the label is No data.

- It's a separate small server that only serves the score, so the app itself, which has no login, stays on your computer alone. It opens your data read-only.
- It answers on every network the computer is on (`MONEYTRACKER_API_HOST=0.0.0.0`). Set it to `127.0.0.1` to keep it to this computer, or change the port with `MONEYTRACKER_API_PORT`.
- Requests are plain HTTP, so someone on the same network who can watch its traffic could read the key and the score. Use it on a network you trust, such as your home Wi-Fi, and don't forward the port to the internet.
- The gadget can only get a score while this computer is on and `src/api.py` is running. Polling every 15 to 30 minutes is plenty: the score only changes when you import statements or change the target.
- It doesn't run in demo mode.
- After you update the app, restart `src/api.py` (or `src/publish_score.py --watch`) so it runs the new code. If it starts at logon from Task Scheduler, restart that task, or sign out and back in.

---

## Tech Stack
- **[Dash](https://dash.plotly.com/)** — multipage dashboard framework.
- **[Plotly](https://plotly.com/python/)** — interactive data visualization.
- **[Dash AG Grid](https://dash.plotly.com/dash-ag-grid)** — the transactions table.
- **[PythonAnywhere](https://www.pythonanywhere.com/)** — python cloud hosting tool.
- **SQLite** (built into Python) — stores your transactions.
- **Pandas** — transaction parsing and data wrangling.
- **[PyMuPDF](https://pymupdf.readthedocs.io/)** — reads PDF statements.
- **[scikit-learn](https://scikit-learn.org/)** (optional) — the categorizer's model.
- **Bootstrap (via dash-bootstrap-components)** and **[Bootstrap Icons](https://icons.getbootstrap.com/)** — responsive layout, styling and icons. Both are served with the app from `src/assets/vendor` (with their MIT licenses), so pages don't load anything from another site.
- **pytest** and **GitHub Actions** — the tests run on every push and pull request.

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
- `MONEYTRACKER_MQTT_HOST`, `_PORT`, `_USER`, `_PASSWORD`, `_TOPIC`: where the [spending score](#spending-score) is sent for a gadget.
- `MONEYTRACKER_API_KEY`, `MONEYTRACKER_API_HOST`, `MONEYTRACKER_API_PORT`: for the [spending score API](#spending-score).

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
- The pages load nothing from other sites: the styles, icons and scripts are served by the app itself, so it works without an internet connection, and opening it tells no one else that you did.
- Before every import, undo of an import, or merge of two categories, a copy of the database goes in the `backups` folder next to it. Editing makes a copy too, at most once every 10 minutes, so a burst of changes doesn't push out older copies. The newest 20 are kept. To restore one, stop the app and copy it over `moneytracker.db`.
- **Export CSV** on the Transactions page downloads every transaction, for a spreadsheet or your own backups.
- A database from an earlier version of the app is upgraded the first time the new version starts, after a copy is saved in `backups` (for example `…-before-upgrade-to-v4.db`, the version that added tags and splits; v3 added budgets and trips).
- **Coming from the CSV version?** On its first start, the app moves your transactions from `root.csv` into the database, checks that the number of transactions and every month's total match, and renames the file to `root.migrated-<date>.csv`. Keep that file until you're happy with the result. An older version of the app only reads `root.csv`, so to go back to one, rename the file back (changes made since won't be in it).
- **Counted twice?** An older version matched imports to your past transactions by description, so a statement whose purchases the bank printed differently from your old CSV could add them a second time. To list any copies, from `src/`:
  ```bash
  python -m core.duplicates
  ```
  Or use **Copies** in Settings, which does the same. The command lists each copy with the transaction it repeats, and the groups it left alone because they could be real repeats (two different shops, or the same shop with different names it can't tell apart). Add `--remove` to delete the copies; a backup is made first. A category you set yourself on a copy moves to the transaction kept, and so do its tags, and its split if the one kept isn't split. When an imported statement shows more purchases than the old CSV (two plane tickets where the CSV had one), the statement's are kept. Running it again after `--remove` finds nothing more.
- On import, a credit is left out if its description contains one of the phrases in `src/config/statement_rules.json` (card payments, cashback redemptions). Every other credit is kept as a refund. If a payment line gets through, add its wording there.
- The categories you start with, and whether each is a need or a want, come from `src/config/necessity_mapping.json` the first time the app starts. After that, change them on the Settings page.
- The seed keywords are in `src/config/rule_mapping.json`. Your own rules are kept in the database and changed on the Settings page.
- **One merchant, several names.** Banks print some merchants differently from one statement to the next (`AMZN MKTP CA`, `AMAZON.CA`). The names they go by are put together, so the Overview's top merchants and the categorizer see one merchant:
  - Chains are in `src/config/merchant_aliases.json`.
  - Your own shops go in `merchant_aliases.json` in your data folder (`src/data/personal`), in the same form. **Merchant names** in Settings writes this file for you. It stays out of the repository, and its names win. A merged name can itself be merged into another; the name at the end of the chain is the one shown.
  - Each entry is the name to show, then its other names: the description without store numbers, city and province (`COMPASS WEB` for `COMPASS WEB BURNABY BC`). Case, apostrophes, `&` and dots don't matter. A name ending in `*` matches every name that starts with it.
  - After you change either file, the merchant names stored with your transactions are worked out again the next time the app starts.

---

## Running the tests

```bash
pip install -r requirements-dev.txt
pytest
```

The tests use made-up statements and temporary folders, so they never read or change your data. GitHub Actions runs them on every push and pull request (`.github/workflows/tests.yml`).

---

## Acknowledgements

This project was inspired and guided by several excellent resources:

- [Bradley Erickson’s Dash App Structure Repository](https://github.com/bradley-erickson/dash-app-structure) and his [Dash App Best Practices Blog Post](https://community.plotly.com/t/structuring-a-large-dash-application-best-practices-to-follow/62739) were both extremely useful in getting started with Dash and in keeping the project clean and organized. Thank you for your contributions to the community.  
- [Dylan Castillo’s Real Python article on Dash](https://realpython.com/python-dash/) was a great introduction to the framework and provided the idea to utilize PythonAnywhere for deployment.  
