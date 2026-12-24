"""
How well would the categorizer have done on your own history?

The backtest replays past months in order. For each month it trains only on
the transactions before it, suggests a category for every transaction in
it, and compares with the category you have now. Your rules are left out,
since they were written with hindsight.

The result says, for each confidence threshold, what share of transactions
would have been labeled automatically and how many of those were right, so
the threshold on the Settings page can come from your own data.

Run it from src/:  python -m core.categorize.backtest [--months 12]
"""
import argparse
import datetime as dt

import pandas as pd

from core import repo
from .categorizer import AUTO_CHOICES, REVIEW_THRESHOLD, Categorizer, auto_threshold, trusted
from .rules import Seeds

THRESHOLDS = (REVIEW_THRESHOLD, *AUTO_CHOICES)


def run(history=None, months=12, threshold=None, use_model=True):
    """
    Replay up to `months` of your most recent months.

    Returns:
        dict: tested (transactions), months (the ones replayed), top1 and top3
        (share where the first suggestion, or one of the first three, was
        right), by_threshold (a list of {threshold, share, count, accuracy}:
        what share would have been labeled automatically at that threshold,
        and how many of those were right), by_source ({source: {count,
        accuracy}}) and ran_at. None if there's under two months of history.
    """
    threshold = auto_threshold() if threshold is None else threshold
    history = trusted(repo.labeled_history() if history is None else history)  # checked against your labels only
    history = history.assign(month=history["date"].str[:7]).reset_index(drop=True)
    all_months = sorted(history["month"].unique())
    if len(all_months) < 2:
        return None
    seeds = Seeds.load(repo.category_names())

    results = []
    for month in all_months[1:][-months:]:
        test = history[history["month"] == month]
        categorizer = Categorizer(history[history["month"] < month], seeds=seeds, auto_threshold=threshold,
                                  use_model=use_model)
        for truth, prediction in zip(test["category"], categorizer.predict(
                test["description"].tolist(), test["cents"].tolist(), test["card"].tolist())):
            guess = prediction.category or (prediction.suggestions[0] if prediction.suggestions else None)
            results.append({
                "truth": truth,
                "category": prediction.category,
                "confidence": prediction.confidence if prediction.category else 0.0,
                "source": prediction.source or "none",
                "top1": guess == truth,
                "top3": truth in prediction.suggestions,
            })

    df = pd.DataFrame(results)
    if df.empty:
        return None
    labeled = df[df["category"].notna()]
    by_threshold = []
    for t in THRESHOLDS:
        auto = labeled[labeled["confidence"] >= t]
        by_threshold.append({
            "threshold": t,
            "share": len(auto) / len(df),
            "count": len(auto),
            "accuracy": float((auto["category"] == auto["truth"]).mean()) if len(auto) else None,
        })
    by_source = {
        source: {"count": len(group), "accuracy": float((group["category"] == group["truth"]).mean())}
        for source, group in labeled.groupby("source")
    }
    return {
        "tested": len(df),
        "months": all_months[1:][-months:],
        "top1": float(df["top1"].mean()),
        "top3": float(df["top3"].mean()),
        "by_threshold": by_threshold,
        "by_source": by_source,
        "ran_at": dt.datetime.now().isoformat(timespec="seconds"),
    }


def report(result):
    """The result as plain text."""
    if result is None:
        return "Not enough history yet: the backtest needs at least two months of categorized transactions."
    lines = [
        f"Replayed {len(result['months'])} months ({result['months'][0]} to {result['months'][-1]}), "
        f"{result['tested']} transactions.",
        f"First suggestion right: {result['top1']:.0%}. Right answer among the first three: {result['top3']:.0%}.",
        "",
        "Threshold  Labeled automatically  Of those, right",
    ]
    for row in result["by_threshold"]:
        accuracy = f"{row['accuracy']:.1%}" if row["accuracy"] is not None else "-"
        lines.append(f"{row['threshold']:>9.0%}  {row['share']:>21.0%}  {accuracy:>15}")
    return "\n".join(lines)


def main():
    from core import db
    parser = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    parser.add_argument("--months", type=int, default=12, help="how many recent months to replay (default 12)")
    args = parser.parse_args()
    db.init_db()
    print(report(run(months=args.months)))


if __name__ == "__main__":
    main()
