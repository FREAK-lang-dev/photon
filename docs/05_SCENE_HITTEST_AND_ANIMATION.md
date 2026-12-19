# 05 — Scene Builder, Hit-Testing, Focus & 120fps Animation (`photon_scene`)

> **Layer:** 5 (Visual Scene, Interaction & Motion)  
> **Dependencies:** `photon_core`, `photon_layout`, `photon_type`  
> **Output:** Pure data `RenderFrame { passes, quads: Vec<QuadInstance>, atlas_uploads }` consumed by `photon_gfx`.

---

## 1. Purpose & Responsibility

`photon_scene` bridges laid-out geometry (`photon_layout`) and the GPU (`photon_gfx`) while owning all spatial interaction:
1. **Paint Pass:** Converts `LayoutTree` + per-node `VisualStyle` + shaped `ParagraphLayout` into flat, Z-ordered `QuadInstance` arrays and `BackdropBlurPass` splits.
2. **Layer Stack:** Manages hierarchical clipping (rectangular AND rounded), 2D affine transforms (`Mat3`), group opacity, and Z-index overlays (tooltips, dropdowns, modals).
3. **Hit-Testing:** Resolves `(x_dp, y_dp)` pointer coordinates against the exact painted visual stack in reverse paint order.
4. **Pointer & Focus State Machines:** Hover enter/leave chains, pointer capture for drags, multi-click detection, and `Tab` / `Shift+Tab` keyboard focus traversal.
5. **120fps Animation Ticker:** Analytical damped harmonic springs and cubic Bézier curves with automatic idle sleep detection.

---

## 2. Paint Pass & `RenderFrame` Construction

### 2.1 Paint Context Stack (`PaintCtx`)
During a depth-first pre-order walk of `LayoutTree`, `PaintCtx` maintains lightweight stacks (zero heap allocation—backed by `FrameArena`):
* `offset_stack`: cumulative logical `(x, y)` translation (plus optional `Mat3` transform stack for rotated/scaled widgets).
* `clip_stack`: active physical-pixel clip rect + clip corner radius (`ClipState { rect_px: Rect, radius_px: f32 }`). Pushing a new clip computes the **rect intersection** with the parent clip. If intersection area is `0`, the entire subtree is **frustum-culled** immediately (critical for 100,000-row `ScrollViewport`s!).
* `opacity_stack`: cumulative `f32` opacity (`0.0..=1.0`). If `<= 0.001`, subtree is skipped.
* `overlay_queue`: nodes marked with `z_index > 0` or `Portal` (modals, popups, tooltips) are deferred and painted in sorted `(z_index, tree_order)` after the main tree!

### 2.2 Per-Node Paint Order (Back-to-Front)
For each visible node, `photon_scene` emits `QuadInstance`s in strict painter's order:
1. **Drop Shadows** (`kind = 1`): For each `BoxShadow { offset, blur_radius, spread, color }` in `style.shadows`:
   * `content_rect = expand(world_rect_px + offset_px, spread_px)`
   * `bounds = expand(content_rect, ceil(3.0 * blur_radius_px))`
   * Emit `QuadInstance` with `kind = 1`.
2. **Backdrop Blur** (`kind = 4`, if `style.backdrop_blur > 0.0`):
   * Close current `DrawBatch`, append a `RenderPassStep::BackdropBlur { region_px, strength }` command, start a new `DrawBatch`, and emit the `GlassBackdrop` `QuadInstance` (tinting + specular border + subtle noise).
3. **Background Fill & Border** (`kind = 0` or `kind = 3` for image):
   * Snap `world_rect` edges to physical pixel grid for crisp 1px borders (`snap_rect_px`).
   * Emit `QuadInstance` with `corner_radii * scale_factor`, `border_width * scale_factor`, gradient params, and `clip_stack.top()`.
4. **Node Content:**
   * If `TextLeaf`: iterate visible lines of `ParagraphLayout` intersecting `clip_stack.top()`. For each `PositionedGlyph`, request glyph from `GlyphAtlas` (rasterizing lazily if uncached and marking atlas dirty) and emit `QuadInstance` (`kind = 2`, `uv_rect`, snapped integer baseline + subpixel bin, `color_primary = text_color`).
   * If `TextField`: emit selection highlight rects (behind glyphs), glyphs, IME preedit underline, and blinking caret quad (snapped to 1.5dp / 2px physical width).
