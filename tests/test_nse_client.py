import unittest

from screener import nse_client


class NseHostTests(unittest.TestCase):
    def test_the_client_names_the_new_host_everywhere_it_names_one(self):
        self.assertEqual(nse_client.NSE.base_url, "https://www.nseindia.in/api")
        self.assertIs(nse_client.transport.Transport._setCookies, nse_client._set_cookies)

    def test_no_worker_requests_the_old_host(self):
        # .com only 301s to .in, and its home page refuses a runner (403, 6 Dec 2026).
        from screener import liquidity, market_calendar, quarterly_results, shareholding
        from workers import ipos, market_flows

        urls = [liquidity.NSE_MONTHLY_REPORTS_URL, liquidity.NSE_REPORT_REFERER, market_calendar.NSE_HOLIDAYS_URL,
                market_calendar._NSE_HOME, quarterly_results.INDEX_URL, quarterly_results.REQUEST_HEADERS["Referer"],
                shareholding.INDEX_URL, shareholding.DEALS_URL, ipos.NSE_API, market_flows.FLOWS_URL]
        for url in urls:
            self.assertTrue(url.startswith(nse_client.HOST + "/"), url)


if __name__ == "__main__":
    unittest.main()
