"""Judge the P12 announcement variants by the pre-registered rules.

Usage::

    python -m tools.p12_report reports_advanced/p12_fills.csv

See `docs/Review/p12_announcements_preregistration.md`. Prints only.
"""

from __future__ import annotations

import argparse

import numpy as np
import pandas as pd

from backtest.benchmarks import strategy_period_table
from backtest.metrics import portfolio_metrics

BASE = "model_5"
SPLIT = "2022-10-01"
SIZE = 20
RETURN = "Forward_Return_Chain_Pct"
SIGNAL = "Announcement_Signal"
PRIMARY = "model_5_events_10"
VARIANTS = (PRIMARY, "model_5_events_20")


def net_series(fills, strategy):
    table = strategy_period_table(
        fills, strategy, size=SIZE, return_column=RETURN, cost_rate_column="Cost_Rate_1M",
    )
    return pd.Series(table["Net_Pct"].to_numpy(), index=table["Signal_Date"].astype(str))


def summary(returns_pct):
    halves = (returns_pct[returns_pct.index < SPLIT], returns_pct[returns_pct.index >= SPLIT])
    return [portfolio_metrics(part.to_numpy()) for part in (returns_pct, *halves)]


def passes(base, variant):
    """P11's rule: +2 points of net CAGR, both halves ahead, drawdown at most 3 points deeper."""
    return (
        variant[0]["cagr_pct"] - base[0]["cagr_pct"] >= 2.0
        and variant[1]["cagr_pct"] > base[1]["cagr_pct"]
        and variant[2]["cagr_pct"] > base[2]["cagr_pct"]
        and variant[0]["max_drawdown_pct"] >= base[0]["max_drawdown_pct"] - 3.0
    )


def describe(values):
    values = pd.Series(values).dropna()
    return values.mean(), values.mean() / values.std(ddof=1) * np.sqrt(len(values)), len(values)


def rank_ic(rows):
    """Monthly Spearman of the signal with next-month return over the universe."""
    out = []
    for _date, period in rows.groupby("Signal_Date"):
        period = period.dropna(subset=[SIGNAL, RETURN])
        if len(period) >= 30 and period[SIGNAL].nunique() > 1:
            out.append(period[SIGNAL].rank().corr(period[RETURN].rank()))
    return describe(out)


def bucket_excess(rows):
    """Mean next-month return over the month's median, for stocks with good, no and bad news."""
    rows = rows.dropna(subset=[SIGNAL, RETURN]).copy()
    rows["Excess"] = rows[RETURN] - rows.groupby("Signal_Date")[RETURN].transform("median")
    bucket = np.sign(rows[SIGNAL]).map({1.0: "good news", 0.0: "no news", -1.0: "bad news"})
    return rows.groupby(bucket)["Excess"].agg(["mean", "count"])


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    parser.add_argument("fills")
    args = parser.parse_args(argv)
    fills = pd.read_csv(args.fills, low_memory=False)

    results = {name: summary(net_series(fills, name)) for name in (BASE, *VARIANTS)}
    print(f"Monthly Top {SIZE}, net. Halves split at signal {SPLIT}.")
    print(f"{'strategy':22} {'CAGR':>6} {'1st':>6} {'2nd':>6} {'maxDD':>7} {'Sharpe':>6}  pass")
    for name, (full, first, second) in results.items():
        verdict = "" if name == BASE else ("yes" if passes(results[BASE], results[name]) else "no")
        print(f"{name:22} {full['cagr_pct']:6.1f} {first['cagr_pct']:6.1f} {second['cagr_pct']:6.1f} "
              f"{full['max_drawdown_pct']:7.1f} {full['sharpe']:6.2f}  {verdict}")

    rows = fills[fills["Strategy"] == PRIMARY]
    moved = rows[SIGNAL].fillna(0).ne(0)
    print(f"\nStock-months with a non-zero signal: {moved.mean():.1%} of {len(rows):,}")
    mean, t, months = rank_ic(rows)
    print(f"Diagnostic: signal rank IC with next-month return {mean:+.4f} (t {t:.1f}); {months} months")
    print("Next-month return over the month's median, %:")
    print(bucket_excess(rows).round(3).to_string())
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
