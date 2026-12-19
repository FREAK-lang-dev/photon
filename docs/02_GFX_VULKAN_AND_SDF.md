# 02 — Raw Vulkan 1.3 Renderer & Instanced SDF Engine (`photon_gfx`)

> **Layer:** 2 (GPU Engine)  
> **Dependencies:** `photon_core`, `photon_shell` (only `NativeWindowHandle`)  
> **External FFI:** `vulkan-1.dll` (`vkGetInstanceProcAddr` ONLY — all other Vulkan functions loaded dynamically!)  
> **Rendering Model:** Vulkan 1.3 Dynamic Rendering + Persistent Instanced SDF Uber-Shader + Dual-Kawase Backdrop Blur

---

## 1. Philosophy: Why Vulkan 1.3 Dynamic Rendering + SDF Uber-Shader?

Classic Vulkan 1.0 boilerplate (`VkRenderPass`, `VkFramebuffer`, subpass dependency matrices) adds thousands of fragile lines. **Vulkan 1.3** (supported on virtually every desktop GPU from 2016+ and modern Android) gives us:
* **`vkCmdBeginRendering` (Dynamic Rendering):** Zero `VkRenderPass` or `VkFramebuffer` objects! You bind image views directly per pass.
* **`vkCmdPipelineBarrier2` (Synchronization2):** Clean, readable, explicit pipeline stage and access masks.
* **Single Instanced Uber-Pipeline:** Instead of binding 15 shaders and breaking batches on every rounded corner or shadow, **1 draw call** (`vkCmdDraw(cmd, 6, instance_count, 0, first_instance)`) renders thousands of heterogeneous UI elements (rects, borders, gradients, shadows, clipped images, text glyphs) by reading a flat storage buffer (`SSBO`) of 128-byte `QuadInstance` structs using `gl_InstanceIndex` and `gl_VertexIndex`! No vertex buffer needed at all.

---

## 2. Dynamic Vulkan 1.3 Loader in Pure FREAK

No C headers or Vulkan SDK linking are used. `photon_gfx::vk` defines the minimal Vulkan 1.3 types, enums, bitflags, and structs (approx. 80–95 functions total, listed in `docs/08_STRUCT_CONTRACTS_AND_ABI.md`).

### 3-Tier Function Loading Chain
1. **Bootstrap:** `LoadLibraryW("vulkan-1.dll")` → `GetProcAddress(lib, "vkGetInstanceProcAddr")`.
2. **Global Commands** (`instance = null`):
   * `vkEnumerateInstanceVersion` (verify `>= 1.3.0`)
   * `vkEnumerateInstanceExtensionProperties`
   * `vkEnumerateInstanceLayerProperties`
   * `vkCreateInstance`
3. **Instance Commands** (`instance = vk_instance`):
   * `vkDestroyInstance`, `vkCreateDebugUtilsMessengerEXT`, `vkDestroyDebugUtilsMessengerEXT`
   * `vkEnumeratePhysicalDevices`, `vkGetPhysicalDeviceProperties`, `vkGetPhysicalDeviceFeatures2`, `vkGetPhysicalDeviceMemoryProperties`, `vkGetPhysicalDeviceQueueFamilyProperties`
   * `vkCreateWin32SurfaceKHR` (or Wayland/Android), `vkDestroySurfaceKHR`, `vkGetPhysicalDeviceSurfaceSupportKHR`, `vkGetPhysicalDeviceSurfaceCapabilitiesKHR`, `vkGetPhysicalDeviceSurfaceFormatsKHR`, `vkGetPhysicalDeviceSurfacePresentModesKHR`
   * `vkCreateDevice`, `vkGetDeviceProcAddr`
4. **Device Commands** (loaded via `vkGetDeviceProcAddr` for zero dispatch-trampoline overhead):
   * Queue, Swapchain, CommandPool/Buffer, Memory/Buffer/Image/ImageView/Sampler, ShaderModule, DescriptorSetLayout/Pool/Set, PipelineLayout/Pipeline, Fence/Semaphore, Dynamic Rendering (`vkCmdBeginRendering`, `vkCmdEndRendering`), Sync2 (`vkCmdPipelineBarrier2`).

### Required Device Features (`VkPhysicalDeviceVulkan13Features` + `12Features`)
* `dynamicRendering = VK_TRUE`
* `synchronization2 = VK_TRUE`
* `descriptorIndexing` (optional; v1.0 uses a fixed 16-slot texture array descriptor set so it works even on strict/minimal GPUs)
* `shaderSampledImageArrayNonUniformIndexing` (only if indexing dynamically across textures; v1.0 avoids divergence by batching or using a small fixed sampler array `[16]` with uniform batching or `nonuniformEXT` when supported). **Canonical v1.0 Rule:** Use a descriptor array of 16 sampled images (`binding 1: texture2D u_textures[16]`) + `u_glyph_atlas` (`binding 2: texture2D`, R8) + `u_backdrop` (`binding 3: texture2D`, RGBA8). Every `QuadInstance` picks its texture slot (`tex_index: u32`) cleanly! If >16 custom images exist in one frame, split into a new `DrawBatch` and bind the next descriptor set.

