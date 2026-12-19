# PHOTON MASTER BIBLE (v1.0)
> **Project:** Photon — Native, Zero-GC, GPU-First Cross-Platform UI Framework in Pure FREAK  
> **Architectural Lineage:** Flutter (Single-Pass Box Constraints, Own Every Pixel, Relayout Boundaries) × Zed GPUI (Instanced SDF Uber-Shader, Flat Arena Tree) × Fine-Grained Signals (Zero Full-Tree Diffing)  
> **Primary Target:** Desktop-First (Windows 10/11 via Raw Win32 + Vulkan 1.3), Architected for Linux (Wayland) & Android (NDK)  
> **FREAK Ecosystem Role:** Native GPU-first cross-platform UI engine (alongside **Cockpit** for native OS desktop chrome and **Kamishibai** for KAZE web).  
> **Document Role:** Canonical Source of Truth. If any code, PR, or agent plan contradicts this document, this document wins until explicitly amended.

---

## 1. Architectural Manifesto & Non-Negotiable Principles

Photon does **not** wrap native OS widgets (WinUI 3, WPF, AppKit, GTK, Android Views). Wrapping native widgets produces lowest-common-denominator APIs, inconsistent styling, broken custom animations, and $O(N_{\text{platforms}} \times N_{\text{widgets}})$ maintenance debt.

Instead, Photon adopts the **Own Every Pixel** model:
1. **Minimal Bedrock ABI:** The OS provides *only* a native window handle, raw input events (mouse, keyboard, touch, IME, clipboard, DPI), and a GPU swapchain surface. Everything above raw OS syscalls and the Vulkan 1.3 driver loader is **100% Pure FREAK**—no Skia, no HarfBuzz, no FreeType, no SDL, no GLFW, no Yoga, no C++ runtime, no Garbage Collector.
2. **Zero-GC, Borrow-Checker-Native Memory Model:** Classic Flutter's 3-tree OOP architecture (immutable Widgets → mutable Elements → RenderObjects with bidirectional raw pointers and heap closures) fights strict ownership and borrow checkers. Photon stores all UI nodes, layout state, reactive signals, and scene layers in **flat contiguous Arenas (`SlotMap<T>`)** indexed by 64-bit generational handles (`NodeId = { index: u32, gen: u32 }`). No parent/child references, no cyclic pointers, no `Rc<RefCell<T>>` soup, and superior L1/L2 cache locality.
3. **Single-Pass $O(N)$ Layout + Relayout Boundaries:** Steal Flutter's `BoxConstraints` protocol verbatim: *Constraints go down. Sizes go up. Parent sets position.* Every layout pass is linear time with zero CSS-style multi-pass backtracking. Nodes with tight/fixed constraints act as **Relayout Boundaries**, halting dirty-tree propagation so mutating a counter or text field never re-lays out the entire application.
4. **Fine-Grained Reactive Signals:** Mutations do not trigger full-subtree virtual DOM / Widget diffing. UI properties subscribe directly to arena-owned `Signal<T>` cells. Writing to a signal marks only the dependent `NodeId` flags (`DIRTY_LAYOUT`, `DIRTY_PAINT`, or `DIRTY_COMPOSITE`). A hover color change skips layout completely and only patches the `QuadInstance` vertex color or re-runs paint for that node.
5. **Instanced SDF GPU Rendering:** 98% of modern UI surfaces are rounded rectangles, borders, gradients, soft box shadows, clipped images, blurred backdrops, and alpha-masked text glyphs. Instead of CPU path tessellation or Skia's millions of lines of C++, Photon submits flat arrays of 128-byte aligned `QuadInstance` structs rendered via an instanced **Signed Distance Field (SDF) Uber-Shader** over Vulkan 1.3 Dynamic Rendering, paired with a **Dual-Kawase Backdrop Blur** pass for native 120fps glassmorphism.
6. **Headless-First Agent Verifiability:** Every single layer must be testable without a human looking at a screen. `photon_layout` dumps deterministic ASCII trees; `photon_scene` dumps exact `QuadInstance` arrays; `photon_gfx` renders to an offscreen headless Vulkan image and runs automated pixel-diff golden tests with pure-FREAK PNG output.
7. **Sub-100ms Hot Reload:** Because FREAK compiles fast, the engine separates the **Host Runner** (window, Vulkan device, swapchain, signal/state store) from the **Guest App DLL** (widget builders, themes, callbacks). Recompiling the Guest reloads UI structure live while preserving window geometry and `Signal` state.

