# AGENTS.md — Multi-Agent Swarm Operating Protocol

This repository is engineered to be built by autonomous and semi-autonomous AI coding agents working in parallel across isolated modules. **Follow these rules strictly.** Breaking an architectural invariant or skipping headless verification wastes dozens of downstream turns.

---

## 1. Golden Rules (Zero Exceptions)

1. **Pure FREAK First:** NEVER pull in C/C++ wrapper libraries (`SDL`, `GLFW`, `Skia`, `FreeType`, `HarfBuzz`, `Yoga`, `stb_truetype`, `wgpu`, `imgui`) unless explicitly authorized by `BIBLE.md §2`. The ONLY permitted external FFI boundaries are raw OS dynamic libraries (`user32.dll`, `kernel32.dll`, `dwmapi.dll`, `imm32.dll`, `vulkan-1.dll`).
2. **Contract-First Development:** All cross-module structs (`QuadInstance`, `BoxConstraints`, `ShellEvent`, `GlyphMetrics`, `DrawCmd`) are frozen in `docs/08_STRUCT_CONTRACTS_AND_ABI.md`. Do NOT silently rename fields, reorder struct members, or change padding bytes without updating `docs/08_STRUCT_CONTRACTS_AND_ABI.md` and running all cross-layer layout/size assertions.
3. **Zero CPU/GPU Struct Drift:** Every GPU-uploaded struct (`QuadInstance`, `SceneUniforms`, `BlurPushConstants`) MUST have a compile-time or unit-test `size_of` and `offset_of` assertion matching the exact GLSL `std430`/`std140` layout in `docs/02_GFX_VULKAN_AND_SDF.md`.
4. **Never Ship Unverified Graphics:** Agents cannot "eyeball" a window. Every feature in `photon_gfx`, `photon_type`, `photon_layout`, and `photon_scene` MUST ship with a deterministic automated test:
   * `photon_gfx` / `photon_type`: Headless offscreen Vulkan render → PNG export → golden pixel-diff test + **0 Vulkan Validation Layer errors**.
   * `photon_layout`: Deterministic ASCII tree snapshot assertion (`assert_layout_snapshot`).
   * `photon_scene`: Synthetic input replay (`TestDriver`) verifying hit-test target, focus state, and emitted `QuadInstance` count/bounds.
5. **Respect Layer Isolation:** NEVER import `photon_shell` or `photon_gfx` inside `photon_type`, `photon_layout`, or `photon_scene`. Communicate across boundaries via traits and plain data structs.
6. **Zero Raw Pointers in Tree Structures:** Never use raw pointers or self-referential borrows between UI nodes. Always use generational `NodeId` / `SignalId` / `LayerId` handles into `SlotMap<T>`.
7. **Big-Endian Hygiene:** When parsing binary files (`.ttf`, `.png`), ALWAYS use `ByteReader::read_u16_be`, `read_i16_be`, `read_u32_be`, with bounds checks on every slice read. Never panic on malformed font/image input—return a typed `Error`.

---

## 2. Parallel Swarm Worktree Partitioning

When multiple agents work simultaneously, partition ownership strictly by package to prevent merge conflicts:

| Swarm Track | Owned Package(s) | Primary Spec Doc(s) | Can Start Immediately? |
|---|---|---|---|
| **Track A (Core + Layout)** | `photon_core`, `photon_layout` | `08_STRUCT_CONTRACTS`, `04_LAYOUT_ENGINE` | **YES (Phase 0/1)** |
| **Track B (Platform Shell)** | `photon_shell` | `08_STRUCT_CONTRACTS`, `01_SHELL_AND_PLATFORM` | **YES (Phase 1)** |
| **Track C (Vulkan + SDF)** | `photon_gfx` | `08_STRUCT_CONTRACTS`, `02_GFX_VULKAN_AND_SDF` | **YES (Phase 1)** (headless first) |
| **Track D (Pure-FREAK Font)** | `photon_type` | `08_STRUCT_CONTRACTS`, `03_TYPE_AND_TEXT_ENGINE` | **YES (Phase 1)** (100% pure math!) |
| **Track E (Scene + Anim)** | `photon_scene` | `05_SCENE_HITTEST_AND_ANIMATION` | After Track A + D structs freeze |
| **Track F (UI + Widgets)** | `photon` | `06_UI_REACTIVITY_AND_WIDGETS` | After Track A + B + C + E pass Gate 4 |
| **Track G (Test Harness)** | `photon_test` | `07_TESTING_AND_AGENT_VERIFICATION` | **YES (Phase 0)** (PNG writer + diff tool) |

