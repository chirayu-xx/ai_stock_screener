# Cupel reels and posts

From one data file: a 9:16 reel in the launch film's look (17 s, 30 fps, original score) for Instagram, and a 4:5 still card (`template/card/`) for X. Kinds: `filing`, `ipo`, `flows` and `issues`, the hourly IPO card (card only, on both).

```bash
python -m tools.reel_data ipo --date 2026-12-30       # picks a day's story into reels/data/ (needs the R2 keys)
python -m tools.build_reel ipo-2026-12-30            # reels/data/<name>.json -> reels/out/<name>/, a huashu-motion project
npx huashu-motion@0.6.1 sound reels/out/ipo-2026-12-30
npx huashu-motion@0.6.1 render reels/out/ipo-2026-12-30 --blur
```

`tools/reel_voice.py` adds the narration (Kokoro `af_heart`, `requirements-voice.txt`); its lines are rules over the data file.
Edit `template/` and `data/`, never `out/`. Every word on screen comes from the data file: nothing is written by a model at render time (the pick may ask one for a line, checked against the filing: `tools/reel_reading.py`).
No price, price move, opinion or grey market premium goes in one, except what a company listed at against its issue price. A filing's quote must be in the filing, or the build stops. Its last scene is what the news means for the company (`impact`, `tools/reel_filing.py`).
`tools/buffer_post.py` sends the reel (Instagram) and the card (X) to Buffer, with hashtags: published at once when the `REELS_AUTOPOST` repository variable is `true`, else drafts.
`.github/workflows/reels.yml` runs it all: IPOs closing in the morning; every hour from 10:05 to 19:05 the best filing not sent yet, or else an IPO card (`tools/reel_data.py`: `issue_stories`); in the evening the flows and the filings left (`tools/reel_filing.py`: `KINDS`, `SLOTS`). A story sent is marked in R2 (`social/sent/`), which is how the next run knows.