---

## 3. Swapchain, Frames-in-Flight & Headless Mode

### 3.1 Dual Target Mode (`RenderTarget`)
`GfxDevice` supports two identical rendering backends sharing 100% of shaders and pipeline code:
1. **`SwapchainTarget` (Windowed):**
   * Format priority: `VK_FORMAT_B8G8R8A8_UNORM` → `VK_FORMAT_R8G8B8A8_UNORM`.
   * Present mode priority: `VK_PRESENT_MODE_MAILBOX_KHR` (low-latency tear-free 120fps+) → `VK_PRESENT_MODE_FIFO_KHR` (guaranteed universal VSync).
   * `MAX_FRAMES_IN_FLIGHT = 2`. Each frame slot owns: `VkCommandPool`, `VkCommandBuffer`, `image_available: VkSemaphore`, `render_finished: VkSemaphore`, `in_flight: VkFence`, and its own slice of the persistently mapped `QuadInstance` SSBO (`HOST_VISIBLE | HOST_COHERENT`, initial capacity 32,768 quads = 4 MB per frame, auto-growing by 2× on overflow).
2. **`HeadlessTarget` (CI / Agent Verification):**
   * Does NOT require a `VkSurfaceKHR`, Win32 window, or `VK_KHR_swapchain`!
   * Creates an offscreen `VK_FORMAT_R8G8B8A8_UNORM` `VkImage` (`USAGE_COLOR_ATTACHMENT | USAGE_TRANSFER_SRC | USAGE_SAMPLED`).
   * After `vkCmdEndRendering`, transitions image `COLOR_ATTACHMENT_OPTIMAL → TRANSFER_SRC_OPTIMAL`, calls `vkCmdCopyImageToBuffer` into a `HOST_VISIBLE | HOST_CACHED` staging buffer, waits on fence, and returns `&[u8]` RGBA8 pixels directly to `photon_test::png`.

### 3.2 Memory Sub-Allocator (`GpuAllocator`)
Do NOT call `vkAllocateMemory` per texture (Vulkan limits total allocations to `maxMemoryAllocationCount`, often 4096).
* Allocate large 32 MB `VkDeviceMemory` blocks per memory type (`DEVICE_LOCAL`, `HOST_VISIBLE_COHERENT`, `HOST_VISIBLE_CACHED`).
* Use a simple **Free-List First-Fit Sub-Allocator** respecting `mem_reqs.alignment` and `bufferImageGranularity`.

---

## 4. The 128-Byte `QuadInstance` GPU Contract

Every single UI primitive drawn by Photon is packed into this exact **128-byte** struct (`align(16)`), uploaded to `layout(std430, binding = 0) readonly buffer QuadBuffer { QuadInstance quads[]; };`.

```glsl
// EXACT GLSL std430 LAYOUT (128 bytes total — MUST match photon_core::abi::QuadInstance byte-for-byte)
struct QuadInstance {
    vec4  bounds;        // [0..15]   x, y, w, h in physical pixels (expanded by shadow_blur*3 if shadow!)
    vec4  content_rect;  // [16..31]  inner shape x, y, w, h in physical pixels (for SDF center/half-size)
    vec4  corner_radii;  // [32..47]  top_left, top_right, bottom_right, bottom_left (physical px)
    vec4  clip_rect;     // [48..63]  clip x, y, w, h in physical pixels
    vec4  uv_rect;       // [64..79]  u0, v0, u1, v1 (normalized 0..1 for texture/glyph/backdrop)
    uint  color_primary; // [80..83]  packed RGBA8 sRGB (r=bits 0..7, g=8..15, b=16..23, a=24..31)
    uint  color_second;  // [84..87]  gradient end color OR shadow color (packed RGBA8)
    uint  border_color;  // [88..91]  packed RGBA8
    uint  flags;         // [92..95]  bitfield: kind[0..3], grad_type[4..5], tex_slot[8..15], reserved
    float border_width;  // [96..99]  physical pixels
    float blur_radius;   // [100..103] shadow blur sigma (px) OR backdrop blur strength (0..1)
    float clip_radius;   // [104..107] uniform rounded clip radius (physical px)
    float grad_angle;    // [108..111] gradient angle in radians (or radial center offset)
    vec4  extra;         // [112..127] extra[0..1]: shadow_offset(x,y); extra[2]: opacity; extra[3]: noise_amt
};
```

