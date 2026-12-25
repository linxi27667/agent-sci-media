# Anonymized Thesis Figure Audit & Remediation Playbook

This playbook summarizes findings from a **strictly read-only** audit of a real 20-figure engineering thesis asset directory (`a4-body` preset: `15.0 cm` print width, `300 DPI` target, max height `22.0 cm`), plus isolated temp-copy enhancement benchmarks. No original thesis images, personal identifiers, or private filesystem paths are stored in this repository.

## 1. Read-Only Audit Summary (20 Raster Figures)

| Category | Count | Pixel Width | Embedded DPI | Effective DPI @ 15 cm | Audit Result | Primary Issues |
| :--- | ---: | :--- | :--- | ---: | :--- | :--- |
| Vector-style diagrams (PNG) | 4 | 2200 px | 300×300 | 372.5 DPI | **PASS (4)** | None (`LapVar` 1261–3170, edge p90 776–820) |
| Small header logo/emblem (PNG) | 1 | 360×360 | missing | 304.8 DPI (capped 3 cm) | **WARN (1)** | `MISSING_DPI_META` |
| Hardware lab photos (JPEG) | 6 | 1300 px | missing | 220.1 DPI | **FAIL (6)** | `MISSING_DPI_META`, `LOW_EFFECTIVE_DPI` (softest: `LapVar` 140.9) |
| Screen-captured UI photos (JPEG) | 9 | 1300 px | missing | 220.1 DPI | **FAIL (9)** | `MISSING_DPI_META`, `LOW_EFFECTIVE_DPI` (softest: `LapVar` 157.5, edge p90 85.0) |

**Totals**: `4 pass`, `1 warn`, `15 fail` (zero original bytes modified).

> **Note on source aspect ratios**: one portrait hardware overview (`1300×1733`) fits `15.0 × 20.0 cm` inside the `22.0 cm` height cap, so its effective DPI is also `220.1 DPI`.

## 2. Isolated Temp-Copy Enhancement Benchmarks

All experiments copied 2 representative soft figures into an external scratch directory and ran the active local backend honestly reported as `pillow_numpy_classic` (`is_ai_super_resolution=false`, deterministic YCbCr Richardson-Lucy deconvolution + Lanczos + unsharp mask).

| Anonymized Sample | Preset | Output Size | Scale | File Size (Src → Out) | LapVar (1× → Out) | Bilinear Matched LapVar | Gain vs Bilinear | Visual Observation |
| :--- | :--- | :--- | ---: | :--- | :--- | ---: | ---: | :--- |
| `hw_node_soft.jpg` (hardware photo) | `--target-width-cm 15 --dpi 300 --deblur 0.55 --denoise 0.25` | 1772×1328 | 1.363× | 135 KB → 1.84 MB | 140.94 → 207.09 | 33.80 | **6.13×** | Relay silkscreen, PCB pads, and wiring crisp; no chroma fringing. Best print size/quality trade-off. |
| `hw_node_soft.jpg` (hardware photo) | `--scale 2 --dpi 300 --deblur 0.55 --denoise 0.25` | 2600×1948 | 2.000× | 135 KB → 2.87 MB | 140.94 → 43.86* | 8.67 | **5.06×** | Over-upscaled beyond 300 DPI (`440 DPI` @ 15 cm); file size +56% larger than fit-15cm with diminishing print gain. |
| `ui_screen_photo.jpg` (camera-of-LCD) | Default `--deblur 0.50 --denoise 0.20` | 1772×1329 | 1.363× | 115 KB → 1.43 MB | 157.53 → 240.65 | 38.61 | 6.23× | **Pitfall**: high `LapVar` is inflated by amplified LCD subpixel moiré grid patterns. |
| `ui_screen_photo.jpg` (camera-of-LCD) | Moiré-safe `--deblur 0.25 --denoise 0.45` | 1772×1329 | 1.363× | 115 KB → 1.14 MB | 157.53 → 54.19 | 38.61 | **1.40×** | Moiré suppressed cleanly, UI Chinese text stays readable, PNG size shrinks **20%** vs default. |

*\*Pixel-scale `LapVar` drops naturally at 2× enlargement because transitions span more pixels; always compare against `bilinear_baseline_laplacian_var` at the matched output size.*

## 3. Recommended Remediation Strategy

1. **Keep the 4 passing diagrams untouched**, or redraw future revisions directly from JSON/YAML specs via `agent-sci-media diagram` for infinite-resolution SVG + 300 DPI PNG.
2. **Stamp DPI metadata on the emblem (`1 warn`) without upscaling**:
   ```bash
   agent-sci-media enhance path/to/emblem.png \
     --out enhanced/emblem.png --scale 1 --dpi 300 --format png
   ```
3. **Standardize hardware lab photos (`6 fail`) to exact 15 cm @ 300 DPI** (avoids bloated 2× PNGs):
   ```bash
   agent-sci-media enhance path/to/hw_photo.jpg \
     --out enhanced/hw_photo.png --target-width-cm 15 --dpi 300 \
     --deblur 0.55 --denoise 0.25 --format png
   ```
4. **Treat camera-captured LCD UI photos (`9 fail`) with moiré-safe parameters** — or ideally replace them with direct framebuffer screenshots:
   ```bash
   agent-sci-media enhance path/to/ui_photo.jpg \
     --out enhanced/ui_photo.png --target-width-cm 15 --dpi 300 \
     --deblur 0.25 --denoise 0.45 --format png
   ```
5. **Re-audit the external output folder** to confirm `0 fail` before copying approved assets into the manuscript:
   ```bash
   agent-sci-media audit enhanced/ --preset a4-body --target-dpi 300 --strict
   ```
6. **Upgrade to AI SR (optional)** when heavier restoration is desired: run `agent-sci-media doctor` first to verify whether `realesrgan-ncnn-vulkan` or PyTorch Real-ESRGAN + local weights are configured.
