"""Fill the reel template with one data file: ``python -m tools.build_reel <name>``.

Reads ``reels/data/<name>.json`` and writes ``reels/out/<name>/``, a huashu-motion project ready to
render. A filing's reel shows the filing itself: its first page is fetched from the exchange, cut above
the signature (no private person's name goes in a reel), and the quoted words are found on it. A quote
the page does not carry stops the build.
"""

from __future__ import annotations

import argparse
import json
import shutil
import tempfile
from pathlib import Path
from typing import Any

REELS = Path(__file__).resolve().parent.parent / "reels"
PAGE_DPI = 260


def quoted_words(lines: list[str]) -> str:
    """The quote as one line of the filing's own words, without the quotation marks."""
    return " ".join(lines).strip("“”")


def filing_page(pdf: Path, quote: str, cut_above: str, image: Path) -> dict[str, Any]:
    """Save the first page above ``cut_above`` and return its size and where ``quote`` sits, in points."""
    import pymupdf

    with pymupdf.open(pdf) as document:
        page = document[0]
        cut = page.search_for(cut_above)
        if not cut:
            raise ValueError(f"{cut_above!r} is not on the filing's first page, so its signature cannot be cut off")
        clip = pymupdf.Rect(0, 0, page.rect.width, cut[0].y0 - 2)
        marks = [mark for mark in page.search_for(quote) if mark.y1 <= clip.y1]
        if not marks:
            raise ValueError(f"the filing does not say {quote!r}")
        page.get_pixmap(dpi=PAGE_DPI, clip=clip).save(image)
        return {"size": [clip.width, clip.height], "marks": [[m.x0, m.y0, m.width, m.height] for m in marks]}


def build(name: str, *, root: Path = REELS) -> Path:
    from screener.nse_archive import download

    data = json.loads((root / "data" / f"{name}.json").read_text(encoding="utf-8"))
    project = root / "out" / name
    shutil.copytree(root / "template", project, dirs_exist_ok=True)
    if data["kind"] == "filing":
        with tempfile.TemporaryDirectory() as folder:
            pdf = download(data["source"]["url"], Path(folder))
            data["page"] = filing_page(pdf, quoted_words(data["quote"]), data["source"]["cut_above"], project / "assets" / "page.png")
    script = json.dumps(data, ensure_ascii=False, indent=2).replace("</", "<\\/")
    (project / "data.js").write_text(f"window.REEL = {script};\n", encoding="utf-8")
    return project


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    parser.add_argument("name", help="a file in reels/data, without .json")
    print(build(parser.parse_args().name))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
