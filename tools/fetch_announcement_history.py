"""By hand: NSE's corporate announcements, month by month, into the backtest archive.

One request a month (the API caps no window: 5,233 records for March 2019 in one
reply), kept as ``{root}/announcements/YYYY-MM.csv.gz`` with the fields the
classifier reads and the broadcast time that makes it point-in-time. A month
already on disk is skipped, so a cut-short run resumes; the current month is
always fetched again. Never scheduled.

    python -m tools.fetch_announcement_history --root reports_advanced/backtest_ext \\
        --start 2018-06 --end 2026-10
"""

from __future__ import annotations

import argparse
import logging
import time
from datetime import date, datetime, timedelta
from pathlib import Path
from tempfile import TemporaryDirectory

logger = logging.getLogger(__name__)

FIELDS = ("symbol", "sm_isin", "an_dt", "desc", "attchmntText", "seq_id")
PAUSE_SECONDS = 1.0


def months(start: str, end: str) -> list[date]:
    first = datetime.strptime(start, "%Y-%m").date()
    last = datetime.strptime(end, "%Y-%m").date()
    out = []
    while first <= last:
        out.append(first)
        first = (first + timedelta(days=32)).replace(day=1)
    return out


def month_frame(records):
    import pandas as pd

    return pd.DataFrame([{field: record.get(field) for field in FIELDS} for record in records], columns=list(FIELDS))


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    parser.add_argument("--root", required=True)
    parser.add_argument("--start", default="2018-06")
    parser.add_argument("--end", default=date.today().strftime("%Y-%m"))
    args = parser.parse_args(argv)
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")

    from screener.nse_client import NSE

    folder = Path(args.root) / "announcements"
    folder.mkdir(parents=True, exist_ok=True)
    this_month = date.today().replace(day=1)
    with TemporaryDirectory(prefix="announcements_") as scratch, NSE(download_folder=scratch, timeout=120, server=False) as nse:
        for first in months(args.start, args.end):
            path = folder / f"{first:%Y-%m}.csv.gz"
            if path.exists() and first < this_month:
                continue
            last = min((first + timedelta(days=32)).replace(day=1) - timedelta(days=1), date.today())
            for attempt in range(3):
                try:
                    records = nse.announcements(
                        from_date=datetime.combine(first, datetime.min.time()),
                        to_date=datetime.combine(last, datetime.min.time()),
                    )
                    break
                except Exception as exc:  # noqa: BLE001 -- retried, then the month is left for the next run
                    logger.warning("%s: %s (attempt %s)", first, exc, attempt + 1)
                    time.sleep(10 * (attempt + 1))
            else:
                continue
            month_frame(records).to_csv(path, index=False, compression="gzip")
            logger.info("%s: %s announcements", f"{first:%Y-%m}", len(records))
            time.sleep(PAUSE_SECONDS)
    return 0


if __name__ == "__main__":  # pragma: no cover
    raise SystemExit(main())
