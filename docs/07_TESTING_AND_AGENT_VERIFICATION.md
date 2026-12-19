# 07 — Headless Testing, Golden Pixel-Diffs & Agent Verification (`photon_test`)

> **Layer:** Cross-Cutting Verification Suite  
> **Core Principle:** AI agents do NOT have eyes—so every pixel, layout rect, text glyph, and pointer event MUST be deterministically assertable from CLI output and JSON diagnostics.

---

## 1. The 5-Tier Automated Verification Pyramid

| Tier | What It Tests | Speed | Requires GPU? | Failure Output Format |
|---|---|---|---|---|
| **T1: ABI & Math** | `size_of`/`offset_of`, `SlotMap` ABA safety, `Color`, UTF-8, `ByteReader` | `< 50 ms` | No | Exact field offset mismatch |
| **T2: Pure Font & Layout** | TTF parsing, coverage checksums, `TextBuffer`, ASCII layout snapshots | `< 150 ms` | No | Unified text diff of `dump_ascii()` |
| **T3: Synthetic Interaction** | `TestDriver` event replay (hover, drag, scroll, typing, Tab focus, springs) | `< 100 ms` | No | Expected vs actual `NodeId`, focus, text, quad dump |
| **T4: Headless Vulkan Golden** | Offscreen Vulkan render → PNG → pixel-diff vs `golden/*.png` + Validation | `< 1.5 s` | Yes (or Lavapipe/SwiftShader!) | JSON bbox + sample RGBA + diff heatmap PNG |
| **T5: Perf & Leak Gates** | 10k quads @ 120fps, 100k `ListView`, 1k mount/unmount zero slot leaks | `< 3.0 s` | Yes | Timing table + slot leak count |

> **CI Without a Physical GPU:** Because `photon_gfx` uses standard Vulkan 1.3 Dynamic Rendering, headless golden tests run identically on Mesa **Lavapipe** (CPU Vulkan software driver on Linux/Windows) or physical AMD/NVIDIA/Intel GPUs!

---

## 2. Pure-FREAK PNG Codec (`photon_test::png`)

To keep zero external C dependencies (`libpng` / `stb_image_write`), `photon_test` includes a compact (~450 lines) pure-FREAK PNG encoder and decoder:

