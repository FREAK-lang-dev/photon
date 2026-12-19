# 09 — Writing Photon in FREAK 0.16.1 (the shipping dialect)

> **Document role:** How the Rust-flavoured contracts in `BIBLE.md` and `docs/01`–`08` map onto the FREAK compiler that ships today (0.16.1 "Afterburner", the V3.5 front end). The contracts stay authoritative for *behaviour and byte layouts*; this file says how each one is spelled until V4 lands generics, `@repr(C)` shapes and FFI callbacks. When V4 ships, this file shrinks and the code moves closer to the spec's notation.

## 1. Toolchain

* Compiler: FREAK **0.16.1** release (`freak-linux-x64.tar.gz` from the Freak-lang GitHub release). Every package must pass `freak test` (LLVM) **and** `freak test --c` (C backend).
* Each package under `packages/` is a Hangar library (`kind = "lib"`) with its own `hangar.toml`, `[modules]`, `[exports]` and `[tests]`. Packages depend on each other with path dependencies: `photon_core = { path = "../photon_core" }`.
* `tools/test_all.sh [--c]` runs every package suite in dependency order.

## 2. Type mapping

| Spec type | FREAK 0.16.1 spelling | Notes |
|---|---|---|
| `f32` | `num` (f64) | Values are rounded to f32 only where bytes leave the process: ABI encoders (`photon_core::abi`), GPU uploads. `photon_core::f32` has `f32_round`, `f32_to_bits`, `f32_from_bits`. |
| `u8`/`u16`/`u32`/`i16`/`i32`/`u64` | `int` (i64) | Masks are explicit: `x & 0xFFFFFFFF`. Bitwise ops `& \| ^ << >>` exist since 0.16.1. |
| `bool` | `bool` | |
| `Handle { index: u32, gen: u32 }` | `int` packed as `index \| (gen << 32)` | Same bytes as the contract on little-endian (index at offset 0, gen at offset 4). `0` = INVALID (gen 0). Typed ids (`NodeId`, `SignalId`, ...) are plain `int`s named with the `Id` suffix. |
| `ColorU32 { packed: u32 }` | `int` | Bits 0..7 R, 8..15 G, 16..23 B, 24..31 A (matches GLSL `unpackUnorm4x8`). |
| Small value structs (`Vec2`, `Rect`, `EdgeInsets`, `CornerRadii`, `BoxConstraints`, `Mat3`, `Color`) | `shape` with `num` fields | Shapes are references: copy with a constructor when you need a value copy. |
| `Vec<T>` / `Slice<T>` | `List<int>` / `List<num>` / `List<Shape>` in locals and module globals; `ByteBuffer` inside shapes | 0.16.1 shapes cannot hold a `List` field and lists cannot nest. |
| `SlotMap<T>` | `SlotMap` slot allocator (generations + free list) **plus struct-of-arrays columns** owned by the arena module | See §3. No generics in 0.16.1. |
| `Option<T>` / `nobody` | sentinel (`0` handle, `-1` index) or a `*_ok` flag | |
| `Result<T, E>` / typed errors | sticky error code on the reader/decoder shape (`err: int`, constants `*_ERR_*`) + `*_error_text(code)` | Never panic on malformed input. |
| traits (`PlatformBackend`, `TextMeasurer`) | a shape of plain data + a `kind` int switch, or module-level dispatch tasks | Revisit with V4 doctrines. |
| `@repr(C)` structs crossing FFI/GPU | encoded byte-for-byte into a `ByteBuffer` (or `ffi::write_*` into mapped memory in `photon_gfx`) by an encoder with named `*_OFF_*` offset constants | `photon_core::abi` owns the offsets and their assertion suite. |

## 3. Arenas: slot allocator + columns

`photon_core::arena::SlotMap` hands out generational handles and validates them; it does not store payloads. The owning module keeps one column per field, indexed by `handle_index(id)`:

