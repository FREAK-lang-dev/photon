# 03 — Pure-FREAK Font & Text Engine (`photon_type`)

> **Layer:** 3 (Typography & Text Editing)  
> **Dependencies:** `photon_core` ONLY (Zero FreeType, Zero HarfBuzz, Zero GPU/OS deps!)  
> **Scope:** TrueType (`.ttf`) binary parser, analytic coverage rasterizer, Skyline glyph atlas, tiered shaping/wrapping, and grapheme-safe text editor core.

---

## 1. Architecture Overview

`photon_type` takes raw `.ttf` font bytes and UTF-8 strings, and outputs:
1. Exact **Text Layout Metrics** (`Size`, line breaks, glyph positions) for `photon_layout`.
2. **CPU-side R8 Glyph Atlas Pixels + Dirty Upload Rects** that `photon_gfx` uploads to its Vulkan `u_glyph_atlas` texture.
3. **Interactive Editing State** (cursor byte offset, selection rects, word boundaries, caret geometry) for `TextField` / `TextArea`.

---

## 2. TrueType (`.ttf`) Binary Parser Specification

All multi-byte values in `.ttf` are **Big-Endian**. Every table read MUST validate bounds against `font_bytes.len()`.

### 2.1 Offset Table & Table Directory
* Offset `0`: `sfntVersion: u32` — MUST be `0x00010000` (TrueType) or `0x74727565` (`'true'`). Reject `'OTTO'` (CFF OTF) with `FontError::UnsupportedCffFormat` in v1.0.
* Offset `4`: `numTables: u16`.
* Offset `12`: Array of `numTables` 16-byte Table Records: `{ tag: [u8; 4], checksum: u32, offset: u32, length: u32 }`.

### 2.2 Required Tables & Exact Fields Extracted

| Table | Purpose | Exact Fields to Parse |
|---|---|---|
| **`head`** | Global metrics | `unitsPerEm: u16` (offset 18), `xMin/yMin/xMax/yMax: i16` (36..43), `indexToLocFormat: i16` (50: `0` = u16*2, `1` = u32) |
| **`maxp`** | Glyph count | `numGlyphs: u16` (offset 4) |
| **`hhea`** | Vertical line metrics | `ascent: i16` (4), `descent: i16` (6), `lineGap: i16` (8), `numberOfHMetrics: u16` (34) |
| **`hmtx`** | Horizontal advance | Array of `numberOfHMetrics` pairs `{ advanceWidth: u16, lsb: i16 }`. Glyphs `>= numberOfHMetrics` reuse the last `advanceWidth` and read their own `lsb: i16`. |
| **`cmap`** | Unicode → `GlyphId` | Scan subtables preferring `(platformID=3, encodingID=10)` or `(0, 4)` (**Format 12** full 32-bit Unicode), falling back to `(3, 1)` or `(0, 3)` (**Format 4** BMP 16-bit). |
| **`loca`** | Glyph byte offsets | `numGlyphs + 1` entries. Length of glyph `i` is `offset[i+1] - offset[i]`. Length `0` means empty glyph (e.g., Space `' '`). |
| **`glyf`** | Contour outlines | Simple glyphs (`numberOfContours >= 0`) AND Compound glyphs (`numberOfContours == -1`, recursive up to max depth 8!). |
| **`kern`** | Pair kerning (optional) | Format 0 subtable: binary search on sorted `(left << 16 | right)` keys for `value: i16` in font units. |
| **`OS/2`** | Typo metrics (optional) | `sTypoAscender`, `sTypoDescender`, `sTypoLineGap`, `usWeightClass` (offset 4). |

### 2.3 `cmap` Lookup Details
* **Format 4 (BMP):** Read `segCount = segCountX2 / 2`. Binary search `endCode[i] >= cp`. If `startCode[i] <= cp`:
  * If `idRangeOffset[i] == 0`: `glyph_id = (cp + idDelta[i]) & 0xFFFF`.
  * Else: index into `glyphIdArray` at byte offset `idRangeOffset_pos + idRangeOffset[i] + 2 * (cp - startCode[i])`; if non-zero, add `idDelta[i]` mod 65536.
* **Format 12 (Full Unicode, required for emoji & extended planes):** Binary search `numGroups` records `{ startCharCode, endCharCode, startGlyphID }`. If in range, `glyph_id = startGlyphID + (cp - startCharCode)`.
* Missing codepoints return `GlyphId(0)` (`.notdef` tofu box).

