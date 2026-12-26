# Cupel reels and posts

From one data file: a 9:16 reel in the launch film's look (17 s, 30 fps, original score) for Instagram, and a 4:5 still card (`template/card/`) for X. Kinds: `filing`, `ipo`, and `flows` (card only, on both).

```bash
python -m tools.reel_data ipo --date 2026-12-30       # picks a day's story into reels/data/ (needs the R2 keys)
python -m tools.build_reel filing-stltech            # reels/data/<name>.json -> reels/out/<name>/, a huashu-motion project
npx huashu-motion@0.6.1 sound reels/out/filing-stltech
npx huashu-motion@0.6.1 render reels/out/filing-stltech --blur
```

Edit `template/` and `data/`, never `out/`. Every word on screen comes from the data file: nothing is written by a model at render time.
No price, price move, opinion or grey market premium goes in one. A filing's quote must be in the filing, or the build stops.
`tools/buffer_draft.py` saves the reel (Instagram) and the card (X) in Buffer as drafts, with hashtags. It never publishes.
A filing is still chosen by hand; `.github/workflows/reels.yml` runs the other two.
