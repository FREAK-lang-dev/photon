# 06 — Reactive Signals, Widget DSL, Core Catalog & Hot Reload (`photon`)

> **Layer:** 6 (Developer-Facing Application Framework)  
> **Dependencies:** All lower layers (`photon_core`, `photon_shell`, `photon_gfx`, `photon_type`, `photon_layout`, `photon_scene`)  
> **DX Goal:** Flutter's expressiveness + SolidJS/Signals fine-grained performance + Zero Dart parenthesis soup + Sub-100ms Hot Reload.

---

## 1. Fine-Grained Reactive Graph (Arena-Backed Signals)

Classic Flutter rebuilds entire immutable widget subtrees on `setState()` and diffs them against the Element tree. Photon replaces subtree diffing with **Arena-owned Reactive Signals**—which are both dramatically faster AND borrow-checker friendly (every signal is a `Copy` 64-bit `SignalId` handle!).

### 1.1 Core Primitives
* **`Signal<T>` (`SignalId`):** A mutable reactive cell stored in `ReactiveRuntime`.
  * `sig.get(cx)` → reads current value AND automatically registers `cx.current_observer` as a subscriber.
  * `sig.get_untracked(cx)` → reads without subscribing.
  * `sig.set(cx, new_val)` → if `new_val != old_val`, marks downstream `Derived`s as `CHECK` / `DIRTY` and schedules `Effect`s.
  * `sig.update(cx, |val| ...)` → in-place mutation without cloning large structs.
* **`Derived<T>` (`DerivedId`):** Lazily-evaluated cached computation (`Signal<A>` + `Signal<B>` → `Derived<C>`). Recomputes ONLY if a dependency actually changed its value (equality check short-circuits downstream propagation!).
* **`Effect` (`EffectId`):** Side-effect binding (typically mutating a single `LayoutNode` style, text string, or child list when a signal changes). Owned by a **Widget Scope (`ScopeId`)** so unmounting a widget automatically unsubscribes and destroys all its effects and local signals—zero memory leaks, zero dangling callbacks!
* **`batch(cx, || { ... })`:** Defers flushing effects until the outer batch closes, so updating 5 signals in one click triggers 1 flush, 1 layout, and 1 frame.

### 1.2 Glitch-Free Topological Propagation (Push-Pull Algorithm)
Consider the classic diamond graph: `A -> B`, `A -> C`, `(B, C) -> D`.
When `A.set(2)` runs:
1. **Push Phase (Mark Only — Zero Execution):**
   * Direct dependents of `A` (`B`, `C`) are marked `State::Dirty`.
   * Transitive dependents (`D`) are marked `State::Check` (meaning "an upstream ancestor changed; check whether your direct inputs actually changed before recomputing").
   * Affected leaf `Effect`s are appended to `pending_effects`.
2. **Pull Phase (Flush):**
   * Each pending `Effect` validates its dependencies recursively.
   * `D` asks `B` and `C` for their fresh values first; `B` and `C` recompute once; `D` sees both fresh values and executes **EXACTLY ONCE**—never observing a stale/torn `(new B, old C)` state!
3. **Dirty Granularity Mapping:**
   * Color / opacity / border / shadow effect → `node.mark_needs_paint()` (**0 layout cost!**)
   * Width / height / padding / text content / child list effect → `node.mark_needs_layout()` (stops at nearest **Relayout Boundary!**)
   * Transform / scroll offset effect → `node.mark_needs_composite()` (**0 layout AND 0 paint cost!**)

---

## 2. Declarative FREAK Widget Ergonomics (No Parenthesis Pyramid)

Instead of deeply nested constructors `Padding(padding: ..., child: Container(decoration: ..., child: Column(children: [ ... ])))`, Photon uses **fluent modifier chaining + clean block scopes**:

```freak
// Conceptual Photon declarative syntax (adapts directly to FREAK block/closure syntax)
task build_counter_card(cx: &mut UiContext, count: Signal<i32>) -> NodeId {
    GlassCard(cx)
        .padding(EdgeInsets::all(24.0))
        .radius(16.0)
        .blur(20.0)
        .border(1.0, cx.theme.glass_border)
        .shadow(Shadow::elevated_md())
        .child(
            Column(cx).gap(16.0).cross_align(Center).children(|c| {
                Text(c, "Photon Native Engine")
                    .font_size(20.0)
                    .weight(Bold)
                    .color(cx.theme.text_primary)

                // Fine-grained reactive text: ONLY this TextLeaf updates when `count` changes!
                Text::reactive(c, || format("Clicks: {}", count.get()))
                    .font_size(32.0)
                    .color(cx.theme.accent_purple)

                Row(c).gap(12.0).children(|r| {
                    Button(r, "Decrement")
                        .variant(Secondary)
                        .on_click(|| count.update(|v| v - 1))

                    Button(r, "Increment")
                        .variant(Primary)
                        .on_click(|| count.update(|v| v + 1))
                })
            })
        )
}
```

