# photon_test

Phase 0 verification harness for Photon (`docs/07_TESTING_AND_AGENT_VERIFICATION.md` §2–§3).
Pure FREAK 0.16.1, no C dependencies, no dependency on other Photon packages.

* **PNG codec** (`png`, `inflate`, `crc`): encoder per docs/07 §2.1 (RGBA8, stored
  zlib blocks, one IDAT); decoder with full RFC 1951 inflate, all five filters,
  colour types 0/2/3/4/6, bit depths 1/2/4/8/16, PLTE + tRNS, multiple IDATs.
  Adam7 is rejected. Malformed input never panics; you get a typed `PNG_ERR_*`.
* **Diff engine** (`diff`): tolerance + outlier-ratio comparison, bbox, quadrants,
  8 samples, JSON report in the exact docs/07 §3.2 shape, heatmap image.
* **Golden check** (`golden`): `golden_check(name, img, tol)` against
  `golden/<name>.png`.

## API

```freak
use photon_test::{Image, image_new, image_set_rgba, image_get, rgba_pack,
                  png_encode, png_decode, png_write_file, png_read_file, png_error_text, PNG_OK,
                  diff_images, diff_report_json, diff_heatmap, golden_check}

pilot img = image_new(64, 32)              -- RGBA8, straight alpha, rows top-down
image_set_rgba(img, 3, 4, 255, 0, 0, 255)
pilot c = image_get(img, 3, 4)              -- ColorU32: R bits 0..7 ... A 24..31

pilot bytes = png_encode(img)               -- ByteBuffer (empty for 0-size images)
pilot r = png_decode(bytes)                 -- PngResult { error_code, detail, img }
if r.error_code != PNG_OK { say png_error_text(r.error_code) }

pilot d = diff_images(actual, expected, 2)  -- DiffReport; diff_images_ratio(.., 0.0005)
say diff_report_json(d, "my_test", 0, "", "")

test_assert("card renders", golden_check("card_shadow", actual, 2))
```

| Item | Meaning |
|---|---|
| `PNG_ERR_TRUNCATED` / `SIGNATURE` / `CRC` / `ZLIB` / `UNSUPPORTED` / `HEADER` / `TOO_LARGE` / `DATA` / `IO` | decoder errors; `r.detail` holds the `INFLATE_ERR_*` code for `ZLIB` |
| `PNG_MAX_DIM` = 16384, `PNG_MAX_DECODED_BYTES` = 256 MiB | hostile-header caps |
| `DiffReport` | `passed`, `mismatch_pixels`, `near_pixels`, `max_channel_delta`, `q_*`, bbox via `diff_bbox_x/y/w/h`, samples via `diff_sample_*` |
| `golden_check_full(name, img, tol, ratio, vulkan_errors)` | outlier ratio and Vulkan validation count (non-zero fails) |

Size mismatch in a diff is a full-frame FAIL with `"error": "dimension_mismatch"`
and `"expected_dimensions"` added to the JSON.

## Goldens

* Root: `$PHOTON_GOLDEN_DIR`, else `golden/` next to the nearest `BIBLE.md` above the
  working directory (the repo root).
* `PHOTON_UPDATE_GOLDENS=1` is the only way a golden is written.
* On failure: `test_out/<name>_actual.png`, `test_out/<name>_diff.png` (override the
  directory with `$PHOTON_TEST_OUT`) and the JSON report on stdout. Heatmap: black =
  identical, dark red (128,0,0) = within tolerance, magenta (255,0,255) = mismatch.
  A missing or unreadable golden prints a JSON report with `"error"` set.

## Running

```sh
cd packages/photon_test
freak test        # LLVM backend
freak test --c    # C backend
```

Decoder fixtures in `tests/fixtures/` come from an independent stdlib-only Python
encoder: `python3 tools/gen_png_fixtures.py` (from the repo root) regenerates them
deterministically. `PHOTON_UPDATE_GOLDENS=1 freak test` regenerates
`golden/photon_test_selfcheck.png`.

FREAK 0.16.1 traps hit while writing this package: `FREAK_NOTES.md`.
