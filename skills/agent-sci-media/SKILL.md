---
name: agent-sci-media
description: Scientific figure super-resolution/deblurring, publication-grade HTML/SVG vector diagram generation, and read-only thesis/paper figure auditing. Use when enhancing blurry or low-DPI research photos/figures, batch-standardizing images to 300/600 DPI lossless PNG/TIFF with before/after contact sheets, generating clean architecture/flowchart/layered-stack/comparison-matrix/timing-wave/hardware-topology/metric-chart/roadmap vector SVGs (plus 300/600 DPI PNG exports), or auditing a paper figure directory for DPI, aspect ratio, and blur defects.
---

# agent-sci-media Skill

Operate scientific paper imagery deterministically via CLI (`agent-sci-media` / `sci-media`) or stdio MCP (`agent-sci-media mcp`).

## Workflow

1. **Diagnose local environment first (honest AI vs classical check)**:
   ```bash
   agent-sci-media doctor
   agent-sci-media backends --json
   ```
   Verify GPU/Vulkan availability, `realesrgan-ncnn-vulkan`, PyTorch/CUDA weights, OpenCV, and SVG->PNG rasterizers (`playwright` / `edge` / `chrome` / `cairosvg`), plus copy-pasteable setup steps when AI SR is missing.

2. **Audit existing paper figures (strictly read-only)**:
   ```bash
   agent-sci-media audit <figs-dir> --print-width-cm 15.0 --target-dpi 300 --out-json audit.json --out-md audit.md
   ```
   Review flagged issues (`LOW_EFFECTIVE_DPI`, `MISSING_DPI_META`, `BLURRY`, `LOSSY_DIAGRAM_JPEG`, `EXTREME_ASPECT_RATIO`) and the generated fix commands. Never overwrite original source figures unless explicitly asked.

3. **Enhance / standardize DPI with honest provenance & contact sheet**:
   ```bash
   agent-sci-media enhance input.jpg --out enhanced/output.png --target-width-cm 15 --dpi 300 --format png --contact-sheet enhanced/output_compare.png
   agent-sci-media enhance ui_photo.jpg --out enhanced/ui_photo.png --target-width-cm 15 --dpi 300 --deblur 0.25 --denoise 0.45 --format png
   agent-sci-media batch-enhance <in-dir> --out-dir <out-dir> --target-width-cm 15 --dpi 300 --format png
   ```
   Use `--target-width-cm` (e.g. `15` for A4 body) to hit `300 DPI` without unnecessarily bloating PNG size via blind `2x` scaling. For camera-captured LCD/screen photos, dial down sharpening (`--deblur 0.25 --denoise 0.45`) to avoid amplifying moiré grids. Always surface `backend_used`, `is_ai_super_resolution`, and `fallback_reason` to the user. If `is_ai_super_resolution` is `false`, explicitly disclose that deterministic classical Lanczos + deblur/unsharp resampling ran rather than neural Real-ESRGAN.

4. **Generate publication-grade vector diagrams**:
   ```bash
   agent-sci-media templates
   agent-sci-media diagram spec.json --out-dir figs_out --dpi 300 --skin editorial
   ```
   Built-in templates (8):
   - `architecture` — multi-tier system architecture with hub modules & optional bottom bus bar
   - `flowchart` — LR/TB process/algorithm flowcharts with decision diamonds & retry/skip loops
   - `layered_stack` — horizontal HW/SW layer stacks with cross-cutting side rails
   - `comparison_matrix` — rule-based publication comparison matrix with Harvey-ball ratings
   - `timing_wave` — multi-channel SPI/I2C/UART/RS-485/PWM waveforms, clock edges, bus blocks & interval brackets
   - `hardware_topology` — input protection → DC-DC/LDO → MCU → peripheral/bus domains, electrical isolation barriers & rail budget bar
   - `metric_chart` — pure-SVG grouped-bar & multi-series line charts with error bars, reference lines, axis-break notices & grayscale-safe dashes/markers
   - `roadmap` — phase-grouped Gantt charts (progress bars, checkpoint line, dedicated milestone track) & proportional milestone timelines

   Skins: `editorial`, `academic`, `blueprint`, `mono-print`, `graphite`, `dark`.
   Produces `.html` (source of truth), standalone XML-valid `.svg` (accessible, slug-namespaced), and `.png` stamped with target DPI metadata when a rasterizer is available. Visually inspect exported PNGs before placing in a thesis or paper.

## MCP Tools (`agent-sci-media mcp`)

- `doctor`
- `list_backends`
- `get_image_metrics`
- `audit_images`
- `enhance_image`
- `batch_enhance_images`
- `list_diagram_templates`
- `render_diagram`
