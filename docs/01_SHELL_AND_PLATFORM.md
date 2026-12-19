# 01 — Platform Shell & OS Bedrock (`photon_shell`)

> **Layer:** 1 (OS Bedrock)  
> **Dependencies:** `photon_core` ONLY  
> **External FFI (Windows):** `kernel32.dll`, `user32.dll`, `dwmapi.dll`, `imm32.dll`, `shell32.dll`  
> **Zero Wrapper Policy:** No SDL, no GLFW, no Winit. Direct OS ABI bindings in pure FREAK.

---

## 1. Purpose & Responsibility

`photon_shell` is the sole layer allowed to speak to the operating system's windowing, input, clipboard, cursor, and IME subsystems. Its job is to:
1. Create and manage one or more OS windows (both native-framed and **chromeless custom-chrome** windows).
2. Expose a raw native surface handle (`NativeWindowHandle`) that `photon_gfx` consumes to create a Vulkan `VkSurfaceKHR`.
3. Normalize messy OS event streams into a deterministic, platform-agnostic `ShellEvent` tagged union.
4. Provide zero-CPU idle blocking (`wait_events`) AND high-frequency animation polling (`poll_events`).
5. Handle Per-Monitor HiDPI scaling, UTF-8 clipboard I/O, cursor icons, and native IME composition.

---

## 2. Platform-Agnostic Abstraction (`PlatformBackend` Trait)

Every OS backend (Win32 first, Wayland/X11/Android/macOS later) implements this exact interface:

```
PlatformBackend:
  init() -> Result<Self, ShellError>
  create_window(desc: WindowDesc) -> Result<WindowId, ShellError>
  destroy_window(id: WindowId)
  
  // Event loop control
  poll_events(out: &mut Vec<ShellEvent>)          // Non-blocking (used during animations)
  wait_events(timeout_ms: u32, out: &mut Vec<ShellEvent>) // Blocking (0% idle CPU)
  wake_up()                                        // Thread-safe wake from background threads

  // Window queries & mutations
  native_handle(id: WindowId) -> NativeWindowHandle
  client_size_px(id: WindowId) -> SizeU32
  scale_factor(id: WindowId) -> f32
  set_title(id: WindowId, title_utf8: str)
  set_size_dp(id: WindowId, size: Size)
  set_min_size_dp(id: WindowId, size: Size)
  set_cursor(id: WindowId, cursor: CursorIcon)
  minimize(id: WindowId)
  toggle_maximize(id: WindowId)
  close(id: WindowId)
  set_hit_test_callback(id: WindowId, cb: HitTestRegionFn) // For chromeless drag/buttons!

  // IME & Clipboard
  set_ime_cursor_rect(id: WindowId, rect_dp: Rect)
  set_ime_enabled(id: WindowId, enabled: bool)
  clipboard_get_text() -> Result<String, ShellError>
  clipboard_set_text(text_utf8: str) -> Result<(), ShellError>

  // Monotonic timing
  now_ns() -> u64
```

### `WindowDesc` Configuration
```
WindowDesc:
  title: String
  width_dp: f32              // Default: 1280.0
  height_dp: f32             // Default: 720.0
  min_width_dp: f32          // Default: 320.0
  min_height_dp: f32         // Default: 240.0
  decorations: WindowDecorations // Native | ChromelessWithShadow | BorderlessPopup
  transparent: bool          // Enables DWM backdrop/alpha compositing
  dark_mode: bool            // Sets DWMWA_USE_IMMERSIVE_DARK_MODE = 1
  resizable: bool
  visible: bool              // Recommend creating hidden, rendering frame 0, then showing (zero white flash!)
```

> **Zero White Flash Rule:** Always create Win32 windows *without* `WS_VISIBLE`, register an empty/null background brush (`hbrBackground = 0`) so Win32 never paints a white flash, let `photon_gfx` present Frame 0, and THEN call `ShowWindow(hwnd, SW_SHOW)`.

---

