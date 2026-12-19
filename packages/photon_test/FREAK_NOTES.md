# FREAK 0.16.1 notes from photon_test

Gaps, traps and confirmed-working features met while writing this package.
Format: **kind** — what — workaround.

* **trap** — `err` cannot be a shape field / member name and `got` cannot be a
  binding name (both are keywords; docs/09 §4 lists them, but the member-name
  case is easy to miss for an "error" field). — Use `error_code`, `actual_px`.
* **works** — A literal `{` in a string: `"\{"` escapes it, and a lone `"{"`
  literal concatenated with `+` also works (used for JSON). Both backends.
* **works** — `fixed pilot NAME: int = ...` module constants, including `word`
  constants, can be listed in `[exports]` and imported by a path-dependency
  consumer like tasks and shapes.
* **works** — Module-level `pilot mut n: int = 0` globals, `List<int>` globals
  with `xs[i] = v` and `xs[i] += 1`, shapes nested inside shapes, `ByteBuffer`
  fields, bitwise `& | ^ << >>` (`>>` is arithmetic on negatives).
* **gap** — Shapes cannot hold `List` fields, so per-call Huffman tables live in
  module globals; the inflater is therefore not re-entrant across threads. —
  Acceptable for a single-threaded test harness; revisit with V4.
* **trap** — `int.to_num() * ratio` then `.to_int()` truncates, so
  `480000 * 0.0005` can land on 239. — Add a tiny epsilon before `to_int()`.
* **trap** — `fs::write_bytes_checked` creates files with mode 0600. Harmless for
  git (only the executable bit is tracked) but surprising for shared artifacts.
* **gap** — No `process::unset_env`. — `process::set_env(name, "")`, and the
  harness treats an empty value as unset.
* **info** — `freak test` runs each test binary with the package directory as
  the working directory; `fs::canonical_path(".")` + `fs::result_word` gives the
  absolute cwd (used for the BIBLE.md walk-up).
* **info** — `fs::make_dir` is not recursive and ignores "already exists";
  `golden_mkdir_p` creates each prefix.
* **perf** — Byte loops over `ByteBuffer.byte_at` / `write_byte` cost a few ns
  per byte: 800x600 RGBA encode ~16 ms, stored-block decode ~30 ms, a
  dynamic-Huffman 800x600 decode ~120 ms (LLVM; C backend similar).
