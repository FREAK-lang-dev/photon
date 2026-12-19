# CLAUDE.md — Agent Quick-Start & Operational Cheatsheet

> **First time in this repo?** Read `BIBLE.md` → `AGENTS.md` → `PLAN.md`, then open ONLY the specific `docs/0X_*.md` for your assigned module + `docs/08_STRUCT_CONTRACTS_AND_ABI.md`.

## Mission Summary
We are building **Photon**, a 100% pure-FREAK, Flutter-class GPU UI framework:
* **No Skia / FreeType / HarfBuzz / SDL / Yoga.**
* **Only 2 thin FFI surfaces:** Raw Win32 (`user32`, `kernel32`, `dwmapi`, `imm32`) and Raw Vulkan 1.3 (`vulkan-1.dll` via `vkGetInstanceProcAddr`).
* **Zero GC:** Flat `SlotMap<T>` arenas + 64-bit generational handles (`NodeId`, `SignalId`).
* **Flutter Layout:** Single-pass `BoxConstraints` + **Relayout Boundaries**.
* **GPUI Rendering:** Instanced 128-byte `QuadInstance` SDF Uber-Shader + Dual-Kawase Backdrop Blur + Pure-FREAK TTF Parser & Analytic Coverage Glyph Rasterizer.
* **Reactive State:** Fine-grained `Signal<T>` (no virtual DOM diffing).

## Working in this repo today
* The code targets the **FREAK 0.16.1** release. Read `docs/09_FREAK_016_DIALECT.md` before writing FREAK here: it maps the spec's Rust-style contracts (generics, `u32`/`f32`, `@repr(C)`) onto what that compiler accepts.
* Every package is a Hangar lib under `packages/`; run `tools/test_all.sh` (LLVM) and `tools/test_all.sh --c` (C backend). CI runs both.
* Golden PNGs live in `golden/`; failing golden checks write `test_out/<name>_{actual,diff}.png` plus a JSON report on stdout. `PHOTON_UPDATE_GOLDENS=1` is the only way to rewrite a golden.

## Fast Spec Lookup Table
| Working on... | Read First | Key Invariants |
|---|---|---|
| Math, Colors, `SlotMap`, UTF-8 | `docs/08_STRUCT_CONTRACTS_AND_ABI.md` | Top-left origin, logical `dp`, 64-bit gen handles (`gen==0` invalid) |
| Window, Win32, DPI, IME, Input | `docs/01_SHELL_AND_PLATFORM.md` | `WM_NCCALCSIZE` chromeless, `PerMonitorV2`, `0x0` minimize safe |
| Vulkan 1.3, Shaders, Blur, Offscreen | `docs/02_GFX_VULKAN_AND_SDF.md` | Dynamic Rendering (no `VkRenderPass`), premultiplied alpha, 0 validation errors |
| TTF Parser, Rasterizer, Atlas, Edit | `docs/03_TYPE_AND_TEXT_ENGINE.md` | Big-endian reads, quadratic Bézier coverage, Skyline R8 atlas, UAX #29/#14 |
| `BoxConstraints`, Flex, Scroll, Tree | `docs/04_LAYOUT_ENGINE.md` | Intrusive sibling list, single-pass $O(N)$, relayout boundaries |
| Paint, Hit-Test, Focus, Springs | `docs/05_SCENE_HITTEST_AND_ANIMATION.md` | Exact 128-byte `QuadInstance`, reverse-paint hit-test, damped spring solver |
| Signals, Widgets, Theme, HotReload | `docs/06_UI_REACTIVITY_AND_WIDGETS.md` | Glitch-free topological signal flush, Host/Guest DLL ABI |
| PNG Writer, Golden Diffs, CI | `docs/07_TESTING_AND_AGENT_VERIFICATION.md` | Headless Vulkan offscreen render + JSON bbox diff output |

## Hard Agent Guardrails
1. **NEVER** invent C library bindings outside `BIBLE.md §2`.
2. **NEVER** edit a cross-module struct without checking `docs/08_STRUCT_CONTRACTS_AND_ABI.md`.
3. **NEVER** declare a graphics/layout feature done without running headless automated verification (layout ASCII snapshot or offscreen PNG pixel-diff + Vulkan validation).
4. **NEVER** allocate per-node `Vec`s in `LayoutNode` — use the intrusive `first_child` / `next_sibling` linked list.
5. **NEVER** hold two `&mut` references into an arena simultaneously — copy `NodeId`s and re-index.