## 3. Windows 10/11 Raw Win32 Specification

### 3.1 Process Initialization & HiDPI
At `Win32Backend::init()` before creating any window:
1. Call `SetProcessDpiAwarenessContext(DPI_AWARENESS_CONTEXT_PER_MONITOR_AWARE_V2)` (`-4 as isize`). Fallback to `SetProcessDPIAware()` on ancient builds.
2. Query `QueryPerformanceFrequency(&mut qpc_freq)` for nanosecond-precision monotonic timing (`now_ns = (counter * 1_000_000_000) / freq`, using 128-bit or split integer math to avoid overflow).
3. Register `WNDCLASSEXW` with:
   * `style = CS_HREDRAW | CS_VREDRAW | CS_OWNDC | CS_DBLCLKS`
   * `lpszClassName = utf16("PHOTON_WINDOW_CLASS\0")`
   * `hbrBackground = null` (eliminates GDI flicker during resize)
   * `hCursor = LoadCursorW(null, IDC_ARROW)`
   * `lpfnWndProc = photon_wnd_proc`

### 3.2 Chromeless Window Chrome (The Right Way on Windows 10/11)
Making a custom chromeless window that still has **native DWM drop shadows, Aero Snap, Win11 Snap Layouts, smooth resize handles, and correct maximize bounds (without covering the taskbar)** requires these exact Win32 mechanics:

1. **Window Style:** Still use `WS_OVERLAPPEDWINDOW` (`WS_THICKFRAME | WS_CAPTION | WS_SYSMENU | WS_MINIMIZEBOX | WS_MAXIMIZEBOX`). Do **NOT** use `WS_POPUP` (which kills shadows, snap animations, and taskbar behavior).
2. **`WM_NCCALCSIZE` (when `wParam == 1`):**
   * Cast `lParam` to `*mut NCCALCSIZE_PARAMS`.
   * If the window is currently maximized (`IsZoomed(hwnd) != 0`), inset `rgrc[0]` by the system resize frame thickness (`GetSystemMetricsForDpi(SM_CXFRAME, dpi) + GetSystemMetricsForDpi(SM_CXPADDEDBORDER, dpi)`) on all 4 sides so maximized content doesn't bleed off-screen or under the taskbar.
   * If NOT maximized, leave `rgrc[0]` untouched (or keep a 1px top border only on Win10 if needed; on Win11 `DwmExtendFrameIntoClientArea` with `MARGINS { 0, 0, 1, 0 }` restores the native rounded corners and drop shadow cleanly!).
   * Return `0` to tell Windows the entire window rect is client area.
3. **DWM Attributes (`dwmapi.dll`):**
   * `DwmSetWindowAttribute(hwnd, DWMWA_USE_IMMERSIVE_DARK_MODE (20), &1u32, 4)`
   * On Windows 11 (build >= 22000): `DwmSetWindowAttribute(hwnd, DWMWA_WINDOW_CORNER_PREFERENCE (33), &DWMWCP_ROUND (2), 4)`
   * Call `DwmExtendFrameIntoClientArea(hwnd, &MARGINS { 0, 0, 1, 0 })` on creation and `WM_DWMCOMPOSITIONCHANGED`.
4. **`WM_NCHITTEST` (Resize + Drag + Snap Layouts):**
   * Convert `(GET_X_LPARAM(lParam), GET_Y_LPARAM(lParam))` from screen coordinates to client coordinates via `ScreenToClient`.
   * Check 8-pixel (scaled by DPI) outer resize border first (if not maximized): return `HTTOPLEFT`, `HTTOPRIGHT`, `HTBOTTOMLEFT`, `HTBOTTOMRIGHT`, `HTTOP`, `HTBOTTOM`, `HTLEFT`, `HTRIGHT`.
   * Otherwise invoke `hit_test_callback(client_pos_dp) -> WindowHitRegion`:
     * `Client` → `HTCLIENT` (interactive widgets, buttons, text fields)
     * `TitleBarDrag` → `HTCAPTION` (enables native OS window dragging, double-click maximize, and Aero Shake!)
     * `MaximizeButton` → `HTMAXBUTTON` (triggers Windows 11 Snap Layout hover flyout automatically!)
     * `MinimizeButton` → `HTMINBUTTON`
     * `CloseButton` → `HTCLOSE`