---

## 2. The 6-Layer Strict Dependency Stack

Dependencies flow **strictly downward**. Cyclic dependencies between packages are a fatal build error.

```
┌─────────────────────────────────────────────────────────────────────────┐
│  LAYER 6: photon         Declarative Widgets, Signals, Theme, HotReload │
├─────────────────────────────────────────────────────────────────────────┤
│  LAYER 5: photon_scene   Display List, Layers, Hit-Testing, Animations  │
├─────────────────────────────────────────────────────────────────────────┤
│  LAYER 4: photon_layout  Arena Tree, BoxConstraints, RelayoutBounds     │
├─────────────────────────────────────────────────────────────────────────┤
│  LAYER 3: photon_type    Pure-FREAK TTF Parser, Rasterizer, Atlas, Edit │
├─────────────────────────────────────────────────────────────────────────┤
│  LAYER 2: photon_gfx     Raw Vulkan 1.3 Loader, SDF Shader, Blur, PNG   │
├─────────────────────────────────────────────────────────────────────────┤
│  LAYER 1: photon_shell   Raw Win32 / Wayland / Android FFI & Event Pump │
└─────────────────────────────────────────────────────────────────────────┘
│  SHARED:  photon_core    Math (Vec2, Rect, Mat3, Color), SlotMap, UTF-8 │
└─────────────────────────────────────────────────────────────────────────┘
```

### Strict Package Dependency Matrix

| Package | Allowed Internal Dependencies | Allowed External FFI / Syscalls |
|---|---|---|
| `photon_core` | *(none)* | None (pure FREAK stdlib only) |
| `photon_shell` | `photon_core` | Windows: `user32.dll`, `kernel32.dll`, `dwmapi.dll`, `imm32.dll`, `shell32.dll` |
| `photon_gfx` | `photon_core`, `photon_shell` (surface handle only) | Windows: `vulkan-1.dll` (`vkGetInstanceProcAddr`) |
| `photon_type` | `photon_core` | None (pure binary parsing & math; uploads atlas via `photon_gfx` callback/buffer) |
| `photon_layout` | `photon_core`, `photon_type` (text measurement trait only) | None |
| `photon_scene` | `photon_core`, `photon_layout`, `photon_type` | None (emits pure data `RenderFrame` consumed by `photon_gfx`) |
| `photon` | `photon_core`, `photon_shell`, `photon_gfx`, `photon_type`, `photon_layout`, `photon_scene` | `kernel32.dll` (`LoadLibraryW` / `GetProcAddress` for Hot Reload host) |
| `photon_test` | All layers | Headless Vulkan + Filesystem I/O for golden PNGs |

> **Architectural Invariant:** `photon_type`, `photon_layout`, and `photon_scene` MUST NEVER import Vulkan or Win32 headers/FFI. They operate strictly on plain FREAK structs and traits so they compile and run unit tests in <50ms in pure headless CPU mode.

---

## 3. Frame Pipeline & Performance Budgets

Photon targets **120 FPS (8.33 ms frame budget)** on mid-range desktop GPUs (e.g., Radeon RX 6650 XT / RTX 3060) and **60 FPS (16.67 ms)** on integrated GPUs at 4K HiDPI.

### The 8-Stage Frame Loop (`Engine::tick`)