5. **Children:**
   * If `style.overflow == Clip`: push `ClipState { rect_px: inner_rect, radius_px: max_corner_radius }`.
   * Recurse over `first_child → next_sibling`.
   * Pop clip.

### 2.3 Paint Caching (Damage / Retained Quads)
Nodes marked as `PaintBoundary` (e.g., `ScrollViewport`, complex cards) can cache their emitted `QuadInstance` slice in local space; if `!node.has_flag(DIRTY_PAINT)` and `scale_factor` hasn't changed, simply memcpy + offset their cached quads into the frame buffer!

---

## 3. Reverse-Paint-Order Hit-Testing

Hit-testing MUST match what the user visually sees—including clips, scroll offsets, transforms, rounded corners, and Z-index portals.

### 3.1 `HitTestBehavior`
Every node carries one of three behaviors:
* **`Opaque`** (default for buttons, cards, modals): Absorbs the hit and stops propagation to sibling nodes painted behind it.
* **`Translucent`** (default for `Row`/`Column`/`Padding`): Receives events if a child hit, or lets hits pass through empty gaps to nodes behind.
* **`Ignore`** (`pointer-events: none`, e.g., tooltips, decorative badges, loading scrims): Completely invisible to hit-testing (children may optionally override, or entire subtree ignored via `IgnoreSubtree`).

### 3.2 Exact Hit-Test Algorithm (`hit_test(pos_dp) -> Vec<NodeId>`)
Returns the **Hit Path** ordered from **deepest target (index 0) up to root**, used for W3C/Flutter-style event bubbling!
1. First test `overlay_queue` in **reverse Z-order** (highest `z_index` modal/dropdown first).
2. Then walk the main tree in **reverse paint order** (`last_child → prev_sibling`).
3. At each node:
   * Transform `pos_dp` by `inverse(node.transform)` if transformed.
   * If node clips children (`overflow == Clip`), test if `pos_dp` is inside `node.world_rect` (including rounded corner SDF check `sd_rounded_box <= 0` so clicking the empty outside corner of a pill button does NOT trigger it!). If outside, skip node AND all its children.
   * Recurse on children in reverse order. If a child returned `HitResult::Absorbed`, append `self` to path and return `Absorbed`.
   * Test `self` bounds (with rounded corner SDF). If inside and `behavior != Ignore`:
     * Append `self` to path.
     * Return `Absorbed` if `Opaque`, else `PassedThrough`.

---

## 4. Pointer & Gesture State Machine

`PointerManager` maintains deterministic interaction state across frames:

* **Hover Diffing:** On every `PointerMove` (and after any scroll or layout change!), compute `new_hover_chain = hit_test(cursor_dp)`.
  * Nodes in `old_hover_chain - new_hover_chain` receive `PointerLeave` (clearing `:hover` state).
  * Nodes in `new_hover_chain - old_hover_chain` receive `PointerEnter`.
  * Set OS cursor via `photon_shell::set_cursor` from the deepest node in `new_hover_chain` that specifies a `CursorIcon`.
* **Pointer Capture (Drag Safety):**
  * On `PointerDown(button)`: find deepest `clickable/draggable` node in hit chain, store `captured_node[button] = Some(node_id)`, record `press_pos_dp`, `press_time_ns`, and detect multi-click (`click_count = 1 | 2 | 3` if within `400ms` and `4.0 dp` of previous press).
  * While `captured_node` is set, ALL `PointerMove` and `PointerUp` events route directly to `captured_node` even if the cursor leaves the widget or window! (Makes sliders, scrollbars, split panes, and text selection rock-solid.)
  * On `PointerUp`: if cursor is still inside `captured_node` and drag threshold wasn't exceeded, fire `Click { count }`. Clear `captured_node`.
* **Scroll Wheel Bubbling:** Walk `hit_test(cursor_dp)` from deepest upward until a `ScrollViewport` accepts the wheel delta (can scroll further in that direction). If a nested scroll view hits its boundary, overflow can bubble to the outer scroll view!

---

## 5. Keyboard Focus & Accessibility Tree Foundation

