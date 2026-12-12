# Windows — Notes

## Phase 1: shared grid widgets, and a readable footer (2026-12-12)

- **The move.** `FrameThumb`, `PlaceholderThumb`, `ZoomWindow`, the thumbnail cache, the fade helper, the prediction color and the tile, color and selection constants are now in `src/hush/grid_widgets.py`. Helpers that cross modules lost their leading underscore (`thumbnail`, `fade`, `prediction_color`). `LiveStrip` stays in `v2app.py`. The suite passed unchanged (507); `v2app.py` went from 2,729 to 2,411 lines.
- **The footer** is 12 pt bold in a fixed 26 px strip, showing the label and P(ad). The tile's height is now spelled out (`TILE_IMAGE_H + CAPTION_H + TILE_CHROME`), and stays 168 px.
- **The status tag moved onto the image.** The plan put it in the footer beside the text, but measured at 12 pt, "content 95%" plus a tag needs about 175 px and the footer has 142. Only short labels like "ad" fit. Rather than shrink the text, the tag is a dark pill in the image's top-left corner, opposite the selection check at top-right.
- The tag shows wherever a frame is labeled, so in Training Data (and later Review) every labeled frame has it, as every labeled frame had the ✓ before. If it's noise there, Review can turn it off.
- Checked with sandbox screenshots: labeled frames show the tag, the selected frame shows its check, and the footers read at a glance.
- Tests: the tag for labeled and unstored frames, and the footer's font size. 510 tests.