```
[1. Poll OS Events]       photon_shell drains Win32 message queue -> Vec<ShellEvent>
         │
         ▼
[2. Hit-Test & Dispatch]  photon_scene maps pointer/key/IME events -> Focused/Hovered NodeId
         │                Invokes user callbacks -> mutates Signal<T> values
         ▼
[3. Animation Tick]       Advance active Spring / Tween animations by monotonic dt (clamped <= 33ms)
         │                Writes updated animated values to Signal<T> / Layer transforms
         ▼
[4. Signal Flush]         Topological flush of dirty Derived<T> & Effect nodes
         │                Marks affected NodeIds with DIRTY_LAYOUT | DIRTY_PAINT | DIRTY_COMPOSITE
         ▼
[5. Incremental Layout]   photon_layout visits ONLY dirty Relayout Boundaries (top-down by depth)
         │                Runs Constraints -> Size -> Offset; clears DIRTY_LAYOUT
         ▼
[6. Scene Paint]          photon_scene traverses dirty Paint Boundaries, rebuilds DrawCmd / QuadInstance
         │                Uploads newly rasterized glyphs from photon_type atlas if dirty
         ▼
[7. GPU Record & Submit]  photon_gfx uploads instance SSBO (mapped persistently), runs:
         │                  Pass A: Backdrop Dual-Kawase Blur (only if glass layers present)
         │                  Pass B: Main Instanced SDF Uber-Shader Pass (Dynamic Rendering)
         │                Submits to Vulkan Graphics Queue + vkQueuePresentKHR
         ▼
[8. Sleep / VSync Wait]   If no animations active and no dirty flags: block on WaitMessage() (0% idle CPU!)
```

### Hard Performance & Memory Budgets

| Metric | Target Budget | Hard Failure Ceiling |
|---|---|---|
| Idle CPU usage (static UI, no animations) | `0.0%` (blocking OS event wait) | `> 0.5%` |
| Cold startup to first painted frame | `< 45 ms` | `> 120 ms` |
| Incremental layout (single text/counter update) | `< 0.05 ms` | `> 0.25 ms` |
| Full layout of 2,000 visible widgets | `< 0.8 ms` | `> 2.0 ms` |
| Scene build + GPU submit (10,000 SDF quads) | `< 1.2 ms` | `> 3.5 ms` |
| Glyph rasterization (single 32px glyph, cold) | `< 0.15 ms` | `> 0.5 ms` |
| Hot-reload DLL swap (excluding compiler time) | `< 15 ms` | `> 50 ms` |
| Base engine RAM footprint (empty window + 1 font) | `< 24 MB` | `> 48 MB` |
| Vulkan Validation Layer errors/warnings | **0** | **Any > 0 fails CI** |

---

## 4. Coordinate Systems, Units, and Color Space

Ambiguity in coordinate systems causes 50% of all graphics bugs. Every module strictly enforces these rules:

1. **Logical Pixels (`dp` / `f32`):** All `photon_layout`, `photon_scene`, and `photon` coordinates use **logical pixels** with origin `(0.0, 0.0)` at the **top-left** of the window client area, `+X` pointing right, `+Y` pointing down.
2. **Physical Pixels (`px` / `u32` or `f32`):** Used *only* in `photon_shell` (swapchain extent, raw WM_SIZE) and `photon_gfx` (viewport, scissor, glyph atlas rasterization). Conversion: `px = round(dp * scale_factor)`.
3. **Pixel Snapping:** Text baselines and 1px hairline borders snap to physical pixel grids inside `photon_scene` (`floor(coord * scale_factor + 0.5) / scale_factor`) to prevent blurry subpixel smearing.
4. **Color Space & Premultiplied Alpha:**
   * User-facing colors (`Color`) are specified in **sRGB** (`r, g, b, a` in `0.0..=1.0` or `u8` hex `0xRRGGBBAA`).
   * Swapchain format preference: `VK_FORMAT_B8G8R8A8_UNORM` or `VK_FORMAT_R8G8B8A8_UNORM` with shader-controlled sRGB↔Linear conversion, OR `VK_FORMAT_B8G8R8A8_SRGB` with linear blending. **Canonical Choice for v1.0:** Use `VK_FORMAT_B8G8R8A8_UNORM` (guaranteed universal support + identical visual blending to CSS/Figma/Skia/macOS) with **Premultiplied Alpha** blending (`SRC_ALPHA_ONE`: `srcFactor = ONE, dstFactor = ONE_MINUS_SRC_ALPHA`).
   * All colors packed into `QuadInstance` MUST be premultiplied (`rgb * a`) before upload, OR converted in vertex shader before interpolation. **Canonical Rule:** Vertex shader converts sRGB `RGBA8` (`u32`) to premultiplied `vec4` so gradients and SDF anti-aliased edges never produce dark fringes!
