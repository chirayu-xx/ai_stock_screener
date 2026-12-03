import tempfile
import unittest
from datetime import date
from unittest import mock

from tools import backfill_backtest_archive


class RunActionsTest(unittest.TestCase):
    def test_a_refused_feed_keeps_the_stored_ledger(self):
        with tempfile.TemporaryDirectory() as root, mock.patch(
            "backtest.corporate_actions.ActionStore.fetch", side_effect=ConnectionError("403: Forbidden"),
        ), self.assertLogs(backfill_backtest_archive.logger, "WARNING"):
            self.assertIsNone(backfill_backtest_archive.run_actions(root, date(2026, 1, 1), date(2026, 12, 3)))


if __name__ == "__main__":
    unittest.main()