### 2.4 `glyf` Simple & Compound Outline Extraction
* **Simple Glyph:**
  1. Read `endPtsOfContours[numberOfContours]`. Total points `N = endPtsOfContours[last] + 1`.
  2. Skip `instructionLength` bytecode bytes (we use analytic unhinted coverage, which looks dramatically cleaner on modern DPI displays than legacy TT hinting).
  3. Decode compressed `flags` array (handle `REPEAT_FLAG = 0x08`: next byte is repeat count).
  4. Decode delta-encoded `xCoordinates` (`X_SHORT_VECTOR=0x02`, `X_IS_SAME_OR_POSITIVE=0x10`) and `yCoordinates` (`Y_SHORT_VECTOR=0x04`, `Y_IS_SAME_OR_POSITIVE=0x20`).
  5. **Implied On-Curve Midpoints (CRITICAL):** Within each closed contour:
     * Two consecutive **on-curve** points `(P0, P1)` emit a straight **Line** `P0 → P1`.
     * An on-curve `P0`, off-curve `C`, on-curve `P1` emit a **Quadratic Bézier** `(P0, C, P1)`.
     * Two consecutive **off-curve** points `(C0, C1)` have an **implied on-curve midpoint** `M = (C0 + C1) * 0.5` between them! Emit `(prev_on, C0, M)` and continue from `M`.
     * Handle contour starting with an off-curve point by wrapping to the last point (or midpoint between first and last if both are off-curve).
* **Compound Glyph (`numberOfContours == -1`):**
  * Loop reading `{ flags: u16, sub_glyph_id: u16 }` while `flags & MORE_COMPONENTS (0x0020)` is set.
  * Parse translation `(dx, dy)` (word or byte, signed if `ARGS_ARE_XY_VALUES`) and optional 2×2 transform (`WE_HAVE_A_SCALE`, `WE_HAVE_AN_X_AND_Y_SCALE`, `WE_HAVE_A_TWO_BY_TWO`).
  * Recursively extract `sub_glyph_id` contours, apply affine transform `[a b; c d] * p + [dx; dy]`, and append. **Note:** Romanian diacritics (`ă, â, î, ș, ț`) are frequently encoded as **compound glyphs** in TTF fonts! Compound glyph support is 100% mandatory for Phase 1C.

---

## 3. Analytic Scanline Coverage Rasterizer

Instead of slow supersampling (8×8 MSAA), we implement **exact analytical signed-area scanline coverage** (the gold-standard algorithm used by `stb_truetype` v2, `fontdue`, and `ab_glyph`).

### Algorithm (Exact Steps)
Given a glyph scaled by `scale = font_size_px / units_per_em` + horizontal subpixel shift `subpixel_x ∈ {0.0, 0.25, 0.50, 0.75}`:
1. **Flip Y-Axis:** Font units have `+Y` up; screen pixels have `+Y` down. Transform every point `(x, y) → (x * scale + subpixel_x - x0, -y * scale - y0)` where `(x0, y0)` is the integer top-left pixel bound `floor(min_x), floor(-max_y)`.
2. **Adaptive Quadratic Flattening:** Subdivide every quadratic Bézier `(P0, C, P1)` into line segments until its midpoint flatness error `distance(C, (P0+P1)/2) <= 0.15 px` (typically 2–6 segments per curve using `n = ceil(sqrt(error / 0.15))` and direct De Casteljau evaluation—no recursion!).
3. **Accumulate Signed Trapezoidal Area:** Allocate a `f32` buffer `scanline[(width + 1) * height]` initialized to `0.0`.
   For each directed line segment `(x0, y0) → (x1, y1)`:
   * Skip horizontal segments (`y0 == y1`).
   * Record direction `dir = +1.0` if `y1 > y0` else `-1.0`; swap endpoints so `y0 < y1`.
   * Step through each integer pixel row `row` intersecting `[y0, y1]`:
     * Clip segment to `[row, row + 1]` → sub-segment `(sx0, sy0) → (sx1, sy1)` with `dy = (sy1 - sy0) * dir`.
     * Walk each integer pixel column `col` crossed by `[sx0, sx1]`:
       * Compute exact `x_left`, `x_right` intersection within pixel cell `[col, col + 1]` and vertical height `cell_dy`.
       * Trapezoid area to the right of the edge inside `col` is `area = cell_dy * (1.0 - ((cx0 + cx1) * 0.5 - col))`.
       * Add `area` to `scanline[row * stride + col]`.
       * Add remaining full-pixel height `(cell_dy - area)` to `scanline[row * stride + col + 1]` (or maintain an active prefix-sum delta array `delta[col + 1] += cell_dy` and compute `coverage = prefix_sum + area` in a single sweep!).
4. **Prefix-Sum Sweep & Quantize to `u8`:**
   For each row:
   ```
   acc = 0.0
   for x in 0..width:
       acc += delta[row, x]
       cov = clamp(abs(acc + area_buf[row, x]), 0.0, 1.0) // Non-zero winding rule!
       bitmap[row * width + x] = round(cov * 255.0) as u8
   ```
**Result:** Crisp, artifact-free anti-aliased glyphs indistinguishable from FreeType/CoreText, in ~350 lines of pure FREAK math with zero heap allocations inside the hot loop (uses `FrameArena`).

