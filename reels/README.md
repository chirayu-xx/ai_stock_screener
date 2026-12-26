# Cupel reels

One 9:16 template in the launch film's look, filled from a data file. Two kinds, `filing` and `ipo`: 17 s, 30 fps, original score.

```bash
python -m tools.build_reel filing-stltech            # reels/data/<name>.json -> reels/out/<name>/, a huashu-motion project
npx huashu-motion@0.6.1 sound reels/out/filing-stltech
npx huashu-motion@0.6.1 render reels/out/filing-stltech --blur
```

Edit `template/` and `data/`, never `out/`. Every word on screen comes from the data file: nothing is written by a model at render time.
No price, price move, opinion or grey market premium goes in one. A filing's quote must be in the filing, or the build stops.
`tools/buffer_draft.py` saves a rendered reel in Buffer as a draft, for X and Instagram. It never publishes.
