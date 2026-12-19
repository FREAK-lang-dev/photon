# PHOTON Specification Pack (v1.0)

Complete, agent-swarm-ready engineering specification for **Photon** — the 100% pure-FREAK, Zero-GC, GPU-first, Flutter-class cross-platform UI framework (completing the FREAK UI triad alongside **Cockpit** for native OS apps and **Kamishibai** for KAZE web).

## What's Inside

| File | Purpose |
|---|---|
| `BIBLE.md` | Master architecture, 6-layer vertical stack, memory model, frame loop, performance budgets, non-goals |
| `AGENTS.md` | Multi-agent swarm partitioning (Tracks A–G), anti-hallucination debugging loop, verification gates |
| `CLAUDE.md` | Concise CLI-agent cheatsheet & spec lookup map |
| `PLAN.md` | Phased roadmap (Phases 0–7) with dependency graph and hard exit criteria |
| `docs/01_SHELL_AND_PLATFORM.md` | Raw Win32 FFI (`user32`/`dwmapi`/`imm32`), chromeless windows, HiDPI, IME, Wayland/Android traits |
| `docs/02_GFX_VULKAN_AND_SDF.md` | Pure-FREAK Vulkan 1.3 dynamic loader, 128-byte `QuadInstance` SDF uber-shader, analytical shadows, Dual-Kawase glass blur |
| `docs/03_TYPE_AND_TEXT_ENGINE.md` | Pure-FREAK TrueType (`.ttf`) binary parser, quadratic Bézier analytic coverage rasterizer, Skyline atlas, shaping & editing |
| `docs/04_LAYOUT_ENGINE.md` | Flat `SlotMap` arena, intrusive sibling list, Flutter single-pass `BoxConstraints`, Relayout Boundaries, Flex/Stack/Scroll |
| `docs/05_SCENE_HITTEST_AND_ANIMATION.md` | Paint pass, layer/clip stack, reverse-paint hit-testing, pointer capture, focus traps, analytical damped springs |
| `docs/06_UI_REACTIVITY_AND_WIDGETS.md` | Glitch-free topological `Signal<T>` graph, fluent declarative widget API, 31 core widgets, sub-100ms Hot Reload DLL ABI |
| `docs/07_TESTING_AND_AGENT_VERIFICATION.md` | Pure-FREAK PNG codec, headless Vulkan golden pixel-diff with JSON bbox diagnostics, `TestDriver` synthetic replay |
| `docs/08_STRUCT_CONTRACTS_AND_ABI.md` | Single Source of Truth for every struct, byte offset, GLSL `std430` layout, Win32/Vulkan FFI lists, and Hot Reload C-ABI |

## Recommended Swarm Kickoff Sequence

1. Drop this entire directory into the root of your `photon` repository.
2. **Phase 0 (1 agent):** Implement `photon_core` + `photon_test::png` + `photon_test::diff` until Gate 0 passes.
3. **Phase 1 (4 agents in parallel worktrees!):**
   * Agent 1 → `photon_shell` (`docs/01_SHELL_AND_PLATFORM.md`)
   * Agent 2 → `photon_gfx` (`docs/02_GFX_VULKAN_AND_SDF.md`)
   * Agent 3 → `photon_type` (`docs/03_TYPE_AND_TEXT_ENGINE.md`)
   * Agent 4 → `photon_layout` (`docs/04_LAYOUT_ENGINE.md`)
4. **Phases 2–7:** Proceed through `PLAN.md` exit gates sequentially, enforcing 0 Vulkan validation errors and passing headless golden PNG + layout snapshots at every merge.
