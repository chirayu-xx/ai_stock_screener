"""Measure the growth filings reader against filings whose facts are known.

    python -m tools.growth_filings_trial fetch --out texts.json    # the sheet's filings, from NSE's archive (a GitHub run: it refuses a home line)

Nothing is stored.
"""

from __future__ import annotations

import argparse
import json
import re
import sys
import time
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from tempfile import TemporaryDirectory

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

SHEET = Path("tests/fixtures/growth_filings/sheet.json")


def raw_text(url: str) -> dict:
    """A filing as it stands: a form's XML whole, a PDF's text a page at a time."""
    import pymupdf

    from screener.nse_archive import download

    time.sleep(0.5)
    try:
        with TemporaryDirectory() as folder:
            path = download(url, Path(folder))
            if path.suffix.lower() == ".xml":
                return {"url": url, "xml": path.read_text(encoding="utf-8", errors="replace")}
            with pymupdf.open(path) as document:
                pages = [] if document.needs_pass else [re.sub(r"[ \t]+", " ", document[n].get_text("text")) for n in range(min(len(document), 15))]
                return {"url": url, "pages": pages, "length": len(document)}
    except Exception as exc:  # noqa: BLE001 -- one missing filing is printed as such
        return {"url": url, "error": str(exc)[:200]}


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    parser.add_argument("do", choices=("fetch",))
    parser.add_argument("--out", type=Path, required=True)
    args = parser.parse_args(argv)
    sheet = json.loads(SHEET.read_text())
    with ThreadPoolExecutor(4) as pool:
        texts = list(pool.map(raw_text, [filing["url"] for filing in sheet]))
    args.out.write_text(json.dumps(texts, ensure_ascii=False))
    print(f"{len(texts)} filings, {sum('error' in one for one in texts)} not fetched")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
