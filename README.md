# moneyTracker

**moneyTracker** is a multipage interactive dashboard built with [Dash](https://dash.plotly.com/) that makes tracking your expenses and analyzing spending habits effortless.  

It allows you to upload your credit card statements, categorize transactions, explore spending patterns, and use financial tools like cashback calculators and budgeting helpers — all in one place.

---

## Live Demo  

[Try the live demo here](https://ckowel01.pythonanywhere.com)  

> The demo version includes **simulated credit card data** for you to explore all the app’s features.  
> (Uploading your own statements is disabled in demo mode.)

---

## Features

### Edit & Upload
- Drag-and-drop or upload your statements (see [Supported statements](#supported-statements)).
- Automatically extracts the transactions. Refunds are kept, so they reduce your spending; card payments and cashback redemptions are left out.
- Skips transactions you've already imported, so overlapping statements are safe to upload.
- **Auto-categorizes** transactions using keyword detection.
- Lists the transactions it couldn't categorize first, so you can label them by hand.
- Displays reminders for how recently data was updated for each credit card.

---

### Analysis
- Explore your stored spending data interactively.
- Adjust the timeline (all data, the last 12 full months, a single year, or a custom range).
- Filter transactions by **category**, **necessity (needs vs wants)**, or **credit card**.
- Visualize:
  - **Monthly spending trends** (line and bar plots).
  - **Average monthly spending** by category. A month with no spending in a category counts as $0.

---

### Tools / Credit Card Cashback Calculator
- Quickly estimate how much cashback you’d earn with various credit cards.
- Compare against your actual spending data.
- Helps decide whether to:
  - Stick with your current cards,
  - Switch to a new one, or
  - Justify annual-fee cards.

---

### Tools / 50-30-20 Budgeting
- Simple tool that compares your spending habits against the **50/30/20 rule**:
  - **50% Needs**
  - **30% Wants**
  - **20% Savings**
- Provides real-time feedback on whether you’re meeting the targets.

---

## Tech Stack
- **[Dash](https://dash.plotly.com/)** — multipage dashboard framework.
- **[Plotly](https://plotly.com/python/)** — interactive data visualization.
- **[PythonAnywhere](https://www.pythonanywhere.com/)** — python cloud hosting tool.
- **Pandas** — transaction parsing and data wrangling.
- **[PyMuPDF](https://pymupdf.readthedocs.io/)** — reads PDF statements.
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

Scotiabank's CSV export doesn't say which card it came from, so put `momentum` or `scene` in the file name (for example `scene_2025-11.csv`).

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

### 4. Settings (optional)
Copy `.env.example` to `.env`. It has one setting, `MONEYTRACKER_MODE`:
- `prod` (the default) uses your own data.
- `demo` runs on simulated data with uploads and editing switched off. The live demo runs this way.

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

---

## Your data

- Your transactions are saved in `src/data/personal/root.csv`. The folder is created on first run and is gitignored, so your data stays out of the repository. Back this file up.
- On import, a credit is left out if its description contains one of the phrases in `src/config/statement_rules.json` (card payments, cashback redemptions). Every other credit is kept as a refund. If a payment line gets through, add its wording there.
- Category keywords are in `src/config/rule_mapping.json`, and the needs/wants split is in `src/config/necessity_mapping.json`.

---

## Acknowledgements

This project was inspired and guided by several excellent resources:

- [Bradley Erickson’s Dash App Structure Repository](https://github.com/bradley-erickson/dash-app-structure) and his [Dash App Best Practices Blog Post](https://community.plotly.com/t/structuring-a-large-dash-application-best-practices-to-follow/62739) were both extremely useful in getting started with Dash and in keeping the project clean and organized. Thank you for your contributions to the community.  
- [Dylan Castillo’s Real Python article on Dash](https://realpython.com/python-dash/) was a great introduction to the framework and provided the idea to utilize PythonAnywhere for deployment.  
