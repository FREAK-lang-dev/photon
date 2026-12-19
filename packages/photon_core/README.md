# photon_core

Layer 0 of Photon (BIBLE §2, "SHARED"): plain data and algorithms every other
package builds on. Pure FREAK, no FFI, no dependencies.

| Module | What it gives you |
|---|---|
| `f32` | `f32_round`, `f32_to_bits`, `f32_from_bits` (IEEE binary32, ties to even) |
| `math` | `Vec2`, `Vec4`, `Size`, `Point`, `Rect`, `EdgeInsets`, `CornerRadii`, `BoxConstraints`, `Mat3`; rect intersect/union/inflate/deflate, radii fit, dp/px snapping |
| `color` | packed `ColorU32` (R in bits 0..7), `Color` (sRGB floats), exact 8-bit premultiply, premul lerp, source-over, hex parse/print |
| `bytes` | `ByteReader`: bounds-checked big-endian reads with a sticky error code; little-endian put/get helpers |
| `arena` | `SlotMap`: generational handles (`index \| gen << 32`, 0 = null), LIFO free list, ABA-safe reuse |
| `bump` | `FrameArena`: aligned bump allocation with O(1) `frame_reset` |
| `utf8` | strict UTF-8 decode/encode (word and ByteBuffer), UAX #29 grapheme boundaries |
| `abi` | byte-exact encoders for `QuadInstance` (128 bytes), push constants, `Handle`, `ColorU32`; `abi_self_check()` runs the docs/08 assertions |

How the spec's Rust-style types map onto FREAK 0.16.1 (handles as ints, SoA
columns instead of `SlotMap<T>`, sticky errors) is in
[docs/09_FREAK_016_DIALECT.md](../../docs/09_FREAK_016_DIALECT.md).

```sh
cd packages/photon_core
freak test        # LLVM backend
freak test --c    # C backend
```