### 3.3 Live Modal Resize Loop Fix
On Windows, dragging a window border enters a modal Win32 loop inside `DefWindowProcW`, starving the main event loop until the user releases the mouse.
* **Fix:** Handle `WM_ENTERSIZEMOVE` (set a 8ms `SetTimer(hwnd, RESIZE_TIMER_ID, 8, null)`), `WM_TIMER` / `WM_SIZE` (invoke an optional `on_live_resize` tick callback that immediately re-layouts and presents a frame), and `WM_EXITSIZEMOVE` (`KillTimer`). This guarantees butter-smooth 120fps resizing with zero black/stretched edges.

### 3.4 Scale Factor & `WM_DPICHANGED`
* Query initial DPI via `GetDpiForWindow(hwnd)`. `scale_factor = (dpi as f32) / 96.0`.
* On `WM_DPICHANGED`:
  * New DPI is `HIWORD(wParam)`.
  * `lParam` points to the OS-suggested `RECT`. Apply it immediately via `SetWindowPos(hwnd, null, r.left, r.top, r.right - r.left, r.bottom - r.top, SWP_NOZORDER | SWP_NOACTIVATE)`.
  * Emit `ShellEvent::ScaleChanged { window, scale_factor }`.

### 3.5 Raw Input & Keyboard Normalization
* **Mouse:**
  * `WM_MOUSEMOVE`: Track `mouse_inside` via `TrackMouseEvent(TME_LEAVE)` to synthesize `ShellEvent::PointerLeave`. Extract coordinates with signed `i16` casts (`(lParam & 0xFFFF) as i16 as f32`)—**CRITICAL BUG TRAP:** never cast to `u16`, because dragged coordinates outside the top/left edge are negative!
  * `WM_LBUTTONDOWN` / `RBUTTONDOWN` / `MBUTTONDOWN` / `XBUTTONDOWN`: Call `SetCapture(hwnd)` on press and `ReleaseCapture()` when all buttons are released so drags continue smoothly outside the window.
  * `WM_MOUSEWHEEL` / `WM_MOUSEHWHEEL`: `delta = (GET_WHEEL_DELTA_WPARAM(wParam) as f32) / 120.0`. Multiply by standard line scroll step (`48.0 dp`, or query `SPI_GETWHEELSCROLLLINES`).
* **Keyboard:**
  * Translate Win32 Virtual Keys (`VK_*`) + Extended Key flag (`(lParam >> 24) & 1`) + Scan Code (`(lParam >> 16) & 0xFF`) into canonical `KeyCode` enum (physical key location) AND `LogicalKey`.
  * Read live modifier mask via `GetKeyState` (`Shift`, `Ctrl`, `Alt`, `Meta/Win`).
  * `WM_CHAR` / `WM_SYSCHAR`: Handle UTF-16 **surrogate pairs**! If code unit is in `0xD800..=0xDBFF`, store in `pending_high_surrogate` and combine with the next `0xDC00..=0xDFFF` unit into a full Unicode scalar (`u32`) before emitting `ShellEvent::TextInput { codepoint }`. Filter out control characters (`< 0x20` and `0x7F`) which are handled by `KeyDown`.
