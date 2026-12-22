# 04 — Flat-Arena Layout Engine & Box Constraints (`photon_layout`)

> **Layer:** 4 (Layout Solver)  
> **Dependencies:** `photon_core`, `photon_type` (via `TextMeasurer` trait ONLY)  
> **Zero OS / GPU Coupling:** Compiles and runs 100% deterministically in headless CPU mode.

---

## 1. Flutter's Layout Law (Adapted for Zero-GC Arenas)

Photon implements Flutter's exact single-pass $O(N)$ layout protocol:
> **Constraints go down. Sizes go up. Parent sets position.**

1. Parent computes `BoxConstraints { min_w, max_w, min_h, max_h }` and calls `layout_node(tree, child_id, constraints)`.
2. Child measures itself (and recurses on its own children if any) and returns a finite `Size { w, h }` strictly clamped within `[min_w..max_w, min_h..max_h]`.
3. Parent sets `child.offset = Point { x, y }` relative to the parent's top-left corner.
4. A child **NEVER** reads its parent's size, **NEVER** sets its own `(x, y)` offset, and **NEVER** returns `NaN`, negative dimensions, or `INFINITY`.

---

## 2. Borrow-Checker-Safe Arena Data Structure (`LayoutTree`)

No heap-allocated child `Vec`s. No parent `&mut` aliasing. Every node lives inside a single `SlotMap<LayoutNode>` with an **intrusive doubly-linked sibling list**:

```
LayoutNode:
  // Intrusive Tree Links (all 64-bit generational NodeIds; NodeId::INVALID == null)
  parent: NodeId
  first_child: NodeId
  last_child: NodeId
  prev_sibling: NodeId
  next_sibling: NodeId
  child_count: u32
  depth: u16                   // Root = 0; used to sort dirty relayout boundaries top-down!

  // Layout Configuration
  kind: LayoutKind             // Box | Flex | Stack | Wrap | TextLeaf | ScrollViewport | Custom
  config: LayoutConfig         // Union/enum of per-kind props (padding, gap, flex, align, etc.)

  // Cached Input / Output State
  last_constraints: BoxConstraints
  computed_size: Size          // Output size in logical dp
  offset: Point                // Relative to parent top-left in logical dp
  world_rect: Rect             // Absolute window-space rect (populated in post-layout/scene pass)

  // Dirty Flags & Flutter Optimization
  flags: NodeFlags             // DIRTY_LAYOUT | DIRTY_PAINT | DIRTY_SUBTREE_PAINT | IS_RELAYOUT_BOUNDARY
  relayout_boundary: NodeId    // Nearest ancestor (or self) that is a relayout boundary
  layout_pass_count: u64       // Diagnostic counter incremented every time perform_layout runs (used in tests!)
```

### Tree Mutation Invariants
* `append_child(parent, child)`, `insert_before(parent, child, before)`, `remove_child(parent, child)` execute in **$O(1)$** pointer-free index swaps, update `child_count`, recursively refresh `depth` on attached subtrees, and call `mark_needs_layout(parent)`.
* `destroy_subtree(root)` walks children post-order, freeing every `NodeId` slot in `SlotMap` (incrementing `gen` so stale handles immediately fail) with zero leaks.

---

## 3. `BoxConstraints` Algebra & Sanitization

```
BoxConstraints:
  min_w: f32   // >= 0.0, finite
  max_w: f32   // >= min_w, may be f32::INFINITY (unbounded)
  min_h: f32   // >= 0.0, finite
  max_h: f32   // >= min_h, may be f32::INFINITY (unbounded)
```

