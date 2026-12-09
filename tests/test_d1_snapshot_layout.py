"""storage/d1/screener_snapshot.sql keeps a real column for everything the grid filters, sorts or shows."""

import re
import sqlite3
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
DDL = (ROOT / "storage/d1/screener_snapshot.sql").read_text()
LIB = ROOT / "dashboard/lib"


def _snapshot_columns() -> set[str]:
    db = sqlite3.connect(":memory:")
    db.execute('CREATE TABLE "screener_history" (market TEXT, symbol TEXT, observed_on TEXT)')
    db.executescript(DDL)
    return {row[1] for row in db.execute("select * from pragma_table_info('screener_snapshot')")}


def _quoted(text: str) -> set[str]:
    return set(re.findall(r'"([a-z0-9_]+)"', text))


class SnapshotLayoutTest(unittest.TestCase):
    def test_fits_d1_column_cap(self):
        self.assertLessEqual(len(_snapshot_columns()), 100)

    def test_grid_fields_and_sorts_are_real_columns(self):
        # Range filters may be keys of "extra": the D1 compiler reads those through
        # json_extract (dashboard/lib/db/table-query.mjs), so a filter needs no column.
        columns = (LIB / "columns.ts").read_text()
        reads = (LIB / "screener-reads.ts").read_text()
        wanted = set().union(
            *(_quoted(block) for block in re.findall(r"fields:\s*\[([^\]]*)\]", columns)),
            _quoted(re.search(r"BASE_FIELDS[^=]*=\s*\[(.*?)\]", columns, re.S).group(1)),
            _quoted(re.search(r"const SORTABLE = new Set\(\[(.*?)\]\)", reads, re.S).group(1)),
        )
        self.assertEqual(wanted - _snapshot_columns(), set())

    def test_other_readers_selects_are_real_columns(self):
        # Every literal select on the snapshot (search, facts, Not rated, stage breaks, movers, Returns)
        # and the "Your score" run read; the stock page and CSV export read `extra` and are not here.
        wanted: set[str] = set()
        for name in ("queries.ts", "screener-reads.ts", "home-data.ts", "returns-data.ts"):
            text = (LIB / name).read_text()
            selects = re.findall(r'screener_snapshot(?:_visible)?"\)\s*\.select\(\s*"([^"]*)', text)
            selects += re.findall(r"\.select\(`(symbol, industry[^`]*)", text)  # company facts: from(table)
            for select in selects:
                wanted |= {field.strip() for field in re.sub(r"\$\{.*", "", select).split(",") if field.strip() != "*"}
        score = (LIB / "custom-score.mjs").read_text()
        wanted |= set(re.findall(r'column:\s*"([a-z0-9_]+)"', score))
        wanted |= _quoted(re.search(r"export const RUN_COLUMNS = \[(.*?)\];", score, re.S).group(1))
        self.assertGreater(len(wanted), 20)
        self.assertEqual(wanted - _snapshot_columns(), set())

    def test_default_sort_is_indexed(self):
        self.assertIn('("market", "run_date", "market_cap" DESC)', DDL)


if __name__ == "__main__":
    unittest.main()