### Dynamic Lists (`ForEach` / Keyed Reconciliation)
For dynamic child lists backed by a `Signal<Vec<Item>>`:
* Every item carries a stable `key: u64` (e.g., item ID).
* `ForEach` performs **$O(N)$ keyed reconciliation** (using a tiny `HashMap<u64, NodeId>` for moves/removals): unchanged items keep their existing `NodeId`, `ScopeId`, focus state, and active spring animations!
* For >100 items, always use **`ListView::virtualized(item_count, item_height, builder)`** which recycles a fixed pool of visible `NodeId`s as the user scrolls.

---

## 3. Built-In Design Token & Theme System

`Theme` is injected at the root `UiContext` (and overridable per subtree via `ThemeProvider`), backed by a `Signal<Theme>` so toggling Dark/Light mode or switching accent colors animates/updates the entire app live in 1 frame.

### Default Dark Glassmorphism Theme (`Theme::photon_dark()`)
| Token | Value | Purpose |
|---|---|---|
| `bg_canvas` | `#0B0B10` | Deep obsidian window background |
| `bg_surface` | `#14141E` | Elevated panels & sidebars |
| `bg_glass` | `#1A1829CC` (80% alpha) | Frosted `GlassCard` tint over Dual-Kawase blur |
| `border_subtle` | `#FFFFFF14` (8% white) | Crisp 1px surface hairlines |
| `border_glass_top` | `#FFFFFF26` (15% white) | Specular top highlight for glass depth |
| `accent_primary` | `#9B5CFF` | Signature vibrant purple accent |
| `accent_hover` | `#AE7BFF` | Hover highlight |
| `accent_pressed` | `#7E3FE0` | Active press state |
| `text_primary` | `#F4F4F8` | Primary high-contrast body text |
| `text_secondary` | `#9B9BB0` | Muted labels, hints, subtitles |
| `status_success` | `#34D399` | Positive / pass indicators |
| `status_warning` | `#FBBF24` | Warnings |
| `status_danger` | `#F87171` | Destructive actions / errors |
| `radius_sm / md / lg` | `6 / 12 / 16 dp` | Consistent SDF rounding scale |
| `font_sans / mono` | Bundled Sans / Mono TTF | Typography pair |

---

## 4. Complete Core Widget Catalog (v1.0 Ship List)

Every widget below specifies its **Layout Kind**, **Interactive Behavior**, and **Required Visual States** (`Default`, `Hover`, `Pressed`, `Focused`, `Disabled`):

### A. Layout Primitives (12)
1. **`Box` / `Container`:** Sizing, padding, margin, background/gradient, border, radii, shadows, clip.
2. **`Row` / `Column`:** Horizontal/vertical `Flex` with `gap`, `main_align`, `cross_align`, `main_size`.
3. **`Expanded` / `Flexible`:** Sets `flex_grow` + `Tight`/`Loose` fit on parent `Flex`.
4. **`Spacer`:** Zero-paint `Expanded` empty box for pushing elements apart.
5. **`Stack` / `Positioned`:** Layered absolute/anchored positioning.
6. **`Padding` / `Align` / `Center`:** Lightweight single-child layout wrappers.
7. **`Wrap`:** Multi-line flowing chip/tag container.
8. **`Divider`:** 1px crisp horizontal/vertical separator line snapped to physical pixel grid.
9. **`SplitPane`:** Resizable 2-panel horizontal/vertical split with draggable handle, pointer capture, and min-panel constraints.
10. **`ScrollView`:** Clipped scrollable viewport with smooth wheel/trackpad physics + fade-in overlay scrollbar (draggable thumb!).
11. **`ListView` (Virtualized):** Fixed-height or variable-height (Fenwick tree prefix-sum offsets) virtualized scroller supporting 100,000+ rows at 120fps.
12. **`Portal` / `Overlay`:** Renders children at root Z-index above all parent clips (foundation for Tooltips, Dropdowns, Modals).

### B. Visual & Media Widgets (7)
13. **`Text`:** Single/multi-line styled text (`font_size`, `weight`, `color`, `align`, `max_lines`, `overflow: Ellipsis`, optional selectable mode).
14. **`RichText`:** Inline spans with mixed colors, weights, font families, and clickable inline links.
15. **`GlassCard`:** First-class `BackdropBlur` + translucent tint + specular border + elevation shadow + optional subtle grain noise.
16. **`Image`:** Renders decoded RGBA8 image (`BoxFit: Cover | Contain | Fill | None`) with SDF rounded-corner clipping!
17. **`Icon`:** Crisp vector glyph from icon TTF or SDF primitive.
18. **`ProgressBar`:** Determinate (spring-animated fill width) & indeterminate (smooth GPU pulse).
19. **`Badge` / `Tag`:** Pill-shaped status chip with border & tint.