```freak
-- photon_layout (sketch)
pilot mut ln_parent: List<int> = []
pilot mut ln_width: List<num> = []

task node_new(tree: SlotMap) -> int {
    pilot id = slot_insert(tree)
    pilot i = handle_index(id)
    repeat while ln_parent.length() <= i {
        ln_parent.push(0)
        ln_width.push(0.0)
    }
    ln_parent[i] = 0
    ln_width[i] = 0.0
    give back id
}
```

This is the flat, cache-friendly layout the bible asks for (§1.2, §5.1), spelled as struct-of-arrays. Always check `slot_contains(map, id)` before indexing a column with a handle that may be stale.

## 4. Language traps worth knowing (0.16.1)

* Shape fields cannot be `List`s; `ByteBuffer` fields are fine. Module-level `pilot mut xs: List<T> = []` globals are fine.
* `ByteBuffer.write_*` always append; `seek` moves only the read position. Random-access writes use `set_byte(i, v)`; random reads use `byte_at(i)`.
* `word.substring(start, LENGTH)` (not end), byte-based `length()`.
* No exponent float literals (`1e-3` fails): write `0.001`.
* `std::math` has `pow`, `sqrt`, `floor`, `ceil`, `sin`, `cos`, `tan`; no `exp`/`log`/`erf` yet (write series in pure FREAK when needed).
* Names that are keywords and cannot be used as identifiers: `max min done got ok check err move copy as in on back me form final result times some or route only plus repeat`.
* `{x}` inside a string literal is interpolation; write `"{\""` style or concatenate.
* `num.to_int()` truncates toward zero; `int / int` truncates toward zero; `%` keeps the dividend's sign.
* Mutable module globals (`pilot mut`) cannot be listed in `[exports]`; export a getter task instead (`utf8_decoded_len()`). `fixed pilot` constants export fine.
* A `word` is always valid UTF-8 without NUL bytes: `ByteBuffer.to_word()` on anything else does not give you those bytes back. Raw byte work (files, clipboard, IME) stays in `ByteBuffer`.
* `std::test::test_assert_int(name, expected, actual)` prints its 2nd argument as "expected"; equality is symmetric, so only the failure message depends on the order.
* `err` cannot be a field name and `got` cannot be a binding name.
* A library package must declare at least one `[modules]` entry, and a module's `use self::x` imports must be listed above it.
* No FFI callbacks into FREAK yet (`docs/native-ffi.md` in Freak-lang): a Win32 `WndProc` needs either the upstream callback feature or a tiny C trampoline. Tracked for Phase 1A.
* Assigning an empty literal to a typed module global (`xs = []` where `pilot mut xs: List<int>`) fails type checking ("cannot assign List<word> to List<int>"): the literal is not typed from the target. Bind a typed local first: `pilot e: List<int> = []` then `xs = e`. (`photon_layout::tree::layout_tree_new`.)
* Module globals (`pilot mut`, including `List`s) imported with `use self::mod::{name}` from another module of the same package are shared, readable and writable there. `photon_layout` relies on this: `layout`/`dump` index the columns owned by `tree`. One consequence of column globals: a package holds ONE live arena per process (`layout_tree_new()` resets the columns).
* `freak build <file>` inside a package refuses a source that is not declared under `project.entry`, `[modules]` or `[tests]` ("Package binding error"). Declare a benchmark under `[tests]` (it then also runs in `freak test`, so it must assert correctness only, never timings) and build it with `freak build bench/x.fk --opt=3 -o OUT`.
* Monotonic time: `time::monotonic_ns()` (int nanoseconds, `CLOCK_MONOTONIC`) works on LLVM and C; `time::now_ms()` is wall-clock milliseconds.
* Perf (LLVM, 2.1 GHz Xeon): a `List<num>` global index costs a few ns; a shape allocation about 70 ns. Hot loops (layout) pass numbers and write results into columns instead of returning shapes.

## 5. Tests

* One test program per `[tests]` entry, `task main()` with `std::test::{test_assert, test_assert_int, test_assert_word}`. A suite stops at its first failed assert.
* Golden files live in the repo's `golden/`; artifacts go to `test_out/` (ignored by git).
* `PHOTON_UPDATE_GOLDENS=1` is the only way a golden is (re)written.