> **Parallelism Insight:** Tracks A, B, C, D, and G have **ZERO runtime dependencies on each other** during Phases 0–2 because they all code against the frozen struct contracts in `docs/08_STRUCT_CONTRACTS_AND_ABI.md`. Launch up to 5 agents in parallel immediately!

---

## 3. Debugging Without Eyes (Agent Self-Correction Loop)

When a visual or layout test fails, follow this exact diagnostic loop—do NOT guess blindly:

1. **Check Vulkan Validation First:** Run with `PHOTON_GFX_VALIDATION=1`. Any validation error (layout transition, synchronization hazard, descriptor binding mismatch, alignment error) is the root cause until proven otherwise.
2. **Inspect the Layout Dump:** Run `layout_tree.dump_ascii()` and check:
   * Did a parent pass `max_w = 0.0` or `INFINITY` to an unbounded child?
   * Did a node return `NaN` or negative dimensions?
   * Is `relayout_boundary` failing to mark a parent dirty when constraints aren't tight?
3. **Inspect the Scene Quad Dump:** Run `scene.dump_quads()` to print every `QuadInstance` (`bounds`, `clip_rect`, `color`, `corner_radii`, `uv_rect`, `flags`). Verify:
   * Are coordinates inside `[0..viewport_w, 0..viewport_h]`?
   * Is `clip_rect` accidentally `(0,0,0,0)` (clipping everything out)?
   * Is `color` alpha `0`?
   * Are quads emitted in back-to-front Z order?
4. **Inspect the Pixel-Diff Report:** `photon_test` outputs a JSON report:
   ```json
   {
     "test": "sdf_rounded_card_shadow",
     "mismatch_pixels": 412,
     "mismatch_percent": 0.16,
     "max_channel_delta": 255,
     "mismatch_bbox": { "x": 100, "y": 100, "w": 200, "h": 4 },
     "sample_failures": [
       { "x": 105, "y": 100, "expected_rgba": [128, 64, 255, 255], "actual_rgba": [0, 0, 0, 255] }
     ]
   }
   ```
   Use `mismatch_bbox` and `sample_failures` to pinpoint whether the error is a 1px off-by-one, inverted Y-axis, premultiplied alpha bug, wrong blend factor, or shader SDF sign flip.

---

## 4. Mandatory Verification Checklist Before Completing Any Task

Every agent MUST verify all applicable boxes before concluding a task:
- [ ] Code compiles cleanly with zero warnings in FREAK compiler.
- [ ] All struct `size_of` / `offset_of` ABI assertions pass.
- [ ] No forbidden FFI calls or upward/cyclic package imports introduced.
- [ ] Unit tests for happy paths AND edge cases (zero size, infinite constraints, empty string, invalid UTF-8, stale `NodeId`, window minimize to `0x0`) pass.
- [ ] Headless Vulkan tests pass with `VK_LAYER_KHRONOS_validation` enabled and 0 errors/warnings.
- [ ] New/changed behavior has a regression test in `photon_test` or the package's `tests/` folder.
- [ ] `PLAN.md` checklist status is updated (only mark `[x]` when the exit gate command actually passes).

---

## 5. Coding & Naming Conventions

* **Handles:** Suffix with `Id` (`NodeId`, `SignalId`, `FontId`, `TextureId`, `LayerId`, `WindowId`). Always 64-bit generational structs unless explicitly documented as dense `u32` index.
* **Units in Variable Names:** When mixing coordinate spaces, suffix explicitly: `_dp` (logical pixels), `_px` (physical pixels), `_uv` (normalized `0..1` texture coords), `_fu` (font design units).
* **Error Handling:** Library code (`photon_shell`, `photon_gfx`, `photon_type`) NEVER calls `exit()` or crashes on recoverable errors (missing font file, swapchain `VK_ERROR_OUT_OF_DATE_KHR`, empty clipboard). Return typed errors or handle gracefully (e.g., recreate swapchain on resize/minimize).
* **Determinism:** Never depend on `HashMap` iteration order in layout dumps, scene emission, or glyph atlas packing. Use sorted vectors, `SlotMap` order, or explicit Z-indices.
* **Comments:** Comment *invariants, coordinate conventions, and math formulas* (e.g., SDF gradient derivation, Vulkan barrier stage masks), not obvious syntax.