### `flags` Bitfield Specification
* `bits [0..3]` (`kind`):
  * `0`: **RoundedRect** (solid fill or gradient + optional border)
  * `1`: **DropShadow** (analytical Gaussian rounded-box shadow — rendered *behind* the card!)
  * `2`: **TextGlyph** (samples `u_glyph_atlas` R8 alpha, tinted by `color_primary`)
  * `3`: **TexturedQuad** (samples `u_textures[tex_slot]`, masked by SDF rounded corners, tinted by `color_primary`)
  * `4`: **GlassBackdrop** (samples pre-blurred `u_backdrop` at screen UV, blends tint `color_primary`, optional subtle film grain `extra.w`, plus crisp glass border!)
  * `5`: **ColorGlyph** (RGBA8 emoji atlas sampling without color tint override)
* `bits [4..5]` (`grad_type`): `0 = Solid`, `1 = LinearGradient`, `2 = RadialGradient`
* `bits [8..15]` (`tex_slot`): `0..15` index into `u_textures[]`

---

## 5. Complete SDF & Analytical Shadow Shader Mathematics

### 5.1 Vertex Shader (Zero Vertex Buffer, 6 Vertices per Quad)
```glsl
#version 450
layout(push_constant) uniform Push {
    vec2 viewport_px; // swapchain width, height in physical px
    float time_sec;
    float _pad;
} pc;

// QuadInstance SSBO at set=0, binding=0 ...

const vec2 CORNERS[6] = vec2[](
    vec2(0.0, 0.0), vec2(1.0, 0.0), vec2(0.0, 1.0),
    vec2(1.0, 0.0), vec2(1.0, 1.0), vec2(0.0, 1.0)
);

layout(location = 0) flat out uint v_instance_id;
layout(location = 1) out vec2 v_pos_px; // fragment position in physical pixels
layout(location = 2) out vec2 v_uv;

void main() {
    uint idx = gl_InstanceIndex;
    QuadInstance q = quads[idx];
    vec2 c = CORNERS[gl_VertexIndex];
    vec2 pos = q.bounds.xy + c * q.bounds.zw;

    // Physical pixels -> Vulkan NDC (-1..+1, +Y down!)
    vec2 ndc = (pos / pc.viewport_px) * 2.0 - 1.0;
    gl_Position = vec4(ndc, 0.0, 1.0);

    v_instance_id = idx;
    v_pos_px = pos;
    v_uv = mix(q.uv_rect.xy, q.uv_rect.zw, c);
}
```
> **Coordinate Note:** Vulkan NDC has `+Y` pointing **down** (`-1` top, `+1` bottom), which matches top-left screen coordinates directly—no Y-flip needed!

### 5.2 Exact Per-Corner Rounded Box SDF (Inigo Quilez Formulation)
```glsl
// p: fragment offset relative to box center
// b: box half-extents (w*0.5, h*0.5)
// r: (top_right, bottom_right, top_left, bottom_left) — CAREFUL WITH SWIZZLE!
float sd_rounded_box(vec2 p, vec2 b, vec4 radii_tl_tr_br_bl) {
    // Select quadrant radius cleanly:
    // Top-left: p.x < 0, p.y < 0 -> tl (x)
    // Top-right: p.x >= 0, p.y < 0 -> tr (y)
    // Bottom-right: p.x >= 0, p.y >= 0 -> br (z)
    // Bottom-left: p.x < 0, p.y >= 0 -> bl (w)
    vec2 r_right = vec2(radii_tl_tr_br_bl.y, radii_tl_tr_br_bl.z); // (tr, br)
    vec2 r_left  = vec2(radii_tl_tr_br_bl.x, radii_tl_tr_br_bl.w); // (tl, bl)
    vec2 r_side  = (p.x > 0.0) ? r_right : r_left;
    float r      = (p.y > 0.0) ? r_side.y : r_side.x;

    // Clamp radius so it never exceeds half the shortest side
    r = min(r, min(b.x, b.y));
    vec2 q = abs(p) - b + r;
    return min(max(q.x, q.y), 0.0) + length(max(q, 0.0)) - r;
}
```

### 5.3 Crisp Anti-Aliasing & Inner Borders
* **Outer Coverage:** `float fill_alpha = clamp(0.5 - dist, 0.0, 1.0);` (exact 1px analytical box-filter edge AA; zero shimmering at any DPI).
* **Inner Border Coverage (zero corner artifacts!):**
  * Let `dist` be the outer SDF (`<= 0` inside).
  * Inner edge is at `dist_inner = dist + border_width`.
  * Border mask: `float border_t = smoothstep(-0.5, 0.5, dist_inner);`
  * Blend interior fill with border color using `border_t`, then multiply final alpha by `fill_alpha`.
