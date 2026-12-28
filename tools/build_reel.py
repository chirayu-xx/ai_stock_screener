"""Fill the reel template with one data file: ``python -m tools.build_reel <name>``.

Reads ``reels/data/<name>.json`` and writes ``reels/out/<name>/``, a huashu-motion project ready to
render. A filing's reel shows the filing itself: the page is fetched from the exchange, cut above the
signature (no private person's name goes in a reel), and the quoted words are found on it. A quote the
page does not carry stops the build.
"""

from __future__ import annotations

import argparse
import json
import shutil
import tempfile
from pathlib import Path
from typing import Any

from tools.reel_filing import find_words, page_window, quoted_words

REELS = Path(__file__).resolve().parent.parent / "reels"
PAGE_DPI = 260
#: The R2 object that says a story was sent (tools/buffer_post.py writes it), so the next run picks another.
SENT = "social/sent/{}.json"


def filing_page(pdf: Path, number: int, quote: str, image: Path) -> dict[str, Any]:
    """Save the part of the page around ``quote`` and return its size and the quote's lines on it, in points."""
    import pymupdf

    with pymupdf.open(pdf) as document:
        page = document[number]
        words = page.get_text("words")
        quoted = find_words(words, quote)
        if not quoted:
            raise ValueError(f"the filing does not say {quote!r}")
        clip = pymupdf.Rect(page_window(words, quoted, page.rect.width, page.rect.height))
        lines: list[pymupdf.Rect] = []
        for at in quoted:
            box = pymupdf.Rect(words[at][:4])
            if lines and abs(lines[-1].y0 - box.y0) < box.height / 2:
                lines[-1] |= box
            else:
                lines.append(box)
        page.get_pixmap(dpi=PAGE_DPI, clip=clip).save(image)
        return {"size": [clip.width, clip.height], "marks": [[m.x0, m.y0 - clip.y0, m.width, m.height] for m in lines]}


def build(name: str, *, root: Path = REELS) -> Path:
    from screener.nse_archive import download

    data = json.loads((root / "data" / f"{name}.json").read_text(encoding="utf-8"))
    project = root / "out" / name
    shutil.copytree(root / "template", project, dirs_exist_ok=True)
    if data["kind"] == "filing":
        with tempfile.TemporaryDirectory() as folder:
            pdf = download(data["source"]["url"], Path(folder))
            data["page"] = filing_page(pdf, data["source"]["page"], quoted_words(data["quote"]), project / "assets" / "page.png")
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