* **IME (`imm32.dll`):**
  * `WM_IME_STARTCOMPOSITION`: Emit `ImeEvent::Start`. Call `ImmGetContext(hwnd)` + `ImmSetCompositionWindow` + `ImmSetCandidateWindow` using the last `set_ime_cursor_rect` physical coordinates so the CJK/accent candidate popup appears right under the caret.
  * `WM_IME_COMPOSITION`:
    * If `lParam & GCS_COMPSTR != 0`: fetch UTF-16 composition string + cursor offset (`GCS_CURSORPOS`), convert to UTF-8, emit `ImeEvent::Preedit { text, cursor_bytes }`.
    * If `lParam & GCS_RESULTSTR != 0`: fetch committed UTF-16 string, convert to UTF-8, emit `ImeEvent::Commit { text }`.
  * `WM_IME_ENDCOMPOSITION`: Emit `ImeEvent::End`.

### 3.6 Minimize Edge Case (`0x0` Client Rect)
When a Windows window is minimized, `WM_SIZE` fires with `wParam == SIZE_MINIMIZED` and `width = 0, height = 0`.
* `photon_shell` MUST emit `ShellEvent::Resized { width_px: 0, height_px: 0, minimized: true }`.
* `photon_gfx` MUST pause rendering (do NOT attempt to create a `0x0` Vulkan swapchain, which is a fatal Vulkan spec violation).

### 3.7 Clipboard (UTF-8 ↔ UTF-16)
* **Write:** Convert UTF-8 → null-terminated UTF-16 → `GlobalAlloc(GMEM_MOVEABLE, bytes)` → `GlobalLock` → `memcpy` → `GlobalUnlock` → `OpenClipboard(hwnd)` → `EmptyClipboard()` → `SetClipboardData(CF_UNICODETEXT, hmem)` → `CloseClipboard()`.
* **Read:** `OpenClipboard(hwnd)` → `GetClipboardData(CF_UNICODETEXT)` → `GlobalLock` → convert UTF-16 → UTF-8 (normalizing `\r\n` → `\n`) → `GlobalUnlock` → `CloseClipboard()`.

### 3.8 Thread-Safe Wakeup
`wake_up()` calls `PostMessageW(primary_hwnd, WM_APP + 1, 0, 0)` (safe from any background worker or hot-reload file-watcher thread) to unblock `WaitMessage()` immediately.

---

## 4. Future Backend Blueprints (Same Trait, Zero Upper-Layer Changes)

### 4.1 Linux Wayland (`photon_shell::wayland`, Phase 7)
* Pure-FREAK client speaking the Wayland binary wire protocol directly over `$XDG_RUNTIME_DIR/$WAYLAND_DISPLAY` Unix domain socket (zero `libwayland-client.so` required, or thin FFI to `libwayland-client` for `vkCreateWaylandSurfaceKHR`).
* Protocols required: `wl_registry`, `wl_compositor`, `wl_surface`, `xdg_wm_base`, `xdg_surface`, `xdg_toplevel`, `wl_seat` (pointer/keyboard), `wp_fractional_scale_v1`, `zwp_text_input_v3`.
* Surface handle: `NativeWindowHandle::Wayland { display, surface }`.

### 4.2 Android NDK (`photon_shell::android`, Phase 7)
* Hooks `ANativeActivity_onCreate`, `ALooper_pollOnce`, `AInputQueue`, and `ANativeWindow`.
* Translates multi-touch `AMOTION_EVENT_*` into `ShellEvent::Touch { id, phase, pos_dp }`.
* Surface handle: `NativeWindowHandle::Android { native_window }`.

---

## 5. `photon_shell` Verification Tests

1. **UTF-16 ↔ UTF-8 Codec Unit Tests:** Roundtrip ASCII, Romanian diacritics (`ăâîșțĂÂÎȘȚ`), 4-byte emoji surrogate pairs (`🚀🔥`), invalid lone surrogates replaced with `U+FFFD`.
2. **Coordinate Sign Test:** Simulated negative `lParam` (`-120, -45`) decodes to `(-120.0, -45.0)`, NOT `(65416.0, 65491.0)`.
3. **Interactive Smoke Test (`examples/01_shell_smoke`):** Creates chromeless window, verifies `scale_factor > 0.0`, verifies clipboard roundtrip, verifies `wake_up()` unblocks `wait_events()` in `< 2ms` from a spawned thread.