`FocusManager` owns keyboard routing:
* **`focused_node: NodeId`**: Single active keyboard focus target (or `INVALID`).
* **Click-to-Focus:** On `PointerDown`, walk up the hit chain for the first node with `focusable == true`; transfer focus (firing `FocusOut` on old, `FocusIn` on new). If none found, blur current focus.
* **Tab Traversal (`Tab` / `Shift+Tab`):**
  * Collect all visible, enabled, `focusable` nodes inside the active **Focus Scope** (e.g., an open Modal traps `Tab` inside itself so focus never escapes behind the backdrop!).
  * Sort by `(tab_index, tree_pre_order)` and advance/retreat circularly.
  * Automatically set `focus_visible = true` when focus moves via keyboard (showing the crisp purple focus ring!) and `false` when focused via mouse click (matching modern desktop UX).
* **Keyboard Event Dispatch:**
  1. **Capture Phase** (Root → Target): Allows global shortcuts (`Ctrl+K`, `F12` DevTools, `Escape` close modal) to intercept before widgets.
  2. **Target Phase** (`focused_node`): e.g., `TextField` handles typing/arrows/Ctrl+C/V.
  3. **Bubble Phase** (Target → Root): Unhandled keys bubble up to parent containers.

---

## 6. 120fps Animation Engine (`photon_scene::anim`)

### 6.1 Analytical Damped Harmonic Oscillator (Springs)
Never use Euler integration (`v += a * dt; x += v * dt`) for UI springs—Euler explodes or drifts on frame drops! Use the **closed-form analytical solution** to $m x'' + c x' + k (x - x_{\text{target}}) = 0$:

Given `SpringParams { stiffness: k, damping: c, mass: m }`, initial displacement $x_0 = x - x_{\text{target}}$, initial velocity $v_0$, and step $\Delta t$:
* Undamped angular frequency: $\omega_0 = \sqrt{k / m}$
* Damping ratio: $\zeta = \frac{c}{2 \sqrt{k \cdot m}}$
* **Underdamped ($\zeta < 1$, snappy bounce):**
  * $\omega_d = \omega_0 \sqrt{1 - \zeta^2}$
  * $A = x_0$, $B = (v_0 + \zeta \omega_0 x_0) / \omega_d$
  * $x(\Delta t) = x_{\text{target}} + e^{-\zeta \omega_0 \Delta t} (A \cos(\omega_d \Delta t) + B \sin(\omega_d \Delta t))$
* **Critically Damped ($\zeta = 1$, fastest settle with zero overshoot — UI default!):**
  * $A = x_0$, $B = v_0 + \omega_0 x_0$
  * $x(\Delta t) = x_{\text{target}} + e^{-\omega_0 \Delta t} (A + B \Delta t)$
* **Overdamped ($\zeta > 1$, heavy smooth settle):**
  * $r_{1,2} = -\omega_0 (\zeta \mp \sqrt{\zeta^2 - 1})$
  * Exact bi-exponential decay.
* **Settling Check:** When $|x - x_{\text{target}}| < 0.001$ AND $|v| < 0.001$, snap `x = target`, `v = 0`, and mark animation **inactive** so the engine returns to **0% idle CPU**!

### 6.2 Standard Spring Presets
| Preset | Stiffness ($k$) | Damping ($c$) | Mass ($m$) | Use Case |
|---|---|---|---|---|
| `SPRING_SNAPPY` | `420.0` | `38.0` | `1.0` | Button hover/press, Switch toggle, Tab indicator |
| `SPRING_SMOOTH` | `260.0` | `30.0` | `1.0` | Modal entrance, Drawer slide, Accordion expand |
| `SPRING_BOUNCY` | `380.0` | `22.0` | `1.0` | Notification pop-in, playful icons |
| `SPRING_STIFF` | `600.0` | `49.0` | `1.0` | Tooltip fade, instant focus ring |

### 6.3 Cubic Bézier Easings
Solve $B_x(t) = u$ via 4 Newton-Raphson iterations (with bisection fallback) to evaluate $y = B_y(t)$. Built-ins: `Linear`, `EaseIn`, `EaseOut`, `EaseInOut`, `EaseOutExpo`, `EaseOutCubic`.
