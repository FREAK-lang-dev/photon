# 08 — Canonical Struct Contracts, Memory Layouts & FFI ABI

> **Document Role:** Frozen Cross-Module Interface Contract.  
> **Rule:** Every struct in this file MUST match byte-for-byte across all FREAK packages, GLSL shaders, Win32 FFI, Vulkan 1.3 FFI, and Hot-Reload DLL boundaries.

---

## 1. Core Handles & Geometry (`photon_core`)

### 1.1 Generational Handle (8 bytes, `align(4)` or `align(8)`)
```
@repr(C)
struct Handle {
    index: u32,   // Offset 0: slot index in SlotMap
    gen:   u32,   // Offset 4: generation counter; 0 == INVALID / NULL
}
// size_of::<Handle>() == 8
// Typed newtype wrappers: NodeId, SignalId, DerivedId, EffectId, ScopeId,
//                         LayerId, AnimId, FontId, TextureId, WindowId
```

### 1.2 Geometry & Color Primitives (`@repr(C)`)
```
struct Vec2       { x: f32, y: f32 }                             // 8 bytes
struct Vec4       { x: f32, y: f32, z: f32, w: f32 }             // 16 bytes
struct Size       { w: f32, h: f32 }                             // 8 bytes
struct SizeU32    { w: u32, h: u32 }                             // 8 bytes
struct Point      { x: f32, y: f32 }                             // 8 bytes
struct Rect       { x: f32, y: f32, w: f32, h: f32 }             // 16 bytes
struct RectU32    { x: u32, y: u32, w: u32, h: u32 }             // 16 bytes
struct EdgeInsets { top: f32, right: f32, bottom: f32, left: f32 } // 16 bytes
struct CornerRadii { tl: f32, tr: f32, br: f32, bl: f32 }        // 16 bytes
struct BoxConstraints { min_w: f32, max_w: f32, min_h: f32, max_h: f32 } // 16 bytes

// Packed sRGB RGBA8 color (4 bytes, matches GLSL unpackUnorm4x8!)
// Bit layout (little-endian u32):
//   bits  0..7  : R (0..255)
//   bits  8..15 : G (0..255)
//   bits 16..23 : B (0..255)
//   bits 24..31 : A (0..255)
struct ColorU32 { packed: u32 } // 4 bytes
// Helper: ColorU32::rgba(r, g, b, a) = (r as u32) | ((g as u32) << 8) | ((b as u32) << 16) | ((a as u32) << 24)
```

---

## 2. GPU Data Contracts (`photon_core::abi` ↔ GLSL `std430`)

### 2.1 `QuadInstance` — **EXACTLY 128 BYTES (`align(16)`)**

| Byte Offset | Size | Field Name | FREAK Type | GLSL Type | Notes |
|---|---|---|---|---|---|
| `0` | 16 | `bounds` | `Rect` | `vec4` | Physical px `(x, y, w, h)` — quad vertex bbox |
| `16` | 16 | `content_rect` | `Rect` | `vec4` | Physical px `(x, y, w, h)` — inner SDF shape rect |
| `32` | 16 | `corner_radii` | `CornerRadii` | `vec4` | Physical px `(tl, tr, br, bl)` |
| `48` | 16 | `clip_rect` | `Rect` | `vec4` | Physical px `(x, y, w, h)` — active clip bounds |
| `64` | 16 | `uv_rect` | `Vec4` | `vec4` | Normalized `(u0, v0, u1, v1)` |
| `80` | 4 | `color_primary` | `ColorU32` | `uint` | Fill / gradient start / glyph tint (RGBA8) |
| `84` | 4 | `color_second` | `ColorU32` | `uint` | Gradient end / shadow color (RGBA8) |
| `88` | 4 | `border_color` | `ColorU32` | `uint` | Border RGBA8 |
| `92` | 4 | `flags` | `u32` | `uint` | `kind[0..3] \| grad[4..5] \| tex_slot[8..15]` |
| `96` | 4 | `border_width` | `f32` | `float` | Physical px |
| `100` | 4 | `blur_radius` | `f32` | `float` | Shadow sigma px OR glass blur mix `0..1` |
| `104` | 4 | `clip_radius` | `f32` | `float` | Uniform rounded clip radius (physical px) |
| `108` | 4 | `grad_angle` | `f32` | `float` | Gradient angle in radians |
| `112` | 16 | `extra` | `Vec4` | `vec4` | `(shadow_off_x, shadow_off_y, opacity, noise_amt)` |