5. **Endianness:**
   * Host memory & GPU buffers: Little-endian (`x86_64`, `aarch64`).
   * Font binary tables (`TTF`/`OTF`) & PNG chunks: **Big-endian**. All readers in `photon_type` and `photon_gfx::png` MUST use explicit `read_u16_be` / `read_u32_be` helpers. Never cast raw byte slices to structs.

---

## 5. Core Memory & Ownership Model (FREAK Borrow-Checker Safe)

### 5.1 Generational Arena (`SlotMap<T>`)
Every long-lived UI entity (`LayoutNode`, `SignalCell`, `Layer`, `Animation`, `FocusNode`) lives in a typed `SlotMap<T>`:

```
Handle layout (64 bits, Copy, Eq, Hash):
  bits [0..31]  : index (u32) — slot offset in dense/sparse array
  bits [32..63] : gen   (u32) — monotonically incremented on slot free; 0 = INVALID/NULL
```

* **Null Handle:** `Handle { index: 0, gen: 0 }` is universally `INVALID`. Accessing an invalid or stale handle returns `nobody` (Option::None) and triggers a debug panic in `photon_test`.
* **Zero Mutable Aliasing:** When traversing parent → child during layout, a pass NEVER holds `&mut Node` to both parent and child simultaneously. Instead:
  1. Read child IDs from `arena.get(parent_id)` (or copy small `ChildrenSlice { start, len }` / sibling linked-list IDs `first_child`, `next_sibling`).
  2. Recurse on `child_id` passing `&mut LayoutTree`.
  3. Write child's returned `Size` and computed `offset` back via `arena.get_mut(child_id)`.
* **Intrusive Linked-List Children (Zero Per-Node Heap Allocations!):**
  Every `LayoutNode` stores 5 `NodeId` fields: `parent`, `first_child`, `last_child`, `prev_sibling`, `next_sibling`. Adding/removing/reordering children is $O(1)$ with **zero** per-node `Vec` heap allocations!

### 5.2 Frame Scratch Allocator (Bump Arena)
Per-frame temporary buffers (list of dirty boundaries, hit-test candidate stack, shaped glyph runs for transient text, `QuadInstance` staging buffer) live in a resettable linear **Frame Bump Allocator** (`FrameArena`). At the end of Stage 7, `frame_arena.reset()` resets the cursor to `0` in $O(1)$ time—zero `malloc`/`free` churn during 120fps animations.

---

## 6. Repository Directory Layout