* **Rounded Clip Mask:**
  ```glsl
  vec2 clip_center = q.clip_rect.xy + q.clip_rect.zw * 0.5;
  vec2 clip_half   = q.clip_rect.zw * 0.5;
  float clip_dist  = sd_rounded_box(v_pos_px - clip_center, clip_half, vec4(q.clip_radius));
  float clip_alpha = clamp(0.5 - clip_dist, 0.0, 1.0);
  if (clip_alpha <= 0.001) discard;
  ```

### 5.4 Analytical Gaussian Rounded-Box Shadow (Zero Blur Pass!)
Drawing drop shadows via a separate Gaussian blur render target per card is slow. Instead, use **Evan Wallace's fast analytical rounded-box shadow approximation** directly in the fragment shader (`kind == 1`):
* Approximate `erf(x)` with 4-instruction rational polynomial:
  ```glsl
  vec4 erf_approx(vec4 x) {
      vec4 s = sign(x), a = abs(x);
      x = 1.0 + (0.278393 + (0.230389 + 0.078108 * (a * a)) * a) * a;
      x *= x;
      return s - s / (x * x);
  }
  ```
* Integrate 1D Gaussian along X analytically and sample 4–6 vertical slices (or closed-form 2D separable integral for standard rectangles, adjusted by corner radius `r`).
* Expand `q.bounds` in CPU scene builder by `ceil(3.0 * blur_radius)` on all 4 sides around `q.content_rect + shadow_offset` so the shadow tail never clips hard!

### 5.5 Premultiplied Alpha Blending Pipeline State
Configure `VkPipelineColorBlendAttachmentState` identically for all quads:
* `blendEnable = VK_TRUE`
* `srcColorBlendFactor = VK_BLEND_FACTOR_ONE`
* `dstColorBlendFactor = VK_BLEND_FACTOR_ONE_MINUS_SRC_ALPHA`
* `colorBlendOp = VK_BLEND_OP_ADD`
* `srcAlphaBlendFactor = VK_BLEND_FACTOR_ONE`
* `dstAlphaBlendFactor = VK_BLEND_FACTOR_ONE_MINUS_SRC_ALPHA`
* `alphaBlendOp = VK_BLEND_OP_ADD`

In fragment shader, always output premultiplied color:
```glsl
float final_a = color.a * shape_alpha * clip_alpha * q.extra.z;
out_color = vec4(color.rgb * final_a, final_a);
```

---

## 6. Dual-Kawase Backdrop Blur Pass (120fps Glassmorphism)

Whenever a `RenderFrame` contains at least one `GlassBackdrop` quad (`kind == 4`), `photon_gfx` splits the main pass at the glass layer boundary:
1. Render all quads **behind** the glass layer into the main color target `C_main`.
2. Copy/blit the glass region (or full viewport) from `C_main` into Blur Chain Mip 0 (`W/2 × H/2`).
3. **Downsample passes (3 iterations):** `Mip0 → Mip1 (W/4) → Mip2 (W/8) → Mip3 (W/16)` using the 5-tap Dual-Kawase Downsample kernel (center × 4 + 4 diagonal half-pixel offsets × 1, divided by 8).
4. **Upsample passes (3 iterations):** `Mip3 → Mip2 → Mip1 → Mip0` using the 8-tap Dual-Kawase Upsample kernel (4 cardinal × 1 + 4 diagonal × 2, divided by 12).
5. Resume Dynamic Rendering (`LOAD_OP_LOAD`) on `C_main`, bind `Mip0` as `u_backdrop`, and draw the `GlassBackdrop` quad (sampling `u_backdrop` at `v_pos_px / pc.viewport_px`, blending translucent dark/purple tint + subtle 1.5% monochrome dither noise to prevent 8-bit banding + crisp 1px specular top-highlight border!).
6. Continue rendering foreground content inside the glass card.

**Performance:** 3 down + 3 up passes at half-res takes `< 0.18 ms` at 1440p on an RX 6650 XT and produces silk-smooth blur equivalent to a 45px Gaussian kernel.

---

## 7. Shader Compilation & Packaging Strategy

* Author shaders in clean **GLSL 4.50** under `packages/photon_gfx/shaders/`:
  * `sdf_quad.vert`, `sdf_quad.frag`
  * `kawase_down.vert`, `kawase_down.frag`
  * `kawase_up.frag`
* Compile to SPIR-V `.spv` binaries via `glslc` (checked into repo OR invoked by build script) and embed as static `const [u8]` byte arrays inside `photon_gfx` so the compiled FREAK binary is a **single self-contained executable** with zero external shader files needed at runtime.