**Mandatory Assertions (Run in `photon_core` unit tests!):**
```
assert_eq(size_of::<QuadInstance>(), 128)
assert_eq(align_of::<QuadInstance>(), 16)
assert_eq(offset_of!(QuadInstance, bounds), 0)
assert_eq(offset_of!(QuadInstance, content_rect), 16)
assert_eq(offset_of!(QuadInstance, corner_radii), 32)
assert_eq(offset_of!(QuadInstance, clip_rect), 48)
assert_eq(offset_of!(QuadInstance, uv_rect), 64)
assert_eq(offset_of!(QuadInstance, color_primary), 80)
assert_eq(offset_of!(QuadInstance, flags), 92)
assert_eq(offset_of!(QuadInstance, border_width), 96)
assert_eq(offset_of!(QuadInstance, extra), 112)
```

### 2.2 Push Constants (`16 bytes` each)
```
// Main SDF Uber-Shader Push Constants (16 bytes)
@repr(C)
struct SdfPushConstants {
    viewport_w_px: f32, // Offset 0
    viewport_h_px: f32, // Offset 4
    time_sec:      f32, // Offset 8
    _pad:          f32, // Offset 12
}

// Dual-Kawase Blur Push Constants (16 bytes)
@repr(C)
struct KawasePushConstants {
    inv_tex_w: f32,     // Offset 0: 1.0 / src_width
    inv_tex_h: f32,     // Offset 4: 1.0 / src_height
    offset:    f32,     // Offset 8: filter spread (e.g. 1.0..2.5)
    _pad:      f32,     // Offset 12
}
```

### 2.3 `RenderFrame` (`photon_scene` → `photon_gfx`)
```
enum RenderStep {
    DrawQuads { first_instance: u32, instance_count: u32, texture_set_idx: u16 },
    BackdropBlur { region_px: RectU32, iterations: u8, spread: f32 },
}

struct AtlasUpload {
    rect_px: RectU32,
    pixels_offset: u32, // Offset into FrameArena/atlas upload byte slice
    row_pitch: u32,
}

struct RenderFrame {
    viewport_px: SizeU32,
    clear_color: ColorU32,
    quads: Slice<QuadInstance>,
    steps: Slice<RenderStep>,
    glyph_atlas_uploads: Slice<AtlasUpload>,
}
```

---

## 3. Platform Shell Events & Handles (`photon_shell`)

```
@repr(C)
enum NativeWindowHandle {
    Win32   { hwnd: *mut void, hinstance: *mut void },
    Wayland { display: *mut void, surface: *mut void },
    Android { native_window: *mut void },
    Headless,
}

enum WindowHitRegion {
    Client = 0,
    TitleBarDrag = 1,
    MinimizeButton = 2,
    MaximizeButton = 3,
    CloseButton = 4,
}

enum MouseButton { Left = 0, Right = 1, Middle = 2, Back = 3, Forward = 4 }

// Bitflags: SHIFT=1, CTRL=2, ALT=4, META=8
struct Modifiers { bits: u8 }

enum ShellEvent {
    Resized       { window: WindowId, width_px: u32, height_px: u32, minimized: bool },
    ScaleChanged  { window: WindowId, scale_factor: f32 },
    FocusChanged  { window: WindowId, focused: bool },
    CloseRequested{ window: WindowId },
    PointerMove   { window: WindowId, pos_dp: Point, modifiers: Modifiers },
    PointerLeave  { window: WindowId },
    PointerDown   { window: WindowId, button: MouseButton, pos_dp: Point, modifiers: Modifiers },
    PointerUp     { window: WindowId, button: MouseButton, pos_dp: Point, modifiers: Modifiers },
    ScrollWheel   { window: WindowId, delta_dp: Vec2, pos_dp: Point, modifiers: Modifiers },
    KeyDown       { window: WindowId, key: KeyCode, repeat: bool, modifiers: Modifiers },
    KeyUp         { window: WindowId, key: KeyCode, modifiers: Modifiers },
    TextInput     { window: WindowId, codepoint: u32 },
    ImeStart      { window: WindowId },
    ImePreedit    { window: WindowId, text_utf8: String, cursor_byte: u32 },
    ImeCommit     { window: WindowId, text_utf8: String },
    ImeEnd        { window: WindowId },
    RedrawRequest { window: WindowId },
}
```

