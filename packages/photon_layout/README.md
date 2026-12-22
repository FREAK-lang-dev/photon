# photon_layout

Layer 4 of Photon (BIBLE §2): the flat-arena layout engine of
[docs/04](../../docs/04_LAYOUT_ENGINE.md). Pure FREAK, depends only on
`photon_core`. Constraints go down, sizes go up, the parent sets positions.

| Module | What it gives you |
|---|---|
| `constraints` | `BoxConstraints` algebra on `photon_core::BoxConstraints`: `bc_tight`, `bc_loose`, `bc_tight_for`, `bc_deflate`, `bc_constrain`, `bc_enforce`, `bc_loosen`, `bc_is_tight`, `bc_sanitize`, `bc_text` |
| `tree` | `LayoutTree` on a `SlotMap`: NodeId links (parent, first/last child, prev/next sibling) as struct-of-arrays columns; `insert_before` / `append_child` / `remove_child` / `destroy_subtree`; depth; dirty marking; every per-kind setter; result getters |
| `measure` | the `TextMeasurer` seam: a measurer id per TextLeaf + `text_measure_dispatch`; `MEASURER_FIXED` is the deterministic test measurer |
| `layout` | the solver: `layout_root`, `flush_layout`, `scroll_set_offset`, relayout boundaries, the measure cache, structured diagnostics |
| `dump` | `dump_ascii(tree, root)` in the docs/04 §6 format and `layout_snapshot_matches` (prints a diff on mismatch) |

```freak
use photon_layout::{layout_tree_new, box_new, row_new, append_child, add_sized, add_text, layout_root, dump_ascii}

pilot t = layout_tree_new()
pilot root = box_new(t)
pilot row = row_new(t)
append_child(t, root, row)
add_sized(t, row, 50.0, 30.0)
add_text(t, row, "hello world")
layout_root(t, root, 400.0, 300.0)
say dump_ascii(t, root)
-- [0:1] Box [B] c=(400..400, 300..300) -> sz=(400.0, 300.0) @(0.0, 0.0)
--   [1:1] Flex(Row) [B] c=(400..400, 300..300) -> sz=(400.0, 300.0) @(0.0, 0.0)
--     [2:1] Box [B] c=(0..inf, 0..300) -> sz=(50.0, 30.0) @(0.0, 0.0)
--     [3:1] TextLeaf("hello world") c=(0..inf, 0..300) -> sz=(88.0, 16.0) @(50.0, 0.0)
```

## Primitives

* **Box**: explicit width/height (px or percent of a bounded max), min/max
  limits, aspect ratio (Flutter's `RenderAspectRatio` rules), padding,
  alignment (which also loosens the child). Several children overlay.
* **Flex** (`row_new` / `column_new`): main alignment (start, center, end,
  space-between/around/evenly), cross alignment (start, center, end,
  stretch, baseline for rows), main size min/max, gap, `flex_grow` with
  tight/loose fit, `flex_shrink`.
* **Stack + Positioned**: non-positioned children sized loosely and aligned;
  positioned children anchored by any of left/top/right/bottom/width/height.
* **Wrap**: runs along either axis with spacing, run spacing, alignment
  within a run, run alignment and cross alignment.
* **TextLeaf**: height-for-width through the measurer seam, cached on
  (text revision, exact max width).
* **ScrollViewport** (V, H or both): unbounded content along the scroll
  axis, tight across it, `scroll_offset` clamped to the content,
  `content_size` recorded; scrolling is paint-only (no relayout).

## Relayout boundaries

A node is its own boundary when it is the root, its constraints are tight,
its parent does not use its size (bounded-viewport content, a left+top
Positioned child) or it is sized by its parent (a Box whose own resolved
constraints are tight, e.g. a fixed-size card, or a viewport bounded on both
axes). `mark_needs_layout` climbs to the nearest boundary and queues it;
`flush_layout` runs queued boundaries top-down by depth with their cached
constraints. `layout_node` skips any clean node whose constraints did not
change. Every node counts its layouts (`node_layout_count`) for tests.

## Choices beyond docs/04 (all tested)

* One live `LayoutTree` per process: the columns are module globals
  (0.16.1 shapes cannot own Lists); `layout_tree_new()` resets them.
* Margin works on every node (the parent offers deflated constraints and
  sees size + margin). Padding works on every kind except ScrollViewport.
* `flex_shrink` defaults to 0 (Flutter: rigid); a positive factor gives
  back overflow weighted by `shrink * natural main size` (CSS). A child that
  reaches 0 freezes there and the others absorb the rest.
* Baseline: TextLeaf = first-line ascent; Box/Stack = first child with one;
  Row = max ascent when baseline-aligned, else the highest child baseline;
  Column = first child with one. A child with no baseline aligns its
  bottom edge (CSS). Baseline cross alignment on a Column acts as start.
* A baseline-aligned Row flags the children whose baselines it read
  (`FLAG_BASELINE_USED`, down the chain the baseline came from); a change
  under such a child climbs past it even if it is a boundary, so the Row
  re-places its children (Flutter does this through its baseline cache).
* A Positioned child anchored right/bottom or by alignment is laid out with
  `parent_uses_size = true` (its position depends on its size); left+top
  anchored children are boundaries as docs/04 §5.3 says.
* A Stack with only positioned children takes `constraints.biggest()`; an
  unbounded axis falls back to the minimum and logs `UnboundedStackError`.
* Unbounded `flex_grow`, percent sizes and aspect ratios log a structured
  diagnostic (`layout_diag_*`; `layout_diag_set_print(true)` prints them)
  and fall back to the intrinsic size. Sizes are always finite.
* Setters sanitize NaN / negative / infinite lengths to 0 (docs/07 §6.2), so
  the hot path never checks.

## Tests and benchmark

```sh
cd packages/photon_layout
freak test        # LLVM backend
freak test --c    # C backend
freak build bench/layout_bench.fk --opt=3 -o /tmp/layout_bench && /tmp/layout_bench
```

83 snapshot assertions (`tests/*_test.fk`, every expected dump derived by
hand in the comment above it), the relayout-boundary proof
(`tests/boundary_test.fk`), tree/constraint unit tests and torture cases.
The benchmark builds a 5,003-node tree (100 fixed-size cards of 50 nodes in
a scrolling column); on a 2.1 GHz Xeon (LLVM, `--opt=3`) a full layout
(every node dirty, measure caches warm) takes about 0.95-1.0 ms median
(target < 1.5 ms), the very first layout including measuring 2,000 texts
1.4-3.4 ms, and a single-boundary text edit about 2.5 us (target < 50 us),
10 us with the whole 50-node card dirty. The C backend is within ~10%.