### Required Helper Methods
* `BoxConstraints::tight(size: Size)` → `min_w = max_w = size.w, min_h = max_h = size.h`
* `BoxConstraints::loose(size: Size)` → `min_w = 0, max_w = size.w, min_h = 0, max_h = size.h`
* `BoxConstraints::tight_for(w: Option<f32>, h: Option<f32>)`
* `is_tight() -> bool`: `min_w == max_w && min_h == max_h`
* `has_bounded_width() -> bool`: `max_w.is_finite()`
* `has_bounded_height() -> bool`: `max_h.is_finite()`
* `deflate(insets: EdgeInsets) -> BoxConstraints`:
  ```
  horiz = insets.left + insets.right
  vert  = insets.top + insets.bottom
  new_min_w = max(0.0, min_w - horiz)
  new_max_w = if max_w.is_finite() { max(new_min_w, max_w - horiz) } else { INFINITY }
  new_min_h = max(0.0, min_h - vert)
  new_max_h = if max_h.is_finite() { max(new_min_h, max_h - vert) } else { INFINITY }
  ```
* `constrain(size: Size) -> Size`:
  ```
  w = clamp(size.w, min_w, max_w)
  h = clamp(size.h, min_h, max_h)
  ```
* `enforce(parent: BoxConstraints) -> BoxConstraints`: clamps `self`'s min/max within `parent`'s min/max.

### Unbounded Constraint Guard (Flutter's Famous Assertion!)
If a child that wants to expand (e.g., `Flex` child with `flex_grow > 0` or `Box` with `width: Fill`) receives `max_w == INFINITY` (typically because it was placed directly inside a horizontal `ScrollViewport` without a fixed width), `photon_layout` MUST:
* In **Debug/Test mode**: log a loud structured layout diagnostic (`UnboundedConstraintError { node_id, axis, parent_id }`) and fall back to intrinsic/shrink-wrap size instead of producing `INFINITY` or `NaN`.
* **Invariant:** `computed_size.w.is_finite() && computed_size.h.is_finite()` MUST ALWAYS hold after `layout_node`.

---

## 4. Relayout Boundaries & Incremental Dirty Flushing

This is the single most important performance mechanism in Flutter:

### 4.1 Determining `relayout_boundary` During `layout_node(id, constraints, parent_uses_size)`
A node `id` becomes its **own relayout boundary** (`node.relayout_boundary = id`) if ANY of these hold:
1. `node.parent == NodeId::INVALID` (it is the root window node).
2. `constraints.is_tight()` (its size is completely locked by its parent—children inside cannot change its outer size).
3. `parent_uses_size == false` (e.g., a `ScrollViewport` content child, or a fixed `Positioned` child in a `Stack`).
4. `node.sized_by_parent()` is true (its size depends purely on incoming `constraints`, never on its children).

Otherwise, `node.relayout_boundary = parent.relayout_boundary`.

### 4.2 `mark_needs_layout(node_id)`
```
curr = node_id
loop:
  if curr.has_flag(DIRTY_LAYOUT): break // Already scheduled!
  curr.set_flag(DIRTY_LAYOUT)
  if curr.relayout_boundary == curr:
    dirty_boundaries.push(curr)
    break
  curr = curr.parent
  if curr == INVALID: break
```

### 4.3 `flush_layout()`
1. Sort `dirty_boundaries` ascending by `node.depth` (so if both an ancestor boundary and descendant boundary are dirty, the ancestor runs first and clears/updates the descendant cleanly—never lays out a node twice in one frame!).
2. For each `boundary_id` in `dirty_boundaries`:
   * If `boundary_id` is still alive and still has `DIRTY_LAYOUT`:
     * Call `perform_layout(boundary_id, boundary.last_constraints)`.
3. Clear `dirty_boundaries`.

### 4.4 Cache Short-Circuit Inside `layout_node`
When a parent calls `layout_node(child_id, new_constraints, parent_uses_size)`:
* If `!child.has_flag(DIRTY_LAYOUT)` AND `child.last_constraints == new_constraints`:
  * **SKIP** `perform_layout` entirely and return `child.computed_size` in $O(1)$!

---

## 5. Exact Layout Algorithms for Every Primitive

