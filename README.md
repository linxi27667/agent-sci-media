# agent-sci-media

AI-native scientific figure toolkit built for theses, papers, and technical reports (**v0.3.0**):

- **Live Zero-CDN Template Gallery**: [https://linxi27667.github.io/agent-sci-media/](https://linxi27667.github.io/agent-sci-media/)

## Core Capabilities

1. **Multi-Backend Super-Resolution & Deblurring (`enhance` / `batch-enhance`)**:
   Routes automatically across `realesrgan-ncnn-vulkan` → local PyTorch `Real-ESRGAN` → OpenCV classical fallback → always-available Pillow/NumPy classical fallback (luminance-only Richardson-Lucy Gaussian deconvolution + Lanczos resampling + gentle unsharp mask).
   **Strict honesty contract**: every CLI, manifest, contact sheet, and MCP response reports `backend_used`, `is_ai_super_resolution`, and `fallback_reason`. Classical fallbacks never masquerade as neural AI super-resolution.
2. **Publication-Grade Vector Diagram Generator (`diagram` — 10 Templates)**:
   Generates self-contained offline-ready `.html`, accessible XML-valid standalone `.svg`, and 300/600 DPI `.png` (via auto-detected Playwright, Edge/Chrome headless, or CairoSVG) from compact JSON/YAML specs. Built-in templates (10):
   - **Systems & Workflows (4)**: `architecture`, `flowchart`, `layered_stack`, `comparison_matrix`
   - **Engineering & Hardware (4)**: `timing_wave` (SPI/I2C/UART/RS-485/PWM waveforms & bus blocks), `hardware_topology` (power tree, isolation barriers & peripheral buses), `metric_chart` (grouped-bar & multi-series line charts with error bars, reference lines & best-value callouts), `roadmap` (phase-grouped Gantt charts & proportional milestone timelines)
   - **Academic & Statistical (2, new in v0.3)**: `state_machine` (FSM initial/final/fault states, entry/exit compartments, self-loops & guarded transitions `[guard] / action`), `ablation_table` (booktabs/IEEE statistical comparison tables with `\cmidrule` grouped metrics, component toggles, bold best, underlined second-best & baseline delta badges)
3. **Full-Manuscript Figure Auditor & Isolated `.docx` Replacer (`audit-doc` / `replace-doc-figures`, new in v0.3)**:
   - **Pure-stdlib read-only `.docx` & `.tex` auditor (`audit-doc`)**: inspects embedded `word/media/*` against exact DrawingML/VML print extents in `word/document.xml` (EMUs → cm) and parses LaTeX `\includegraphics[width=...,height=...]{...}` + `\graphicspath`. Reports true effective print DPI, aspect ratio distortion %, missing files, unreferenced orphan media, blur, lossy diagram JPEGs, and actionable remediations (`--out-md`, `--out-json`).
   - **Safe isolated `.docx` figure replacer (`replace-doc-figures`)**: copies the `.docx` to a distinct `--out` path and swaps specified `word/media/*` entries (including automatic `.rels` + `[Content_Types].xml` sync on `.jpg → .png` upgrades) while guaranteeing via SHA-256 verification that the original manuscript is **never mutated**.
4. **Read-Only Figure Directory Auditor (`audit`) & Environment Doctor (`doctor`)**:
   Scans standalone figure directories without modifying a single byte, and diagnoses local AI SR binaries, model weights, PyTorch/CUDA, OpenCV, and SVG→PNG rasterizers honestly.
5. **Stdio MCP Server (`agent-sci-media mcp` — 9 Tools)**:
   Zero-SDK JSON-RPC 2.0 MCP server exposing `doctor`, `list_backends`, `get_image_metrics`, `audit_images`, `audit_manuscript`, `enhance_image`, `batch_enhance_images`, `list_diagram_templates`, and `render_diagram`.

## Quick Start (`uv`)

```bash
uv sync --extra dev

# 1. Run environment doctor (AI SR engines, weights, CUDA/Vulkan, rasterizers + setup guide)
uv run agent-sci-media doctor

# 2. Audit a standalone figure directory (strictly read-only)
uv run agent-sci-media audit path/to/figs --preset a4-body --target-dpi 300 --out-md audit.md --out-json audit.json

# 3. Audit an entire .docx or .tex manuscript (effective print DPI, aspect distortion, missing refs)
uv run agent-sci-media audit-doc path/to/manuscript.docx --target-dpi 300 --out-md doc_audit.md --out-json doc_audit.json
uv run agent-sci-media audit-doc path/to/paper.tex --preset ieee-double --target-dpi 300 --out-md tex_audit.md

# 4. Safely replace figures inside a COPY of a .docx manuscript (original never mutated)
uv run agent-sci-media replace-doc-figures manuscript.docx --out manuscript_fixed.docx --from-dir enhanced_figs/ --json

# 5. Enhance one blurry/low-res figure to exact 15 cm @ 300 DPI with ROI contact sheet
uv run agent-sci-media enhance path/to/fig.jpg --out enhanced/fig.png --target-width-cm 15 --dpi 300 --format png

# 6. Render publication vector diagrams (HTML + SVG + 300 DPI PNG)
uv run agent-sci-media diagram examples/state_machine_example.json --out-dir outputs/diagrams --skin academic --dpi 300
uv run agent-sci-media diagram examples/ablation_table_example.json --out-dir outputs/diagrams --skin academic --dpi 300
uv run agent-sci-media diagram examples/timing_wave_example.json --out-dir outputs/diagrams --skin academic --dpi 300
uv run agent-sci-media diagram examples/hardware_topology_example.json --out-dir outputs/diagrams --skin academic --dpi 300

# 7. Rebuild zero-CDN GitHub Pages gallery (docs/index.html)
uv run python scripts/build_docs_gallery.py

# 8. Run stdio MCP server
uv run agent-sci-media mcp
```

## Real-Thesis Remediation Playbook

See [examples/thesis_audit_remediation_guide.md](examples/thesis_audit_remediation_guide.md) for an anonymized 20-figure thesis audit summary (`4 pass / 1 warn / 15 fail`), isolated temp-copy enhancement benchmarks (`--target-width-cm 15` vs `--scale 2`), and moiré-safe tuning (`--deblur 0.25 --denoise 0.45`) for camera-captured LCD UI photos.

## Optional Backends

- **OpenCV classical fallback**: `uv sync --extra opencv`
- **PyTorch Real-ESRGAN**: `uv sync --extra realesrgan` (place local `.pth` weights under `./weights/` or `AGENT_SCI_MEDIA_MODELS_DIR`; no silent huge downloads)
- **Lightweight NCNN Vulkan binary**: install `realesrgan-ncnn-vulkan` on `PATH` or set `REALESRGAN_NCNN_BIN` with sibling `models/*.param` + `*.bin`
- **Playwright / CairoSVG rasterizers**: `uv sync --extra raster` (even without them, local Edge/Chrome/Chromium headless is auto-detected)

## Quality Gates

```bash
uv run ruff check .
uv run pytest -v
```

## License & Attributions

Released under the **MIT License** (see [LICENSE](LICENSE)).

Architectural ideas and design references gratefully acknowledged:

- **[Real-ESRGAN](https://github.com/xinntao/Real-ESRGAN)** (BSD-3-Clause, Copyright (c) 2021 Xintao Wang) — model zoo metadata (`RRDBNet`, `SRVGGNetCompact`), tiling, alpha handling, and DNI denoise blending conventions.
- **[Final2x](https://github.com/Tohrusky/Final2x)** (BSD-3-Clause, Copyright (c) 2023 Tohrusky) — multi-model/backend routing schema (`precision`, `target_scale`, `use_tile`, `save_format`).
- **[diagram-design](https://github.com/cathrynlavery/diagram-design)** (MIT License, Copyright (c) 2025 Cathryn Lavery) — semantic color-role tokens, WCAG contrast contract, 4px structural grid, orthogonal rounded connector rules (`r=8`), masked label gap rules, accessible `<svg>` contract, and CJK per-character width budget.

No third-party source code or binary model weights are vendored directly inside this repository.