---

## 4. Typography Cross-Layer Contract (`photon_type` ↔ `photon_layout` / `photon_scene`)

```
struct TextStyle {
    font_id: FontId,
    font_size_dp: f32,
    line_height: f32,          // Multiplier (e.g. 1.35)
    letter_spacing_dp: f32,
    color: ColorU32,
    align: TextAlign,          // Left | Center | Right
    overflow: TextOverflow,    // Clip | Ellipsis
    max_lines: u32,            // 0 == unlimited
}

struct PositionedGlyph {
    font_id: FontId,
    glyph_id: u16,
    subpixel_bin: u8,          // 0..3
    _pad: u8,
    x_dp: f32,                 // Relative to paragraph top-left
    baseline_y_dp: f32,
    advance_dp: f32,
    cluster_byte: u32,         // UTF-8 byte index in original string
}

struct LineMetrics {
    glyph_start: u32,
    glyph_count: u32,
    byte_start: u32,
    byte_end: u32,
    width_dp: f32,
    baseline_y_dp: f32,
    top_dp: f32,
    bottom_dp: f32,
}

struct AtlasGlyphEntry {
    uv_rect: Vec4,             // Normalized 0..1 inside R8 glyph atlas
    offset_x_px: i16,          // Bearing X in physical px from pen position
    offset_y_px: i16,          // Bearing Y in physical px from baseline (negative = above)
    width_px: u16,
    height_px: u16,
}
```

---

## 5. Minimal External FFI Function Tables

### 5.1 Win32 FFI Surface (~42 Functions Total)
* **`kernel32.dll`:** `GetModuleHandleW`, `LoadLibraryW`, `FreeLibrary`, `GetProcAddress`, `QueryPerformanceCounter`, `QueryPerformanceFrequency`, `GlobalAlloc`, `GlobalLock`, `GlobalUnlock`, `GlobalFree`, `CopyFileW`, `DeleteFileW`.
* **`user32.dll`:** `SetProcessDpiAwarenessContext`, `RegisterClassExW`, `CreateWindowExW`, `DestroyWindow`, `ShowWindow`, `SetWindowTextW`, `SetWindowPos`, `GetClientRect`, `GetWindowRect`, `IsZoomed`, `GetDpiForWindow`, `GetSystemMetricsForDpi`, `PeekMessageW`, `WaitMessage`, `TranslateMessage`, `DispatchMessageW`, `DefWindowProcW`, `PostMessageW`, `PostQuitMessage`, `SetCapture`, `ReleaseCapture`, `TrackMouseEvent`, `ScreenToClient`, `LoadCursorW`, `SetCursor`, `GetKeyState`, `SetTimer`, `KillTimer`, `OpenClipboard`, `CloseClipboard`, `EmptyClipboard`, `GetClipboardData`, `SetClipboardData`, `GetWindowLongPtrW`, `SetWindowLongPtrW`.
* **`dwmapi.dll`:** `DwmSetWindowAttribute`, `DwmExtendFrameIntoClientArea`.
* **`imm32.dll`:** `ImmGetContext`, `ImmReleaseContext`, `ImmGetCompositionStringW`, `ImmSetCompositionWindow`, `ImmSetCandidateWindow`, `ImmAssociateContextEx`.

