# PLAN.md — Phased Implementation Roadmap & Agent Exit Gates

Every phase has **Hard Exit Gates**. Do not begin building widgets on top of an unstable foundation—a phase is complete ONLY when every exit gate passes automatically in headless CI.

---

## Dependency Graph for Parallel Swarm Execution

```
Phase 0 (photon_core + photon_test PNG/Diff)
   ├──▶ Phase 1A (photon_shell: Win32 + Input + DPI + IME)
   ├──▶ Phase 1B (photon_gfx: Vulkan 1.3 + Headless + SDF Shader + Blur)
   ├──▶ Phase 1C (photon_type: Pure-FREAK TTF + Analytic Rasterizer + Atlas)
   └──▶ Phase 1D (photon_layout: SlotMap Arena + BoxConstraints + Flex/Stack/Scroll)
            │
            ▼ (All 1A–1D Gates Pass)
       Phase 2 (photon_scene: DisplayList + Quad Emitter + Hit-Test + Focus + Springs)
            │
            ▼ (Gate 2 Passes)
       Phase 3 (Integration Vertical Slice: Interactive Glassmorphism + Crisp Text @ 120fps)
            │
            ▼ (Gate 3 Passes)
       Phase 4 (photon Core: Signals + Widget Tree + Lifecycle + Theme)
            │
            ▼ (Gate 4 Passes)
       Phase 5 (Core Widget Library + TextField + Virtualized ListView)
            │
            ▼ (Gate 5 Passes)
       Phase 6 (Sub-100ms Hot Reload Host/Guest DLL + DevTools Inspector)
            │
            ▼ (Gate 6 Passes)
       Phase 7 (Optimization, Benchmarks, Showcase App, Wayland/Android Prep)
```

---

## Phase 0: Bedrock Primitives & Verification Harness
**Packages:** `photon_core`, `photon_test` (foundation)