### 5.1 `Box` (Container / Padding / Margin / Sizing / Align)
Config: `width: Dimension (Auto | Px(f32) | Percent(f32))`, `height: Dimension`, `min_w/max_w/min_h/max_h`, `padding: EdgeInsets`, `align: Alignment (x: -1..1, y: -1..1)`, `aspect_ratio: Option<f32>`.
1. Resolve explicit `width`/`height` (including `Percent` against bounded parent `max_w`/`max_h`) and enforce onto incoming `constraints` → `outer_c`.
2. If `aspect_ratio` is set, lock height from width (or width from height) within `outer_c`.
3. Deflate `outer_c` by `padding` → `inner_c`.
4. If single child exists:
   * If `align` is set (loose alignment), loosen `inner_c` (`min_w = 0, min_h = 0`) before laying out child so child can shrink to its natural size and be aligned!
   * Else pass `inner_c` directly.
   * `child_size = layout_node(child, child_c, true)`.
   * `self_size = outer_c.constrain(Size { w: child_size.w + pad_h, h: child_size.h + pad_v })`.
   * Place child at `offset = Point { x: pad.left + (inner_w - child_size.w) * (align.x * 0.5 + 0.5), y: pad.top + (inner_h - child_size.h) * (align.y * 0.5 + 0.5) }`.
5. If no child: `self_size = outer_c.constrain(Size { w: pad_h, h: pad_v })`.