```
photon/
├── BIBLE.md                        # This document (Master Architecture)
├── AGENTS.md                       # Multi-agent swarm rules & verification protocol
├── CLAUDE.md                       # Quick-reference operational guide for CLI agents
├── PLAN.md                         # Phased implementation roadmap & exit gates
├── hangar.toml                     # Workspace manifest
├── docs/
│   ├── 01_SHELL_AND_PLATFORM.md    # Win32 FFI, Chromeless DWM, DPI, IME, Wayland/Android traits
│   ├── 02_GFX_VULKAN_AND_SDF.md    # Raw Vulkan 1.3, SDF Uber-Shader, Dual-Kawase Blur, Headless
│   ├── 03_TYPE_AND_TEXT_ENGINE.md  # Pure-FREAK TTF Parser, Coverage Rasterizer, Atlas, Shaping
│   ├── 04_LAYOUT_ENGINE.md         # Arena Tree, BoxConstraints, Relayout Boundaries, Scroll/List
│   ├── 05_SCENE_HITTEST_AND_ANIMATION.md # DisplayList, Hit-Test, Focus, Springs & Easings
│   ├── 06_UI_REACTIVITY_AND_WIDGETS.md   # Signals, Widget DSL, Core 30+ Widgets, Hot Reload
│   ├── 07_TESTING_AND_AGENT_VERIFICATION.md # Golden PNG diffs, Tree snapshots, Fuzzing, CI
│   └── 08_STRUCT_CONTRACTS_AND_ABI.md    # Exact byte layouts, std140, FFI tables, HotReload ABI
├── packages/
│   ├── photon_core/
│   ├── photon_shell/
│   ├── photon_gfx/
│   │   └── shaders/                # GLSL 450 source + compiled SPIR-V binaries
│   ├── photon_type/
│   ├── photon_layout/
│   ├── photon_scene/
│   ├── photon/
│   └── photon_test/
├── assets/
│   └── fonts/                      # Bundled permissive TTF test fonts (e.g., Inter / JetBrains Mono)
├── golden/                         # Approved reference PNGs & layout snapshots
└── examples/
    ├── 01_raw_sdf_window/
    ├── 02_glassmorphism_cards/
    ├── 03_text_and_editor/
    ├── 04_counter_signals/
    └── 05_showcase_dashboard/
```

---

## 7. Explicit Non-Goals for v1.0

To prevent scope explosion and agent drift, the following are **explicitly OUT OF SCOPE** until v1.0 ships and passes all Phase 7 gates:
* **No 3D scene graph or PBR materials.** (Custom Vulkan compute/fragment shader widgets can be mounted as a texture quad later.)
* **No arbitrary SVG/PDF vector path boolean operations.** (Basic polygon/polyline strokes are v1.1; v1.0 focuses on SDF quads, rounded clips, borders, shadows, gradients, images, and TTF glyphs.)
* **No complex Indic/Arabic/Thai OpenType shaping in v1.0.** (Tier 1 & Tier 2 cover full Unicode UTF-8, Latin, Latin Extended including Romanian diacritics, Cyrillic, Greek, kerning, and grapheme-safe editing; Tier 3 BiDi/shaping plugs into the `ShapedRun` interface in v1.1.)
* **No CFF/PostScript `.otf` cubic spline parsing in v1.0.** (Strict TrueType `.ttf` quadratic splines first; CFF parser plugs into `FontFace` trait in v1.1.)
* **No CSS Flexbox/Grid spec compliance.** (We use Flutter's cleaner, faster `BoxConstraints` + `Flex`/`Stack`/`Wrap` model.)
* **No WebAssembly/DOM target.** (Native desktop + mobile binary compilation first.)

---

## 8. Document Index & Reading Order for Agents

Before writing a single line of code in any package, read:
1. `BIBLE.md` (this file) — Global architecture & invariants.
2. `AGENTS.md` — Swarm operating rules, forbidden patterns, testing gates.
3. `docs/08_STRUCT_CONTRACTS_AND_ABI.md` — Exact struct definitions & byte alignments.
4. The specific layer doc (`docs/01_*.md` through `docs/06_*.md`) for your assigned package.
5. `docs/07_TESTING_AND_AGENT_VERIFICATION.md` — Required tests before marking your task complete.
6. `PLAN.md` — Current phase gate and dependency graph.
