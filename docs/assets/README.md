<div align="center">

# 📁 Documentation Assets

**Shared documentation assets for the Digital-Mailroom monorepo.**

</div>

---

## Contents

Images, diagrams, and other assets used in documentation.

| Asset | Used by | Notes |
| --- | --- | --- |
| `mailroom-pipeline.svg` | nothing now | Earlier overview; the current diagram is in `../wiki/Architecture.md` |
| `mailroom-processing-banner.svg` / `-dark.svg` | nothing now | Early concept sketch; its stages do not match the pipeline |
| `readme/hero.svg` | README | Title banner: a document going into its folder. Still image, lettering drawn as outlines |
| `readme/constellation.svg` | nothing now | Animated package data-flow map |
| `readme/stats.svg` | nothing now | "By the numbers" strip, regenerate with `make_stats_svg.py` |
| `readme/terminal.svg` | nothing now | Typing quickstart terminal, regenerate with `make_terminal_svg.py` |
| `readme/sorting-floor.gif` | nothing now | Pixel-art sorting loop, regenerate with `uv run --frozen python docs/assets/readme/make_sorting_gif.py` |

Keep the numbers in `make_stats_svg.py` in step with `AGENTS.md`
(package count, dataset rows, roster size) when they change.

## Usage

Assets are referenced by documentation files in `docs/`.

## Related Files

- `../` — Documentation root
- `../reports/` — Evaluation reports
- `../wiki/` — GitHub wiki pages