### 5.2 `Flex` (`Row` & `Column`)
Config: `direction: Horizontal | Vertical`, `main_align: Start | Center | End | SpaceBetween | SpaceAround | SpaceEvenly`, `cross_align: Start | Center | End | Stretch`, `main_size: Max | Min`, `gap: f32`.
Per-child `FlexChildData`: `flex_grow: f32` (default `0.0`), `flex_fit: Tight | Loose` (Flutter's `Expanded` = Tight, `Flexible` = Loose).

**Exact 3-Step Single-Pass Flex Algorithm:**
Let `main` be X for Row / Y for Column, and `cross` be the perpendicular axis.
1. **Pass 1 — Non-Flex Children (`flex_grow == 0.0`):**
   * Child constraints: `main = 0..INFINITY`, `cross = (cross_align == Stretch && c.cross_max.is_finite()) ? tight(c.cross_max) : loose(c.cross_max)`.
   * Layout each non-flex child, accumulating `allocated_main += child.main` and `max_cross = max(max_cross, child.cross)`.
   * Add total gap: `total_gaps = max(0, child_count - 1) * gap`.
2. **Pass 2 — Flex Children (`flex_grow > 0.0`):**
   * Compute `free_space = max(0.0, c.main_max - allocated_main - total_gaps)`. (If `c.main_max` is infinite, emit unbounded-flex diagnostic and treat `free_space = 0.0`.)
   * Sum `total_flex = sum(child.flex_grow)`.
   * For each flex child:
     * `share = free_space * (child.flex_grow / total_flex)`.
     * Child `main` constraint: `tight(share)` if `FlexFit::Tight`, else `0.0..share`.
     * Layout child, accumulate `allocated_main += child.main`, `max_cross = max(max_cross, child.cross)`.
3. **Pass 3 — Final Size & Child Positioning:**
   * `actual_main = if main_size == Max && c.main_max.is_finite() { c.main_max } else { allocated_main + total_gaps }`.
   * `self_size = c.constrain(from_axes(actual_main, max_cross))`.
   * Compute remaining free space `rem = max(0.0, self_main - allocated_main - total_gaps)` and distribute leading/between offsets according to `main_align` (`Start`, `Center`, `End`, `SpaceBetween`, `SpaceAround`, `SpaceEvenly`).
   * Position every child along `main` (advancing by `child.main + gap + between_space`) and `cross` (`Start=0`, `Center=(self_cross - child.cross)/2`, `End=self_cross - child.cross`, `Stretch=0`).

### 5.3 `Stack` & `Positioned`
* **Non-positioned children:** Laid out with `constraints.loosen()`. Stack's size is `constraints.constrain(max bounding box of all non-positioned children)` (or `constraints.biggest()` if all children are positioned).
* **Positioned children** (`top/right/bottom/left/width/height: Option<f32>`):
  * If both `left` and `right` are set: `child_w = tight(stack_w - left - right)`.
  * If `width` is set: `child_w = tight(width)`. Else `loose(stack_w)`.
  * Same for `top`/`bottom`/`height`.
  * Layout positioned child with `parent_uses_size = false` (making it an automatic Relayout Boundary!).
  * Place at `(left ?? (stack_w - right - child.w), top ?? (stack_h - bottom - child.h))`.

### 5.4 `Wrap`
* Iterates children with `constraints.loosen()`.
* Places child on current run if `run_main + (if run_count > 0 { spacing } else { 0 }) + child.main <= max_main`.
* Otherwise wraps to next run (`cross_cursor += run_cross + run_spacing`, reset `run_main = 0`).
* Aligns runs according to `alignment` and `cross_axis_alignment`.

### 5.5 `TextLeaf`
* Calls `text_measurer.layout_paragraph(text_handle, style, max_width = constraints.max_w)`.
* Caches the resulting `ParagraphLayout` (keyed by `(text_revision, max_w)` — the exact width, since any rounding can cross a line-break threshold) so identical constraints don't re-shape!
* Returns `constraints.constrain(paragraph.bounding_size)`.

### 5.6 `ScrollViewport`
Config: `axis: Vertical | Horizontal | Both`, `scroll_offset: Vec2`.
1. Own viewport size: `viewport_size = constraints.biggest_finite()` (fills bounded parent; falls back to content size if parent is unbounded).
2. Child constraints: along scroll axis pass `(min = viewport_axis, max = INFINITY)` (or `(0.0, INFINITY)` depending on `fill_viewport`); along cross axis pass `tight(viewport_cross)`.
3. Layout single content child with `parent_uses_size = false` (Relayout Boundary!).
4. Record `content_size = child.computed_size`.
5. Clamp `scroll_offset` to `[0.0 .. max(0.0, content_size - viewport_size)]`.
6. Set `child.offset = Point { x: -scroll_offset.x, y: -scroll_offset.y }`.

> **Virtualized `ListView` Note:** `ListView` sits inside `ScrollViewport` (or uses a custom `VirtualListLayout` kind) that takes `item_count: usize`, `estimated_item_height: f32`, and `viewport_rect`. It only mounts/layouts items overlapping `[scroll_y - overscan .. scroll_y + viewport_h + overscan]` (typically 15–30 DOM nodes for a 100,000-row list!).

---

## 6. Deterministic ASCII Tree-Dump Format (For Agent Verification)

`LayoutTree::dump_ascii(root_id)` MUST emit exact, deterministic, diffable text like this:

```text
[0:1] Box(root) [B] c=(1280..1280, 720..720) -> sz=(1280.0, 720.0) @(0.0, 0.0)
  [1:1] Flex(Column, gap=12) c=(1280..1280, 720..720) -> sz=(1280.0, 720.0) @(0.0, 0.0)
    [2:1] Box(TitleBar) [B] c=(1280..1280, 40..40) -> sz=(1280.0, 40.0) @(0.0, 0.0)
      [3:1] TextLeaf("PHOTON") c=(0..1264, 0..40) -> sz=(74.5, 19.0) @(16.0, 10.5)
    [4:1] Flex(Row, gap=16) c=(1280..1280, 668..668) -> sz=(1280.0, 668.0) @(0.0, 52.0)
      [5:1] Box(Sidebar) [B] c=(240..240, 668..668) -> sz=(240.0, 668.0) @(0.0, 0.0)
      [6:1] ScrollViewport(V, off=0.0) [B] c=(1024..1024, 668..668) -> sz=(1024.0, 668.0) @(256.0, 0.0)
```
Legend: `[index:gen]`, `[B]` = is relayout boundary, `c=(min_w..max_w, min_h..max_h)`, `-> sz=(w, h)`, `@(offset_x, offset_y)`.
