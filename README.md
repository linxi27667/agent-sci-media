# agent-sci-media

AI-native scientific figure toolkit built for theses, papers, and technical reports (**v0.4.0**):

- **Live Zero-CDN Template & CSV Plot Gallery**: [https://linxi27667.github.io/agent-sci-media/](https://linxi27667.github.io/agent-sci-media/)

## Core Capabilities

1. **Direct Data-to-Publication-SVG Plot Compiler (`plot-csv` / `render_csv_plot`, new in v0.4)**:
   Compiles raw experiment `.csv` / `.tsv` / `.json` files directly into crisp, colorblind-safe (`okabe-ito` / `ieee` / `nature` / `mono-print`), zero-CDN publication `.svg` + `.html` + 300/600 DPI `.png` figures — **zero matplotlib dependency required**:
   - `line`: multi-series convergence/ablation curves with automatic `*_err` / `*_lo`+`*_hi` translucent confidence bands and/or error whiskers
   - `bar`: grouped bar comparisons with error bars and orthogonal statistical significance brackets (`--sig "Bench-A:Baseline:Ours:***"`)
   - `scatter`: automatic non-dominated Pareto optimal frontier computation (`--pareto max-y,min-x`) with collision-nudged callouts
   - `heatmap`: confusion & correlation matrices with automatic diverging/sequential colormaps, row normalization (`--normalize-rows`), and WCAG contrast-adaptive cell labels
2. **Cross-Figure Manuscript Style Consistency Auditor & Interactive Zero-CDN HTML Triage Report (`audit` / `audit-doc --out-html`, new in v0.4)**:
   - Extends both directory (`audit`) and `.docx`/`.tex` (`audit-doc`) audits with manuscript-wide consistency diagnostics (`consistency_score` 0–100): flags mismatched aspect ratios, inconsistent effective DPI tiers, mixed JPEG/PNG/vector diagram formats, conflicting embedded DPI metadata, and diagram colorblind red-green / low-contrast hazards.
   - `--out-html` renders an interactive, offline Zero-CDN visual triage report with embedded base64 thumbnails (even straight out of `.docx` `word/media/*` in read-only mode), status/colorblind filters, and one-click copy-paste fix commands.
3. **Multi-Backend Super-Resolution & Deblurring (`enhance` / `batch-enhance`)**:
   Routes automatically across `realesrgan-ncnn-vulkan` → local PyTorch `Real-ESRGAN` → OpenCV classical fallback → always-available Pillow/NumPy classical fallback (luminance-only Richardson-Lucy Gaussian deconvolution + Lanczos resampling + gentle unsharp mask).
   **Strict honesty contract**: every CLI, manifest, contact sheet, and MCP response reports `backend_used`, `is_ai_super_resolution`, and `fallback_reason`. Classical fallbacks never masquerade as neural AI super-resolution.
4. **Publication-Grade Vector Diagram Generator (`diagram` — 14 Templates)**:
   Generates self-contained offline-ready `.html`, accessible XML-valid standalone `.svg`, and 300/600 DPI `.png` (via auto-detected Playwright, Edge/Chrome headless, or CairoSVG) from compact JSON/YAML specs. Built-in templates (14):
   - **Systems & Workflows (4)**: `architecture`, `flowchart`, `layered_stack`, `comparison_matrix`
   - **Engineering & Hardware (6)**: `timing_wave`, `hardware_topology`, `hardware_block_diagram`, `protocol_sequence`, `metric_chart`, `roadmap`
   - **Academic & Statistical (4)**: `state_machine`, `ablation_table`, `confusion_matrix`, `ablation_bars`
5. **Journal & Thesis Figure Compliance Preflight (`preflight` / `preflight_figures`)**:
   Strictly read-only directory preflight across `PNG`, `JPG`, `SVG`, and `PDF` assets against 4 built-in presets (`ieee_trans`, `nature_single_double`, `springer_lncs`, `cn_thesis_bachelor`): verifies physical width (mm), effective DPI (>=300), color mode/alpha, colorblind red-green conflict approximation, excessive blank margins, and anisotropic DPI distortion, outputting a Zero-CDN offline HTML reviewer checklist.
6. **Isolated `.docx` Figure Replacer (`replace-doc-figures`) & Environment Doctor (`doctor`)**:
   Safely copies `.docx` to a distinct `--out` path and swaps `word/media/*` entries (syncing `.rels` and `[Content_Types].xml`) while proving via SHA-256 that the original manuscript is never mutated.
7. **Stdio MCP Server (`agent-sci-media mcp` — 11 Tools)**:
   Zero-SDK JSON-RPC 2.0 MCP server exposing `doctor`, `list_backends`, `get_image_metrics`, `audit_images`, `audit_manuscript`, `preflight_figures`, `enhance_image`, `batch_enhance_images`, `list_diagram_templates`, `render_diagram`, and `render_csv_plot`.

## Quick Start (`uv`)

```bash
uv sync --extra dev

# 1. Run environment doctor (AI SR engines, weights, CUDA/Vulkan, rasterizers + setup guide)
uv run agent-sci-media doctor

# 2. Audit a standalone figure directory with cross-figure consistency + interactive HTML triage report
uv run agent-sci-media audit path/to/figs --preset a4-body --target-dpi 300 --out-md audit.md --out-json audit.json --out-html audit_triage.html

# 2b. Run journal/thesis compliance preflight across PNG/JPG/SVG/PDF with Zero-CDN HTML checklist
uv run agent-sci-media preflight path/to/figs --preset ieee_trans --out-html preflight_checklist.html --out-json preflight.json

# 3. Audit an entire .docx or .tex manuscript (effective print DPI, consistency score, embedded thumbnail HTML report)
uv run agent-sci-media audit-doc path/to/manuscript.docx --target-dpi 300 --out-md doc_audit.md --out-html doc_triage.html
uv run agent-sci-media audit-doc path/to/paper.tex --preset ieee-double --target-dpi 300 --out-md tex_audit.md --out-html tex_triage.html

# 4. Compile raw experiment CSV/JSON directly into colorblind-safe publication SVG + HTML + 300-DPI PNG (zero matplotlib)
uv run agent-sci-media plot-csv examples/plot_line_ci_example.csv --kind line --palette okabe-ito --out-dir outputs/plots --dpi 300
uv run agent-sci-media plot-csv examples/plot_bar_sig_example.csv --kind bar --palette ieee --sig "Bench-A:Baseline:Ours_Hybrid:***" --out-dir outputs/plots --dpi 300
uv run agent-sci-media plot-csv examples/plot_pareto_example.csv --kind scatter --pareto max-y,min-x --out-dir outputs/plots --dpi 300
uv run agent-sci-media plot-csv examples/plot_heatmap_example.csv --kind heatmap --normalize-rows --out-dir outputs/plots --dpi 300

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