### 5.2 Vulkan 1.3 FFI Surface (~82 Functions Total)
* **Global (4):** `vkEnumerateInstanceVersion`, `vkEnumerateInstanceLayerProperties`, `vkEnumerateInstanceExtensionProperties`, `vkCreateInstance`.
* **Instance (14):** `vkDestroyInstance`, `vkEnumeratePhysicalDevices`, `vkGetPhysicalDeviceProperties`, `vkGetPhysicalDeviceFeatures2`, `vkGetPhysicalDeviceMemoryProperties`, `vkGetPhysicalDeviceQueueFamilyProperties`, `vkCreateDevice`, `vkGetDeviceProcAddr`, `vkCreateWin32SurfaceKHR`, `vkDestroySurfaceKHR`, `vkGetPhysicalDeviceSurfaceSupportKHR`, `vkGetPhysicalDeviceSurfaceCapabilitiesKHR`, `vkGetPhysicalDeviceSurfaceFormatsKHR`, `vkGetPhysicalDeviceSurfacePresentModesKHR` (+ 2 debug utils: `vkCreateDebugUtilsMessengerEXT`, `vkDestroyDebugUtilsMessengerEXT`).
* **Device (~62):**
  * Queue/Sync: `vkDestroyDevice`, `vkGetDeviceQueue`, `vkQueueSubmit2`, `vkQueueWaitIdle`, `vkDeviceWaitIdle`, `vkCreateFence`, `vkDestroyFence`, `vkWaitForFences`, `vkResetFences`, `vkCreateSemaphore`, `vkDestroySemaphore`.
  * Swapchain: `vkCreateSwapchainKHR`, `vkDestroySwapchainKHR`, `vkGetSwapchainImagesKHR`, `vkAcquireNextImageKHR`, `vkQueuePresentKHR`.
  * Commands: `vkCreateCommandPool`, `vkDestroyCommandPool`, `vkResetCommandPool`, `vkAllocateCommandBuffers`, `vkBeginCommandBuffer`, `vkEndCommandBuffer`, `vkResetCommandBuffer`.
  * Memory/Resources: `vkAllocateMemory`, `vkFreeMemory`, `vkMapMemory`, `vkUnmapMemory`, `vkCreateBuffer`, `vkDestroyBuffer`, `vkGetBufferMemoryRequirements`, `vkBindBufferMemory`, `vkCreateImage`, `vkDestroyImage`, `vkGetImageMemoryRequirements`, `vkBindImageMemory`, `vkCreateImageView`, `vkDestroyImageView`, `vkCreateSampler`, `vkDestroySampler`.
  * Pipelines/Descriptors: `vkCreateShaderModule`, `vkDestroyShaderModule`, `vkCreateDescriptorSetLayout`, `vkDestroyDescriptorSetLayout`, `vkCreateDescriptorPool`, `vkDestroyDescriptorPool`, `vkAllocateDescriptorSets`, `vkUpdateDescriptorSets`, `vkCreatePipelineLayout`, `vkDestroyPipelineLayout`, `vkCreateGraphicsPipelines`, `vkDestroyPipeline`.
  * Recording: `vkCmdPipelineBarrier2`, `vkCmdBeginRendering`, `vkCmdEndRendering`, `vkCmdBindPipeline`, `vkCmdBindDescriptorSets`, `vkCmdPushConstants`, `vkCmdSetViewport`, `vkCmdSetScissor`, `vkCmdDraw`, `vkCmdCopyBuffer`, `vkCmdCopyBufferToImage`, `vkCmdCopyImageToBuffer`, `vkCmdBlitImage`.

---

## 6. Hot-Reload Host / Guest C-ABI Contract (`Phase 6`)

```c
// Stable C-ABI v1 (checked via abi_version == 1 on load!)
typedef struct PhotonHostApi {
    uint32_t abi_version;               // Must be 1
    void*    host_ctx;
    void   (*vault_put)(void* host_ctx, const char* key, const uint8_t* data, size_t len);
    bool   (*vault_get)(void* host_ctx, const char* key, uint8_t* out_buf, size_t* in_out_len);
    void   (*submit_frame)(void* host_ctx, const RenderFrame* frame);
    void   (*set_cursor)(void* host_ctx, uint32_t cursor_id);
    void   (*set_ime_rect)(void* host_ctx, float x, float y, float w, float h);
    uint64_t (*now_ns)(void* host_ctx);
} PhotonHostApi;

// Required Guest DLL Exports (extern "C")
uint32_t photon_guest_abi_version(void);
void*    photon_guest_init(const PhotonHostApi* host);
bool     photon_guest_tick(void* guest_state, const ShellEvent* events, size_t event_count);
void     photon_guest_serialize_state(void* guest_state);
void     photon_guest_shutdown(void* guest_state);
```
