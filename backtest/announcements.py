"""NSE announcements as the backtest sees them: classified, keyed by security, timed.

Read from ``{root}/announcements/*.csv.gz`` (``tools.fetch_announcement_history``)
and classified by ``screener.announcements.classify``, the function the live run
stores with, so the study tests the rule production would use. A record is known
from its broadcast time (``an_dt``, India time), and ``announcement_signal`` reads
only records broadcast before the moment it is asked about.

Keyed by ``Security_ID`` through the security master: the record's own ISIN,
else the symbol on the day it was broadcast. A record neither places is dropped
and counted.
"""

from __future__ import annotations

import logging
from pathlib import Path

import pandas as pd

from screener.announcements import classify, events_frame

from .security_master import SecurityMaster

logger = logging.getLogger(__name__)

IST = "Asia/Kolkata"
#: The NSE close: a signal formed at a month-end close knows what was broadcast before it.
CLOSE = pd.Timedelta(hours=15, minutes=30)


def security_ids(records: pd.DataFrame, master: SecurityMaster) -> pd.Series:
    """Each record's Security_ID: by its ISIN (or the ISIN's core), else by its symbol on its day."""
    found = []
    for isin, symbol, day in zip(records["sm_isin"].fillna(""), records["symbol"].fillna(""), records["day"], strict=True):
        security = (master.security_id_for_isin(isin) or master.security_id_for_isin_core(isin)) if isin else None
        if security is None and symbol and day:
            security = master.resolve_symbol(symbol, day)
        found.append(security)
    return pd.Series(found, index=records.index, dtype=object)


def load_events(root: Path | str, master: SecurityMaster) -> pd.DataFrame:
    """Directional announcement events keyed by Security_ID, in ``events_frame``'s shape."""
    files = sorted((Path(root) / "announcements").glob("*.csv.gz"))
    if not files:
        raise FileNotFoundError(f"no announcement history under {root}; run tools.fetch_announcement_history")
    records = pd.concat((pd.read_csv(path, dtype=str) for path in files), ignore_index=True)
    records = records.drop_duplicates(subset=["seq_id"]).reset_index(drop=True)
    stamp = pd.to_datetime(records["an_dt"], format="%d-%b-%Y %H:%M:%S", errors="coerce")
    records["announced_at"] = stamp.dt.tz_localize(IST)
    records["day"] = stamp.dt.date.astype(str)
    readings = [classify(record) for record in records[["desc", "attchmntText"]].fillna("").to_dict("records")]
    records["category"] = [reading.category for reading in readings]
    records["direction"] = [reading.direction for reading in readings]
    records["weight"] = [reading.weight for reading in readings]
    records["amount_cr"] = [reading.amount_cr for reading in readings]
    directional = records[records["direction"].ne(0) & records["announced_at"].notna()].copy()
    directional["symbol"] = security_ids(directional, master)
    unplaced = int(directional["symbol"].isna().sum())
    logger.info(
        "Announcements: %d records, %d directional, %d placed on no security",
        len(records), len(directional), unplaced,
    )
    return events_frame(directional.dropna(subset=["symbol"]).to_dict("records"))


def signal_moment(signal_date) -> pd.Timestamp:
    """The signal day's close in India time: what a month-end signal could have read."""
    return (pd.Timestamp(signal_date).normalize() + CLOSE).tz_localize(IST)
