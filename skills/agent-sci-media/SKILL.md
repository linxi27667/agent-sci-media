---
name: agent-sci-media
description: Scientific figure super-resolution/deblurring, publication-grade HTML/SVG vector diagram generation (10 templates), full-manuscript .docx/.tex figure auditing, safe isolated .docx figure replacement, and directory DPI/blur auditing.
---

# agent-sci-media Skill (v0.3.0)

Operate scientific paper imagery deterministically via CLI (`agent-sci-media` / `sci-media`) or stdio MCP (`agent-sci-media mcp`).

## Workflow

1. **Diagnose local environment first (honest AI vs classical check)**:
   ```bash
   agent-sci-media doctor
   agent-sci-media backends --json
   ```
   Verify GPU/Vulkan availability, `realesrgan-ncnn-vulkan`, PyTorch/CUDA weights, OpenCV, and SVG->PNG rasterizers (`playwright` / `edge` / `chrome` / `cairosvg`), plus copy-pasteable setup steps when AI SR is missing.

2. **Audit a full `.docx` / `.tex` manuscript or figure directory (strictly read-only)**:
   ```bash
   agent-sci-media audit-doc manuscript.docx --target-dpi 300 --out-json doc_audit.json --out-md doc_audit.md
   agent-sci-media audit-doc paper.tex --preset a4-body --target-dpi 300 --out-md tex_audit.md
   agent-sci-media audit <figs-dir> --print-width-cm 15.0 --target-dpi 300 --out-json audit.json --out-md audit.md
   ```
   Review flagged issues (`LOW_EFFECTIVE_DPI`, `ASPECT_DISTORTION`, `MISSING_FILE`, `UNREFERENCED_MEDIA`, `MISSING_DPI_META`, `BLURRY`, `LOSSY_DIAGRAM_JPEG`). Never overwrite original source files.

3. **Enhance / standardize DPI and safely swap figures in a `.docx` copy**:
   ```bash
   agent-sci-media enhance input.jpg --out enhanced/output.png --target-width-cm 15 --dpi 300 --format png
   agent-sci-media batch-enhance <in-dir> --out-dir <out-dir> --target-width-cm 15 --dpi 300 --format png
   agent-sci-media replace-doc-figures manuscript.docx --out manuscript_fixed.docx --from-dir enhanced/ --json
   ```
   Always surface `backend_used`, `is_ai_super_resolution`, and `fallback_reason` to the user. `replace-doc-figures` strictly copies to a distinct `--out` path and verifies original SHA-256 is unchanged.

4. **Generate publication-grade vector diagrams (10 templates)**:
   ```bash
   agent-sci-media templates
   agent-sci-media diagram spec.json --out-dir figs_out --dpi 300 --skin academic
   ```
   Built-in templates (10):
   - `architecture`, `flowchart`, `layered_stack`, `comparison_matrix`
   - `timing_wave`, `hardware_topology`, `metric_chart`, `roadmap`
   - `state_machine` (FSM initial/final/fault states, compartments, self-loops & guarded transitions)
   - `ablation_table` (booktabs/IEEE statistical table with grouped metrics, bold best, underline 2nd & delta badges)

   Skins: `editorial`, `academic`, `blueprint`, `mono-print`, `graphite`, `dark`.

## MCP Tools (`agent-sci-media mcp` — 9 tools)

- `doctor`
- `list_backends`
- `get_image_metrics`
- `audit_images`
- `audit_manuscript`
- `enhance_image`
- `batch_enhance_images`
- `list_diagram_templates`
- `render_diagram`