---

## 4. Skyline Bin-Packing Glyph Atlas

* **Format:** Single-channel `R8_UNORM` CPU mirror buffer (`1024 × 1024` = 1 MB initial; grows to `2048 × 2048` → `4096 × 4096` if full; on 4096 full, flush & evict least-recently-used frame glyphs).
* **Padding:** Add a **1px transparent border** around every packed glyph so bilinear filtering never bleeds neighboring glyphs.
* **Algorithm:** Skyline Bottom-Left heuristic (`Vec<SkylineNode { x: u16, y: u16, width: u16 }>`). Finds lowest Y position where `w + 2` fits; merges adjacent nodes with equal `y`. Runs in $O(K)$ where $K < 200$ skyline segments (~1 microsecond per glyph).
* **Dirty Rect Tracking:** Track `dirty_rect: RectU32` per frame. `photon_gfx` uploads ONLY the dirty sub-region via `vkCmdCopyBufferToImage` before drawing.
* **Cache Key:**
  ```
  GlyphCacheKey:
    font_id: FontId
    glyph_id: u16
    size_tenths_px: u16   // e.g., 16.0px -> 160 (prevents float hash bugs)
    subpixel_bin: u8      // 0..3 representing 0.0, 0.25, 0.50, 0.75 px X-offset (only for size <= 24px)
  ```

---

## 5. Tiered Text Shaping & Paragraph Layout

### Tier 1 & Tier 2 (v1.0 Shipped)
1. **Font Fallback Chain:** `FontSystem` resolves each Unicode codepoint across `[primary_font, fallback_fonts...]`. If a glyph is missing in the primary font (e.g., symbols or extended characters), it falls back cleanly before emitting `.notdef`.
2. **Shaping Pass:** Iterates UTF-8 codepoints, maps `cp → GlyphId`, looks up `advance_width` + `kern(prev_glyph, glyph)`, converts to physical pixels, and records `cluster_byte_index: u32` (essential for cursor hit-testing!).
3. **Line Breaking (UAX #14 Core Rules):**
   * Hard breaks on `\n` (and `\r\n` treated as single break).
   * Soft break opportunities after spaces (`' '`), hyphens (`'-'`), slashes (`'/'`), and CJK ideographs.
   * If a single unbroken word exceeds `max_width_dp`, emergency-break at the last **grapheme cluster boundary** that fits (never split a multi-byte UTF-8 sequence or combining diacritic!).
   * Supports `TextAlign::{ Left, Center, Right }`, `max_lines: Option<u32>`, and `TextOverflow::{ Clip, Ellipsis }` (substitutes `"…"` `U+2026` at end of last visible line).
4. **Baseline & Line Height:**
   * `line_height_dp = font_size_dp * line_height_multiplier` (default `1.35`, or metric `(ascent - descent + lineGap) * scale`).
   * `baseline_y = line_top + ascent_dp + half_leading`.

### Tier 3 Hook (v1.1 Ready)
`ShapedRun` outputs an array of `PositionedGlyph { font_id, glyph_id, x_dp, y_dp, advance_dp, cluster_byte }`. When OpenType `GSUB`/`GPOS` or BiDi reordering is added later, `photon_layout` and `photon_scene` require **zero changes**.

---

## 6. Interactive Text Editing Engine (`TextBuffer`)

`photon_type::editor` provides a pure-FREAK, headless-testable text editing model used by `TextField` and `TextArea`:
* **Storage:** UTF-8 `String` (or Gap Buffer for >64KB documents) + `cursor: usize` (guaranteed valid UTF-8 & grapheme boundary) + `anchor: usize` (selection start; `anchor == cursor` means no selection).
* **Grapheme Safety:** Left/Right arrow and Backspace/Delete step by **UAX #29 Grapheme Clusters** (e.g., base char + combining marks, `\r\n`, ZWJ emoji sequences).
* **Word Navigation (`Ctrl+Left/Right` / Double-Click):** Classifies runs into `{ Alphanumeric, Whitespace, Punctuation }`.
* **Hit-Testing (`point_to_byte_offset(x_dp, y_dp)`):** Finds the line containing `y_dp`, binary searches `PositionedGlyph` midpoints (`glyph.x + glyph.advance * 0.5`) to snap cursor to nearest character edge.
* **Selection Geometry (`selection_rects(range)`):** Returns 1 `Rect` per spanned line for `photon_scene` to render selection highlight quads behind the text.
* **IME Preedit Overlay:** Stores transient `preedit: Option<{ range_start, text, caret_offset }>` rendered with an underline quad without polluting the undo stack until `ImeEvent::Commit` fires.
* **Undo/Redo Stack:** Coalesces consecutive character insertions within 500ms into a single undo transaction; hard-breaks on whitespace, paste, or cursor move.