### C. Interactive Controls (11)
20. **`Button`:** Variants (`Primary`, `Secondary`, `Ghost`, `Danger`), spring hover/press scale (`0.98`), keyboard `Enter`/`Space` activation, focus ring, disabled state, optional leading/trailing icon.
21. **`IconButton`:** Circular/square icon trigger with built-in tooltip support.
22. **`Checkbox`:** Animated checkmark + indeterminate state + associated clickable label.
23. **`Switch`:** Pill track + spring-animated circular thumb sliding left↔right with color interpolation.
24. **`Radio` / `RadioGroup`:** Arrow-key navigable mutually exclusive options.
25. **`Slider`:** Continuous or stepped value slider with pointer-captured drag, click-to-jump track, active track fill, hover thumb expansion, and Left/Right arrow keyboard stepping.
26. **`TextField`:** Single-line input wired to `photon_type::editor::TextBuffer` (placeholder, password bullet masking, selection highlight, horizontal scroll following caret, `Ctrl+A/C/V/X/Z/Y`, Romanian diacritics, Win32 IME positioning, clear button).
27. **`TextArea`:** Multi-line wrapping scrollable text editor with vertical caret navigation (`Up`/`Down` preserving target X column).
28. **`Dropdown` / `Select`:** Trigger button + `Portal` menu positioned smartly (flips upward if near bottom of window!), keyboard Up/Down/Enter/Escape navigation, click-outside dismissal.
29. **`Tabs`:** Tab strip with spring-animated sliding purple indicator bar + lazy or keep-alive tab panel switching.
30. **`Modal` / `Dialog` & `Tooltip` & `ContextMenu`:** Portal-hosted overlays with backdrop dim/blur scrim, Focus Trap, `Escape` dismissal, and viewport-edge collision clamping.

### D. Native Chromeless Window Chrome (1)
31. **`WindowTitleBar`:** Registers its drag area and Minimize/Maximize/Close buttons with `photon_shell::set_hit_test_callback` so the app gets native Windows dragging, Aero Snap, and Win11 Snap Layouts seamlessly!

---

## 5. Sub-100ms Hot Reload Architecture (Host / Guest ABI)

Because FREAK compiles incrementally in <100ms, `photon` delivers near-instant Flutter-style hot reload natively without a JIT VM:

### Split Process Model (Dev Mode Only; Release Builds Link Statically!)
* **Host Executable (`photon-dev-host.exe`):**
  * Owns `Win32Backend`, `VkDevice`, `Swapchain`, `FontSystem`, `GlyphAtlas`, and a persistent **`StateVault`** (a `HashMap<String, Vec<u8>>` keyed by stable signal name or path).
  * Watches `target/dev/app_guest.dll` for mtime changes on a background thread.
* **Guest Shared Library (`app_guest.dll`):**
  * Exports 4 `extern "C"` functions defined in `docs/08_STRUCT_CONTRACTS_AND_ABI.md`:
    1. `photon_guest_init(host: *const HostApi) -> *mut GuestState`
    2. `photon_guest_tick(state: *mut GuestState, events: ...) -> bool`
    3. `photon_guest_serialize_state(state: *mut GuestState, vault: *mut StateVault)`
    4. `photon_guest_shutdown(state: *mut GuestState)`
* **Exact Live Reload Sequence (~12 ms total):**
  1. File watcher detects new `app_guest.dll` → calls `shell.wake_up()`.
  2. Host copies `app_guest.dll` → `app_guest_gen_42.dll` (avoids Windows DLL file-locking so FREAK compiler can overwrite `app_guest.dll` freely!).
  3. Host calls `old_guest.serialize_state(&mut state_vault)` (persisting all named `Signal` values, `TextField` contents, and scroll offsets).
  4. Host calls `old_guest.shutdown()` and `FreeLibrary(old_hmodule)`.
  5. Host calls `LoadLibraryW("app_guest_gen_42.dll")`, resolves the 4 symbols, calls `new_guest.init(&host_api)` (which restores every matching key from `state_vault` and builds the fresh widget tree!).
  6. Host renders the updated frame immediately—window never closes, Vulkan device never resets, user's app state survives intact!

---

## 6. Built-In DevTools Inspector (`F12` Overlay)

When compiled with debug/dev features, pressing `F12` toggles a zero-dependency in-engine overlay rendered on the highest portal Z-index:
* **Hover Picker:** Highlights hovered `LayoutNode`'s margin (orange), border (yellow), padding (green), and content box (purple), plus a `[B]` badge if it is a Relayout Boundary.
* **Live Telemetry HUD:** Rolling 120-frame frame-time sparkline (drawn with SDF quads!), total `NodeId` count, `layout_pass_count` last frame, `QuadInstance` count, `DrawBatch` count, and Glyph Atlas fill percentage.
* **One-Click Dump:** Pressing `Ctrl+Shift+D` dumps `layout_tree.dump_ascii()` and `scene.dump_quads()` to stdout/file for immediate agent debugging.