### 2.1 Minimal Compliant PNG Encoder (RGBA8, Uncompressed Zlib Stored Blocks)
For golden snapshots and diff heatmaps, valid PNGs do **NOT** require LZ77 Huffman compression—RFC 1950/1951 **Uncompressed Stored Blocks (`BTYPE=00`)** are 100% valid PNG files readable by every image viewer, browser, and decoder on Earth, and encode in `< 0.5 ms`!
1. Write 8-byte PNG signature: `89 50 4E 47 0D 0A 1A 0A`.
2. Write **`IHDR`** chunk (13 bytes big-endian): `width: u32`, `height: u32`, `bit_depth = 8`, `color_type = 6 (RGBA)`, `compression = 0`, `filter = 0`, `interlace = 0`, followed by IEEE 802.3 **CRC32**.
3. Prepare filtered scanlines: prepend `0x00` (Filter Type None) before each row of `width * 4` bytes.
4. Wrap scanlines in a Zlib stream:
   * 2-byte Zlib header: `0x78 0x01` (DEFLATE, 32K window, no dict, fastest).
   * Split raw scanline bytes into chunks of max `65,535` bytes:
     * 1 byte: `0x01` if final block else `0x00`.
     * 2 bytes LE: `len: u16`.
     * 2 bytes LE: `!len: u16` (one's complement).
     * `len` raw bytes.
   * 4-byte **Adler-32** checksum (big-endian) over the uncompressed scanline payload.
5. Write **`IDAT`** chunk containing the Zlib stream + CRC32.
6. Write **`IEND`** chunk (0 bytes data + CRC32 `AE 42 60 82`).

### 2.2 PNG Decoder (For Loading Reference Goldens & `Image` Widget)
Implements full RFC 1951 DEFLATE decompression (Stored + Fixed Huffman + Dynamic Huffman) and all 5 PNG scanline unfilters (`None`, `Sub`, `Up`, `Average`, `Paeth`). Supports color types `0` (Gray), `2` (RGB), `3` (Indexed PLTE), `4` (Gray+Alpha), `6` (RGBA), normalizing output to contiguous `RGBA8`.

---

## 3. Golden Pixel-Diff Engine (`photon_test::diff`)

When comparing `actual_rgba` against `golden/<test_name>.png`:

### 3.1 Per-Pixel Tolerance Rules
Different GPU vendors/drivers can differ by `±1` LSB on fragment shader rounding or texture interpolation:
* **Channel Tolerance (`max_channel_tol`):** Default `2` (out of 255) for anti-aliased SDF / Kawase blur tests; `0` (bit-exact) for solid fills and CPU rasterizer checksums.
* **Allowed Outlier Ratio:** Default `0.0%` (strict) or `0.05%` on cross-GPU CI if explicitly configured per test.

### 3.2 Agent-Readable JSON Diagnostic Output
Whenever a golden test fails, `photon_test` MUST write:
1. `test_out/<name>_actual.png`
2. `test_out/<name>_diff.png` (black = matching pixels; bright magenta `(255, 0, 255)` = mismatched pixels; dark red = within tolerance)
3. **Structured JSON on stdout** so an AI agent immediately knows *where* and *how* the render broke:
```json
{
  "status": "FAIL",
  "test_name": "05_dual_kawase_glass",
  "dimensions": [800, 600],
  "total_pixels": 480000,
  "mismatch_pixels": 1240,
  "mismatch_percent": 0.258,
  "max_channel_delta": 182,
  "mismatch_bbox": { "x": 160, "y": 120, "w": 480, "h": 14 },
  "quadrant_breakdown": { "top_left": 620, "top_right": 620, "bottom_left": 0, "bottom_right": 0 },
  "sample_failures": [
    { "x": 164, "y": 121, "expected": [42, 38, 68, 255], "actual": [11, 11, 16, 255], "delta": [31, 27, 52, 0] }
  ],
  "vulkan_validation_errors": 0,
  "artifacts": {
    "actual": "test_out/05_dual_kawase_glass_actual.png",
    "diff": "test_out/05_dual_kawase_glass_diff.png"
  }
}
```

### 3.3 Updating Goldens Safely
Running with `PHOTON_UPDATE_GOLDENS=1` overwrites `golden/<test_name>.png` ONLY when explicitly requested by a human or during initial Phase 1B golden creation—never silently in default CI runs.

---

## 4. Synthetic Input Replay Harness (`TestDriver`)

`TestDriver` instantiates a headless `Engine` (`HeadlessTarget` + `MockShellBackend`) so agents can script complex user interactions deterministically in milliseconds:

```freak
// Example synthetic interaction test
pilot driver = TestDriver::new(800, 600, /*scale=*/ 1.0)
driver.mount(build_my_app)
driver.step_frame()

// 1. Find button by test_id & verify layout
pilot btn = driver.find_by_test_id("increment_btn").unwrap()
assert_eq(driver.text_of("counter_label"), "Clicks: 0")

// 2. Simulate pointer hover + click
driver.pointer_move_to_center(btn)
driver.step_frame()
assert(driver.is_hovered(btn))

driver.click(btn)
driver.step_frame()
assert_eq(driver.text_of("counter_label"), "Clicks: 1")

// 3. Simulate typing Romanian UTF-8 into a TextField
pilot input = driver.find_by_test_id("search_input").unwrap()
driver.click(input)
driver.type_text("Știință")
driver.key_press(KeyCode::Backspace, Modifiers::NONE)
driver.step_frame()
assert_eq(driver.text_of("search_input"), "Științ")

// 4. Advance animations deterministically (no wall-clock flakiness!)
driver.advance_time_ms(250) // Runs 30 ticks at 8.33ms each
assert_eq(driver.active_animation_count(), 0) // Verifies spring settled to 0% idle!

// 5. Render headless frame & assert against golden PNG
driver.assert_golden("counter_and_search_after_input")
```

---

## 5. Vulkan Validation CI Gate

* During ALL `photon_test` GPU runs, `photon_gfx` MUST enable `VK_LAYER_KHRONOS_validation` + `VK_EXT_debug_utils` messenger.
* The debug messenger callback increments atomic counters: `validation_error_count` and `validation_warning_count`, and records full messages into a thread-safe log vector.
* At the end of every GPU test, `assert_eq(gfx.validation_error_count(), 0)` and `assert_eq(gfx.validation_warning_count(), 0)` run unconditionally.
* Any synchronization hazard (`SYNC-HAZARD-WRITE-AFTER-READ`), unfreed Vulkan handle on device destroy, or layout mismatch **immediately fails the test**.

---

## 6. Fuzzing & Edge-Case Matrix (Mandatory Regression Tests)

Every package MUST pass these torture tests:
1. **`photon_type` Fuzzing:** Feed truncated files (0 bytes, 12 bytes, random bytes), malformed `loca` offsets pointing past EOF, cyclic compound glyphs (A references B references A — must abort at recursion depth 8 with `FontError::CompoundCycle`), and 0-size font requests (`0.0 px`). Zero panics allowed!
2. **`photon_layout` Torture:** Deeply nested 100-level `Column`s, `0x0` window resize, `INFINITY` constraints inside `Flex`, `NaN` input padding (sanitized to `0.0`), removing a node while it is in `dirty_boundaries`, and accessing a destroyed `NodeId` (must safely return `nobody`).
3. **`photon_scene` Torture:** Overlapping rounded clips with negative scroll offsets, clicking while a widget is mid-spring-animation, destroying the `captured_node` or `focused_node` mid-drag (must cleanly release capture/focus without stale handle crash).
4. **`photon` Leak Check:** Mount a complex reactive subtree (50 widgets, 20 signals, 30 effects, 5 animations), trigger 100 mutations, then unmount. Assert `layout_tree.live_count()`, `signal_arena.live_count()`, `effect_arena.live_count()`, and `anim_arena.live_count()` all return to exact pre-mount baselines!
