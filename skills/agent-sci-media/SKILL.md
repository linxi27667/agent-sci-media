---
name: agent-sci-media
description: Scientific figure super-resolution/deblurring, publication-grade HTML/SVG vector diagram generation, and read-only thesis/paper figure auditing. Use when enhancing blurry or low-DPI research photos/figures, batch-standardizing images to 300/600 DPI lossless PNG/TIFF with before/after contact sheets, generating clean architecture/flowchart/layered-stack/comparison-matrix vector SVGs (plus 300/600 DPI PNG exports), or auditing a paper figure directory for DPI, aspect ratio, and blur defects.
---

# agent-sci-media Skill

Operate scientific paper imagery deterministically via CLI (`agent-sci-media` / `sci-media`) or stdio MCP (`agent-sci-media mcp`).

## Workflow

1. **Inspect available backends first**:
   ```bash
   agent-sci-media backends --json
   ```
   Verify whether AI SR (`realesrgan_ncnn_vulkan` / `realesrgan_pytorch`) or classical fallback (`opencv_classic` / `pillow_numpy_classic`) is active, and which rasterizer (`playwright` / `edge` / `chrome` / `cairosvg`) is available.

2. **Audit existing paper figures (strictly read-only)**:
   ```bash
   agent-sci-media audit <figs-dir> --print-width-cm 15.0 --target-dpi 300 --out-json audit.json --out-md audit.md
   ```
   Review flagged issues (`LOW_EFFECTIVE_DPI`, `MISSING_DPI_META`, `BLURRY`, `LOSSY_DIAGRAM_JPEG`, `EXTREME_ASPECT_RATIO`) and the generated fix commands. Never overwrite original source figures unless explicitly asked.

3. **Enhance / standardize DPI with honest provenance & contact sheet**:
   ```bash
   agent-sci-media enhance input.jpg --out enhanced/output.png --scale 2 --dpi 300 --format png --contact-sheet enhanced/output_compare.png
   agent-sci-media batch-enhance <in-dir> --out-dir <out-dir> --scale 2 --dpi 300 --format png
   ```
   Always surface `backend_used`, `is_ai_super_resolution`, and `fallback_reason` to the user. If `is_ai_super_resolution` is `false`, explicitly disclose that deterministic classical Lanczos + deblur/unsharp resampling ran rather than neural Real-ESRGAN.

4. **Generate publication-grade vector diagrams**:
   ```bash
   agent-sci-media templates
   agent-sci-media diagram spec.json --out-dir figs_out --dpi 300 --skin editorial
   ```
   Built-in templates: `architecture`, `flowchart`, `layered_stack`, `comparison_matrix`.
   Skins: `editorial`, `academic`, `blueprint`, `mono-print`, `graphite`, `dark`.
   Produces `.html` (source of truth), standalone XML-valid `.svg` (accessible, slug-namespaced), and `.png` stamped with target DPI metadata when a rasterizer is available. Visually inspect exported PNGs before placing in a thesis or paper.

## MCP Tools (`agent-sci-media mcp`)

- `list_backends`
- `get_image_metrics`
- `audit_images`
- `enhance_image`
- `batch_enhance_images`
- `list_diagram_templates`
- `render_diagram`
