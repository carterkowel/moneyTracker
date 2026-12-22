"""
Statement check: whether each card's statements are all in, month by month.

A card's day is covered when:
- an import's period includes it: a PDF statement's printed period, or a
  CSV's first to last transaction;
- it falls between two of the card's transactions no more than JOIN_DAYS
  apart, so data from before imports were recorded (the old root.csv)
  counts too; or
- you said you didn't use the card then.

A gap is a run of days, from the card's first covered day to today, that
isn't covered. The last one, up to today, is the part the next statement
hasn't brought in yet.
"""
import datetime as dt
from dataclasses import dataclass, field

import pandas as pd

MONTHS_SHOWN = 12
JOIN_DAYS = 21          # transactions this close together cover the days between them
MIN_GAP_DAYS = 3        # fewer days than this missing isn't worth a mention
WEEKLY_DAYS = 7         # a card whose transactions are usually this close is used most weeks
STOPPED_DAYS = 60       # nothing imported for this long: offer to say you've stopped using the card
UNUSED_SETTING = "coverage_unused"  # [[card, first day, last day or None], ...]: days you didn't use a card
# How far back each bank's CSV download reaches, in months, by the start of the card's id
CSV_REACH = {"bmo_": ("BMO", 3), "scotia_": ("Scotia", 24)}

FULL, PARTIAL, NONE, OPEN, BEFORE = "full", "partial", "none", "open", "before"


@dataclass
class Gap:
    card: str
    start: dt.date
    end: dt.date            # the last day missing
    trailing: bool = False  # it runs to today: the next statement isn't in yet

    @property
    def days(self):
        return (self.end - self.start).days + 1

    def whole_months(self):
        """The months the gap covers in full, as pd.Periods."""
        months = pd.period_range(self.start, self.end, freq="M")
        return [m for m in months if m.start_time.date() >= self.start and m.end_time.date() <= self.end]


@dataclass
class Cell:
    month: pd.Period
    state: str              # FULL, PARTIAL, NONE, OPEN or BEFORE
    missing: int = 0        # days not covered


@dataclass
class CardCheck:
    card: str
    through: dt.date        # the latest day its imports or transactions cover
    cells: list = field(default_factory=list)
    gaps: list = field(default_factory=list)  # Gap, in the months shown, oldest first
    weekly: bool = False    # used most weeks


def csv_reach(card):
    """(bank, months back its CSV download reaches) for a card, or None."""
    return next((reach for prefix, reach in CSV_REACH.items() if card.startswith(prefix)), None)


def _merge(spans):
    out = []
    for start, end in sorted(tuple(span) for span in spans):
        if out and start <= out[-1][1] + 1:
            out[-1][1] = max(out[-1][1], end)
        else:
            out.append([start, end])
    return out


def _uncovered(spans, lo, hi):
    """Runs of days (ordinals) from lo to hi that no span covers."""
    runs, day = [], lo
    for start, end in spans:
        if end < day:
            continue
        if start > hi:
            break
        if start > day:
            runs.append((day, min(start - 1, hi)))
        day = max(day, end + 1)
        if day > hi:
            return runs
    if day <= hi:
        runs.append((day, hi))
    return runs


def _runs(days):
    """Spans of transaction days (ordinals, sorted) that are no more than JOIN_DAYS apart."""
    spans = []
    for day in days:
        if spans and day - spans[-1][1] <= JOIN_DAYS:
            spans[-1][1] = day
        else:
            spans.append([day, day])
    return spans


def _unused_spans(card, unused, days, today):
    """Days you said you didn't use the card. One with no last day runs until its next transaction, or today."""
    spans = []
    for item in unused or []:
        if len(item) != 3 or item[0] != card:
            continue
        try:
            start = dt.date.fromisoformat(item[1]).toordinal()
            end = dt.date.fromisoformat(item[2]).toordinal() if item[2] else None
        except (TypeError, ValueError):
            continue
        if end is None:
            later = [d for d in days if d >= start]
            end = later[0] - 1 if later else today
        if end >= start:
            spans.append((start, end))
    return spans


def check(rows, imports, unused=(), today=None, months=MONTHS_SHOWN):
    """
    Each card's coverage, for the months up to and including this one.

    Args:
        rows (pd.DataFrame): Your transactions: Date and Card.
        imports (pd.DataFrame): Your imports: card, period_start and period_end
            (YYYY-MM-DD, or None).
        unused (list): The UNUSED_SETTING.
        today (dt.date): For tests.

    Returns:
        list[CardCheck]: Every card in your data, by id, except one you said
        you'd stopped using before the months shown.
    """
    today = today or dt.date.today()
    shown = pd.period_range(pd.Period(today, freq="M") - (months - 1), pd.Period(today, freq="M"), freq="M")
    window_start = shown[0].start_time.date().toordinal()
    today_n = today.toordinal()

    days_by_card = {card: sorted({d.toordinal() for d in group["Date"].dt.date})
                    for card, group in rows.dropna(subset=["Card"]).groupby("Card")}
    periods = {}
    for item in imports.itertuples(index=False):
        if item.card and item.period_start and item.period_end:
            try:
                span = (dt.date.fromisoformat(item.period_start).toordinal(),
                        dt.date.fromisoformat(item.period_end).toordinal())
            except ValueError:
                continue
            periods.setdefault(item.card, []).append(span)

    out = []
    for card in sorted(set(days_by_card) | set(periods)):
        days = days_by_card.get(card, [])
        seen = _merge([*periods.get(card, []), *(tuple(s) for s in _runs(days))])
        if not seen:
            continue
        first, through = seen[0][0], min(seen[-1][1], today_n)
        spans = _merge([*seen, *_unused_spans(card, unused, days, today_n)])
        missing = _uncovered(spans, first, today_n)
        if seen[-1][1] < window_start and not any(end >= window_start for _, end in missing):
            continue  # you stopped using it before the months shown

        cells = []
        for month in shown:
            lo, hi = month.start_time.date().toordinal(), month.end_time.date().toordinal()
            if month == shown[-1]:
                cells.append(Cell(month, OPEN))
                continue
            if hi < first:
                cells.append(Cell(month, BEFORE))
                continue
            lo = max(lo, first)
            gone = sum(max(0, min(e, hi) - max(s, lo) + 1) for s, e in missing)
            state = FULL if gone < MIN_GAP_DAYS else NONE if gone >= hi - lo + 1 else PARTIAL
            cells.append(Cell(month, state, gone))

        gaps = [Gap(card, dt.date.fromordinal(s), dt.date.fromordinal(e), trailing=e >= today_n)
                for s, e in missing if e - s + 1 >= MIN_GAP_DAYS and e >= window_start]
        recent = [b - a for a, b in zip(days, days[1:]) if b >= today_n - 365]
        weekly = bool(recent) and float(pd.Series(recent).median()) <= WEEKLY_DAYS
        out.append(CardCheck(card=card, through=dt.date.fromordinal(through), cells=cells, gaps=gaps, weekly=weekly))
    return out


def add_unused(unused, card, start, end):
    """The UNUSED_SETTING with one more span: `end` None for 'until the card is used again'."""
    item = [card, start, end]
    return [list(x) for x in (unused or []) if list(x) != item] + [item]