- [x] `photon_core::math`: `Vec2`, `Vec4`, `Size`, `Point`, `Rect`, `EdgeInsets`, `CornerRadii`, `Mat3` (2D affine), `Color` (sRGB ↔ premultiplied RGBA8, hex parsing, lerp).
- [x] `photon_core::arena`: `SlotMap<T>` with 64-bit generational handles (`index: u32`, `gen: u32`), free-list reuse, `get`, `get_mut`, `insert`, `remove`, `contains`.
- [x] `photon_core::bump`: `FrameArena` linear bump allocator with alignment support and $O(1)$ `reset()`.
- [x] `photon_core::bytes`: Safe big-endian `ByteReader` (`read_u8`, `read_u16_be`, `read_i16_be`, `read_u32_be`, `read_i32_be`, `slice`) + UTF-8 decoder/encoder + grapheme cluster boundary iterator (UAX #29 core).
- [x] `photon_core::abi`: Frozen cross-module structs from `docs/08_STRUCT_CONTRACTS_AND_ABI.md` + compile-time/runtime `size_of` & `offset_of` assertion suite.
- [x] `photon_test::png`: Pure-FREAK PNG encoder (CRC32 + Adler32 + Stored/Deflate zlib blocks) and PNG decoder for golden comparisons.
- [x] `photon_test::diff`: Pixel-diff engine outputting `mismatch_pixels`, `mismatch_percent`, `max_channel_delta`, `mismatch_bbox`, sample failures, and visual diff heatmap PNG.

**Gate 0 Exit Criteria:**
- 100% unit tests pass for `SlotMap` (ABA generation safety test), `Rect` intersection/union, `Color` premultiply roundtrip, and `ByteReader` OOB rejection.
- PNG encoder → PNG decoder roundtrip test produces bit-identical RGBA8 buffers on synthetic 256×256 gradient images.

**Gate 0 status: PASSED** on FREAK 0.16.1, LLVM and C backends (`tools/test_all.sh`, `tools/test_all.sh --c`): `photon_core` arena/color/math/bytes/utf8/abi suites and `photon_test` png/decode_fixtures/diff/golden suites.

---

## Phase 1A: Platform Shell (`photon_shell`)
**Spec:** `docs/01_SHELL_AND_PLATFORM.md`

- [ ] Raw `extern C` FFI bindings for `kernel32.dll`, `user32.dll`, `dwmapi.dll`, `imm32.dll`, `shell32.dll`.
- [ ] `PlatformBackend` trait + `Win32Backend` implementation.
- [ ] Per-Monitor DPI v2 (`SetProcessDpiAwarenessContext`), live `WM_DPICHANGED` handling.
- [ ] Window creation: standard framed AND chromeless custom-titlebar mode (`WM_NCCALCSIZE`, `WM_NCHITTEST` resize borders + drag regions, `DwmExtendFrameIntoClientArea` for native drop shadow & Snap Layouts).
- [ ] Dark-mode titlebar (`DWMWA_USE_IMMERSIVE_DARK_MODE`) & window backdrop attribute hooks.
- [ ] Event normalization into flat `ShellEvent` tagged union (MouseMove, MouseDown/Up, Wheel, KeyDown/Up with virtual key + scan code + modifiers, CharInput UTF-32, Focus, Resize, ScaleChanged, CloseRequested).
- [ ] Full Win32 IME integration (`WM_IME_STARTCOMPOSITION`, `WM_IME_COMPOSITION`, `WM_IME_ENDCOMPOSITION`, `ImmSetCandidateWindow` positioning).
- [ ] Clipboard UTF-8 read/write (`CF_UNICODETEXT` ↔ UTF-8) and standard cursor switching (`Arrow`, `Pointer`, `Text`, `ResizeNS/EW/NESW/NWSE`, `Grab`).
- [ ] Idle power mode (`WaitMessage` vs `PeekMessage` toggle) + monotonic high-resolution timer (`QueryPerformanceCounter`).

**Gate 1A Exit Criteria:**
- Opens a chromeless HiDPI window on Windows, drags smoothly, resizes from all 8 edges without flicker, handles minimize (`0x0` client rect) and restore cleanly, prints normalized events, copies/pastes Romanian UTF-8 text (`ăâîșț`) via clipboard.

---

## Phase 1B: Raw Vulkan 1.3 Renderer & SDF Uber-Shader (`photon_gfx`)
**Spec:** `docs/02_GFX_VULKAN_AND_SDF.md`

- [ ] Pure-FREAK dynamic Vulkan loader (`LoadLibraryW("vulkan-1.dll")` + `vkGetInstanceProcAddr` → global/instance/device dispatch tables). Zero C SDK headers.
- [ ] Vulkan 1.3 Instance + Validation Layer (`VK_LAYER_KHRONOS_validation`) debug messenger hook + PhysicalDevice selector + Logical Device with `VK_KHR_dynamic_rendering` and `VK_KHR_synchronization2`.
- [ ] Swapchain management (`B8G8R8A8_UNORM`, FIFO + MAILBOX support, safe resize/recreation on `OUT_OF_DATE` / `SUBOPTIMAL`, skip-frame on `0x0` minimize).
- [ ] Headless Offscreen Render Target (`VK_IMAGE_USAGE_COLOR_ATTACHMENT_BIT | VK_IMAGE_USAGE_TRANSFER_SRC_BIT` + staging readback buffer → RGBA8 pixels).
- [ ] Persistent mapped ring-buffer SSBO for `QuadInstance` arrays (2 frames in flight, timeline semaphores / fences).
- [ ] Instanced SDF Uber-Shader (GLSL 450 → SPIR-V):
  - [ ] Solid rounded rect with independent per-corner radii `(tl, tr, br, bl)` + analytical AA.
  - [ ] Crisp inner/centered borders with independent border color & width.
  - [ ] Linear & radial gradients (2-stop in `QuadInstance` + multi-stop gradient LUT texture).
  - [ ] Analytical Gaussian box shadows (integral approximation via `erf`, zero blur pass required for drop shadows!).
  - [ ] Per-instance rounded clip rect (`clip_rect` + `clip_radius`) evaluated directly in fragment shader.
  - [ ] Textured image quad sampling (RGBA8 textures, nearest/linear, tint).
  - [ ] R8 coverage glyph sampling + RGB subpixel or grayscale alpha compositing.
- [ ] Dual-Kawase Backdrop Blur pass (ping-pong downscale/upscale mip chain for glassmorphism cards).
- [ ] Texture Atlas manager (`TextureId`, dynamic region upload via staging buffer + pipeline barriers).

**Gate 1B Exit Criteria:**
- Headless Vulkan renders 6 golden test scenes to PNG with **0 Vulkan validation errors**:
  1. `01_sdf_rects_and_radii.png` (rounded rects, pills, circles, asymmetric radii)
  2. `02_borders_and_gradients.png` (1px crisp hairlines, thick borders, linear/radial gradients)
  3. `03_analytic_shadows.png` (soft elevation shadows with spread & blur)
  4. `04_rounded_clipping.png` (nested rounded clip overflow tests)
  5. `05_dual_kawase_glass.png` (frosted glassmorphic card over colorful shapes)
  6. `06_stress_10k_quads.png` (10,000 overlapping quads rendered in `< 2.0 ms` GPU time)

---

## Phase 1C: Pure-FREAK Font & Text Engine (`photon_type`)
**Spec:** `docs/03_TYPE_AND_TEXT_ENGINE.md`

- [ ] TrueType (`.ttf`) binary table directory & checksum parser.
- [ ] Table parsers: `head`, `maxp`, `hhea`, `hmtx`, `cmap` (Format 4 BMP + Format 12 Full Unicode), `loca` (short & long), `glyf` (simple + recursive compound glyphs with affine transforms), `kern` (Format 0), `OS/2`, `name`.
- [ ] Quadratic Bézier contour extractor (handling implied on-curve midpoints between consecutive off-curve control points).
- [ ] Analytic Scanline Coverage Rasterizer (signed area accumulation across exact pixel rows, producing crisp anti-aliased `u8` alpha coverage bitmaps at any `font_size_px * scale_factor`).
- [ ] Skyline Bottom-Left Bin-Packing Glyph Atlas (`1024x1024` R8 initial, auto-grow up to `4096x4096` or LRU eviction on overflow).
- [ ] Glyph cache keyed by `(FontId, glyph_id, quantized_size_px, subpixel_bin_x)` (4 quarter-pixel bins for razor-sharp kerning at small sizes).
- [ ] Text shaping & measurement (`measure_text`, `layout_paragraph` with UAX #14 line breaking, ellipsis truncation, max_lines, kerning, bold/italic fallback, missing-glyph tofu box).
- [ ] Text Editing Core (`TextBuffer`, UTF-8 byte ↔ grapheme cluster cursor stepping, word-jump, selection ranges, hit-test `(x, y) → byte_offset`, caret rect calculation, undo/redo stack).

**Gate 1C Exit Criteria:**
- Parses real Inter / JetBrains Mono `.ttf` files in pure FREAK with 0 errors.
- Rasterizes English + Romanian (`Știință, Țară, Întâlnire, Ăsta`) + symbols at 12px, 16px, 24px, 48px into headless PNG golden tests with crisp legibility and accurate kerning (`AV`, `To`, `We`).
- `TextBuffer` passes 50+ unit tests (multi-byte UTF-8 backspace, emoji grapheme clusters, word selection, line wrapping at exact pixel width, IME preedit insertion/cancellation).

---

## Phase 1D: Arena Layout Engine (`photon_layout`)
**Spec:** `docs/04_LAYOUT_ENGINE.md`

- [x] `LayoutTree` backed by `SlotMap<LayoutNode>` with intrusive linked-list children (`parent`, `first_child`, `last_child`, `prev_sibling`, `next_sibling`).
- [x] `BoxConstraints { min_w, max_w, min_h, max_h }` with full sanitization helpers (`tight`, `loose`, `constrain`, `deflate`, `is_tight`).
- [x] **Relayout Boundary** detection (`is_tight || is_root || sized_by_parent`) + depth-sorted dirty boundary queue.
- [x] Layout primitives:
  - [x] `Box` (fixed/min/max width/height, aspect ratio, padding, margin)
  - [x] `Flex` (`Row` / `Column`, `MainAxisAlignment`, `CrossAxisAlignment`, `MainAxisSize`, `gap`, `flex_grow`, `flex_shrink`, baseline alignment)
  - [x] `Stack` & `Positioned` (anchored `top/right/bottom/left` + non-positioned alignment)
  - [x] `Wrap` (multi-line flowing rows/columns with `run_spacing`)
  - [x] `TextLeaf` (bridges `TextMeasurer` trait to resolve height-for-width wrapping under `BoxConstraints`)
  - [x] `ScrollViewport` (passes unbounded constraint along scroll axis, clamps viewport size, tracks `scroll_offset` & `content_size`)
- [x] Deterministic ASCII Tree-Dump serializer (`dump_ascii()`) for agent inspection & snapshot tests.

**Gate 1D Exit Criteria:**
- 60+ layout snapshot tests pass (nested Flex, unbounded scroll inside bounded container, tight vs loose constraints, text reflowing height when width shrinks, `Positioned` inside `Stack`).
- Relayout Boundary proof test: mutating a leaf inside a fixed-size card verifies `layout_count` of the root and sibling subtrees remains `0`.
- Benchmark: 5,000-node tree full layout in `< 1.5 ms`; incremental single-boundary relayout in `< 0.05 ms`.

**Gate 1D status: PASSED** on FREAK 0.16.1, LLVM and C backends: 83 hand-derived `dump_ascii` snapshot assertions, the boundary proof `tests/boundary_test.fk::proof_fixed_card` (root and sibling `layout_count` stay 0), and `bench/layout_bench.fk` (`--opt=3`, 2.1 GHz Xeon): 5,003-node full layout median 0.96–1.02 ms, one-text-edit relayout 2.5 µs, whole-card relayout 9.8 µs. See `packages/photon_layout/README.md`.

---

## Phase 2: Scene, Hit-Testing, Focus & Animation (`photon_scene`)
**Spec:** `docs/05_SCENE_HITTEST_AND_ANIMATION.md`

- [ ] Retained Layer Tree (`TransformLayer`, `ClipRectLayer`, `ClipRRectLayer`, `OpacityLayer`, `BackdropBlurLayer`).
- [ ] Paint Pass traversing `LayoutTree` + `Style` + `TextRun` → emitting flat sorted `Vec<QuadInstance>` + `Vec<BlurCommand>`.
- [ ] Physical pixel snapping for borders & text baselines.
- [ ] Reverse-Paint-Order Hit-Testing (respecting rounded clips, scroll offsets, `Mat3` transforms, and `HitTestBehavior: Opaque | Translucent | Ignore`).
- [ ] Pointer State Machine: `hover_chain` (enter/leave bubbling), `active_capture` (drag survives leaving bounds), double/triple click detection, smooth scroll wheel accumulation.
- [ ] Keyboard Focus Manager: `FocusNode`, `Tab` / `Shift+Tab` traversal, focus scopes/traps (modals), shortcut dispatch.
- [ ] 120fps Animation Engine: Analytical Damped Harmonic Oscillator (`SpringParams { stiffness, damping, mass }`), Cubic Bézier curves (`ease_in_out`, `ease_out_expo`), `AnimationController`, automatic wake-up of frame loop only while active animations exist.

**Gate 2 Exit Criteria:**
- Synthetic `TestDriver` verifies overlapping clipped buttons hit-test accurately (clipped-out region passes through; scrolled item translates hit coordinates properly).
- Spring physics test verifies settling within `epsilon` at target with zero NaN/overshoot bugs across variable `dt` (1ms to 33ms).
- `photon_scene` compiles and passes all tests with zero Win32/Vulkan dependencies.

---

## Phase 3: End-to-End Vertical Slice (The "Alive" Milestone)
**Packages:** All layers integrated (`examples/02_glassmorphism_cards`, `examples/03_text_and_editor`)

- [ ] Wire `photon_shell` → `photon_scene` → `photon_layout` → `photon_type` → `photon_gfx` inside a single `Engine` loop.
- [ ] Build `examples/02_glassmorphism_cards`: chromeless dark-mode window with purple-accented frosted glass cards, crisp SDF shadows, interactive hover springs, and live pure-FREAK rendered text at 120fps.
- [ ] Verify 0% idle CPU when mouse is stationary and animations have settled.
- [ ] Verify smooth live window resizing with zero visual tearing or validation errors.

**Gate 3 Exit Criteria:**
- Window runs rock-solid at 120fps on desktop + identical headless offscreen render passes golden pixel-diff in CI.

---

## Phase 4: Reactivity & Widget Core (`photon`)
**Spec:** `docs/06_UI_REACTIVITY_AND_WIDGETS.md`

- [ ] Arena-backed Reactive Graph: `Signal<T>`, `Derived<T>`, `Effect`, `Memo<T>`, `Batch` (glitch-free topological ordering, automatic dependency tracking & cleanup on node unmount).
- [ ] Widget Mount / Update / Unmount lifecycle bound to `LayoutNode` & `Signal` scopes.
- [ ] Declarative FREAK UI Builder API (clean trailing-block / builder ergonomics, zero parenthesis pyramid).
- [ ] `Theme` & Design Token context inheritance (dark-mode purple-accent default theme + light theme + glassmorphism tokens).
- [ ] Event bubbling & keyboard shortcut bindings.

**Gate 4 Exit Criteria:**
- Reactive graph passes diamond-dependency glitch-free test (`A -> B, A -> C, B+C -> D` recomputes `D` exactly once per write to `A`).
- Mounting/unmounting 1,000 reactive widgets leaves 0 leaked slots in `LayoutTree`, `SignalArena`, and `EffectArena`.

---

## Phase 5: Core Widget Catalog
**Spec:** `docs/06_UI_REACTIVITY_AND_WIDGETS.md §4`

- [ ] **Layout:** `Box`, `Container`, `Row`, `Column`, `Stack`, `Positioned`, `Padding`, `Align`, `Center`, `Spacer`, `Expanded`, `Wrap`, `Divider`.
- [ ] **Visual:** `Text`, `RichText`, `Image` (PNG/RAW), `Icon` (SDF/font glyph), `GlassCard` (backdrop blur + border + noise/tint), `ProgressBar`, `Spinner`.
- [ ] **Interactive:** `Button` (Primary/Secondary/Ghost/Icon), `IconButton`, `Checkbox`, `Switch` (spring toggle), `Radio`, `Slider` (continuous & stepped), `Tooltip`, `ContextMenu`, `Dropdown`, `Modal` / `Dialog` (with focus trap & backdrop scrim), `Tabs`.
- [ ] **Text Input:** `TextField` (single-line, placeholder, password mask, selection, clipboard, undo/redo, Romanian diacritics, Win32 IME candidate window) & `TextArea` (multi-line scrolling).
- [ ] **Scrolling & Data:** `ScrollView` (with custom overlay scrollbar), `ListView` (virtualized 100,000+ rows at 120fps!), `SplitPane` (draggable divider).
- [ ] **Chrome:** `WindowTitleBar` (custom chromeless drag region + minimize/maximize/close buttons wired to `photon_shell`).

**Gate 5 Exit Criteria:**
- Virtualized `ListView` with 100,000 items maintains `< 2.0 ms` frame time during rapid scroll.
- `TextField` passes full synthetic typing, selection, copy/paste, backspace, and IME replay test suite.
- Golden screenshot suite covers all 25+ core widgets in default, hovered, pressed, focused, and disabled states.

---

## Phase 6: Sub-100ms Hot Reload & DevTools
**Spec:** `docs/06_UI_REACTIVITY_AND_WIDGETS.md §5`

- [ ] Define stable C-ABI Host/Guest `HotReloadVTable` (`docs/08_STRUCT_CONTRACTS_AND_ABI.md`).
- [ ] Host Runner watches app `.dll`/`.so`, copies to temp path (avoiding Windows file lock), calls `guest_serialize_state` → `FreeLibrary` → `LoadLibraryW` → `guest_restore_state` → rebuilds UI tree while preserving Vulkan swapchain and `Signal` values.
- [ ] Built-in Toggleable Overlay Inspector (`F12`): hover any widget to highlight bounding box, padding, constraints, relayout boundary status, frame-time graph, and quad count.

**Gate 6 Exit Criteria:**
- Editing a widget's color, padding, or layout structure and rebuilding triggers live UI update in `< 100 ms` total swap time while retaining text typed into a `TextField` and counter `Signal` values.

---

## Phase 7: Polish, Benchmarks & Multi-Platform Readiness
- [ ] Build `examples/05_showcase_dashboard` (full desktop app: chromeless sidebar, glassmorphic media bar, virtualized list, search `TextField`, live charts via SDF quads, theme switcher).
- [ ] Run full performance benchmark suite and verify every metric meets `BIBLE.md §3` targets.
- [ ] Scaffold `photon_shell::wayland` (pure-FREAK Wayland socket wire-protocol client) and `photon_shell::android` (`ANativeActivity` shim) against the proven `PlatformBackend` trait.
