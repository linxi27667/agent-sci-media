"""Unified CLI entry point for agent-sci-media."""

from __future__ import annotations

import argparse
import json
import sys
from typing import Any

from agent_sci_media import __version__
from agent_sci_media.audit import (
    PRINT_WIDTH_PRESETS_CM,
    audit_directory,
    render_audit_markdown,
    write_audit_reports,
)
from agent_sci_media.backends import ALL_BACKENDS, list_backends_report
from agent_sci_media.diagram import TEMPLATE_CATALOG, list_templates, render_diagram_from_file
from agent_sci_media.diagram.themes import SKINS
from agent_sci_media.doctor import render_doctor_text, run_doctor
from agent_sci_media.enhance import batch_enhance_images, enhance_image
from agent_sci_media.journal_preflight import (
    JOURNAL_PREFLIGHT_PRESETS,
    list_preflight_presets,
    preflight_directory,
    render_preflight_markdown,
    write_preflight_reports,
)
from agent_sci_media.manuscript import (
    audit_manuscript,
    render_manuscript_audit_markdown,
    replace_docx_figures,
    write_manuscript_audit_reports,
)
from agent_sci_media.mcp_server import serve_stdio
from agent_sci_media.plot_csv import (
    SUPPORTED_COLORMAPS,
    SUPPORTED_PALETTES,
    SUPPORTED_PARETO_MODES,
    SUPPORTED_PLOT_KINDS,
    render_csv_plot,
)


def _print_json(data: Any) -> None:
    print(json.dumps(data, ensure_ascii=False, indent=2))


def _cmd_backends(args: argparse.Namespace) -> int:
    report = list_backends_report()
    if args.json:
        _print_json(report)
        return 0
    print(f"agent-sci-media v{__version__} — Backend & Rasterizer Discovery")
    print(
        f"Auto-selected enhancement backend: {report['auto_selected']} "
        f"(AI SR: {report['auto_is_ai_super_resolution']})"
    )
    print("\nEnhancement backends:")
    for b in report["backends"]:
        mark = "OK" if b["available"] else "MISSING"
        kind = "AI" if b["is_ai_super_resolution"] else "CLASSIC"
        print(f"  [{mark:7}] {b['name']:24} ({kind:7}) — {b['reason']}")
    print("\nDiagram SVG -> PNG rasterizers:")
    rast = report["rasterizers"]
    print(f"  Preferred: {rast['preferred'] or 'none (HTML/SVG only)'}")
    print(f"  Playwright: {'OK' if rast['playwright']['installed'] else 'not installed'}")
    br = rast["browser"]
    print(f"  Browser CLI: {br['kind'] + ' (' + br['path'] + ')' if br['installed'] else 'not found'}")
    print(f"  CairoSVG: {'OK' if rast['cairosvg']['installed'] else 'not installed'}")
    return 0


def _cmd_doctor(args: argparse.Namespace) -> int:
    report = run_doctor()
    if args.json:
        _print_json(report)
    else:
        print(render_doctor_text(report))
    return 0


def _cmd_enhance(args: argparse.Namespace) -> int:
    res = enhance_image(
        args.input,
        args.out,
        scale=args.scale,
        target_dpi=args.dpi,
        target_width_cm=args.target_width_cm,
        fmt=args.format,
        backend=args.backend,
        model=args.model,
        deblur_strength=args.deblur,
        denoise_strength=args.denoise,
        tile_size=args.tile,
        precision=args.precision,
        gpu_id=args.gpu_id,
        tiff_compression=args.tiff_compression,
        make_contact_sheet=not args.no_contact_sheet,
        contact_sheet_path=args.contact_sheet,
        allow_overwrite=args.allow_overwrite,
    )
    payload = res.to_dict()
    if args.json:
        _print_json(payload)
    else:
        tag = "AI SR" if res.is_ai_super_resolution else "CLASSICAL FALLBACK"
        print(f"[{tag}] {res.input_path} -> {res.output_path}")
        print(f"  Size: {res.original_size[0]}x{res.original_size[1]} -> {res.output_size[0]}x{res.output_size[1]} ({res.scale_used:.2f}x) @ {res.target_dpi} DPI ({res.format})")
        print(f"  Backend: {res.backend_used} | Model: {res.model_used}")
        print(f"  Laplacian var: {res.metrics_before['laplacian_var']} -> {res.metrics_after['laplacian_var']} (vs bilinear {res.bilinear_baseline_laplacian_var}, gain {res.sharpness_gain_vs_bilinear:.2f}x)")
        if res.contact_sheet_path:
            print(f"  Contact sheet: {res.contact_sheet_path}")
        for w in res.warnings:
            print(f"  WARNING: {w}", file=sys.stderr)
    return 0


def _cmd_batch_enhance(args: argparse.Namespace) -> int:
    manifest = batch_enhance_images(
        args.input_dir,
        args.out_dir,
        recursive=args.recursive,
        scale=args.scale,
        target_dpi=args.dpi,
        target_width_cm=args.target_width_cm,
        fmt=args.format,
        backend=args.backend,
        model=args.model,
        deblur_strength=args.deblur,
        denoise_strength=args.denoise,
        tile_size=args.tile,
        precision=args.precision,
        gpu_id=args.gpu_id,
        make_contact_sheet=not args.no_contact_sheet,
        allow_same_dir=args.allow_same_dir,
    )
    if args.json:
        _print_json(manifest)
    else:
        print(f"Processed {manifest['processed']}/{manifest['total_found']} images (failed: {manifest['failed']})")
        print(f"Manifest: {manifest['manifest_path']}")
        if manifest["results"]:
            first = manifest["results"][0]
            print(f"Backend used: {first['backend_used']} (AI SR: {first['is_ai_super_resolution']})")
        for err in manifest["errors"]:
            print(f"  ERROR: {err['input_path']}: {err['error']}", file=sys.stderr)
    return 1 if manifest["failed"] > 0 else 0


def _cmd_audit(args: argparse.Namespace) -> int:
    width_cm = PRINT_WIDTH_PRESETS_CM[args.preset] if args.preset else args.print_width_cm
    report = audit_directory(
        args.directory,
        recursive=not args.no_recursive,
        target_dpi=args.target_dpi,
        print_width_cm=width_cm,
        max_height_cm=args.max_height_cm,
        min_photo_laplacian=args.min_photo_laplacian,
        min_diagram_edge_p95=args.min_diagram_edge_p95,
        suggested_output_dir=args.suggested_out_dir,
    )
    written = write_audit_reports(report, out_json=args.out_json, out_md=args.out_md, out_html=args.out_html)
    if written:
        report["reports_written"] = written

    if args.json:
        _print_json(report)
    else:
        print(render_audit_markdown(report))
        for k, v in written.items():
            print(f"Saved {k} report -> {v}", file=sys.stderr)

    if args.strict and report["summary"]["fail"] > 0:
        return 2
    return 0


def _cmd_preflight(args: argparse.Namespace) -> int:
    if args.list_presets:
        presets = list_preflight_presets()
        if args.json:
            _print_json({"presets": presets})
        else:
            print("Journal & Thesis Preflight Presets:")
            for p in presets:
                print(
                    f"  - {p['name']:22} {p['title']} "
                    f"({p['single_col_mm']}/{p['double_col_mm']} mm, >={p['min_dpi']} DPI)"
                )
        return 0
    if not args.directory:
        raise ValueError("Provide a target directory to audit, or pass --list-presets.")

    report = preflight_directory(
        args.directory,
        preset=args.preset,
        column=args.column,
        recursive=not args.no_recursive,
    )
    written = write_preflight_reports(
        report,
        out_json=args.out_json,
        out_md=args.out_md,
        out_html=args.out_html,
        title=args.title,
    )
    if written:
        report["reports_written"] = written

    if args.json:
        _print_json(report)
    else:
        print(render_preflight_markdown(report))
        for k, v in written.items():
            print(f"Saved {k} preflight report -> {v}", file=sys.stderr)

    if args.strict and report["summary"]["fail"] > 0:
        return 2
    return 0


def _cmd_audit_doc(args: argparse.Namespace) -> int:
    width_cm = PRINT_WIDTH_PRESETS_CM[args.preset] if args.preset else args.print_width_cm
    report = audit_manuscript(
        args.manuscript,
        target_dpi=args.target_dpi,
        print_width_cm=width_cm,
        column_width_cm=args.column_width_cm,
        max_height_cm=args.max_height_cm,
        max_aspect_distortion=args.max_distortion,
        min_photo_laplacian=args.min_photo_laplacian,
        min_diagram_edge_p95=args.min_diagram_edge_p95,
    )
    written = write_manuscript_audit_reports(report, out_json=args.out_json, out_md=args.out_md, out_html=args.out_html)
    if written:
        report["reports_written"] = written

    if args.json:
        _print_json(report)
    else:
        print(render_manuscript_audit_markdown(report))
        for k, v in written.items():
            print(f"Saved {k} report -> {v}", file=sys.stderr)

    if args.strict and report["summary"]["fail"] > 0:
        return 2
    return 0


def _cmd_preflight(args: argparse.Namespace) -> int:
    if args.list_presets:
        presets = list_preflight_presets()
        if args.json:
            _print_json({"presets": presets})
        else:
            print("Journal & Thesis Preflight Presets:")
            for p in presets:
                print(
                    f"  - {p['name']:22} {p['title']} "
                    f"({p['single_col_mm']}/{p['double_col_mm']} mm, >={p['min_dpi']} DPI)"
                )
        return 0
    if not args.directory:
        raise ValueError("Provide a target directory to audit, or pass --list-presets.")

    report = preflight_directory(
        args.directory,
        preset=args.preset,
        column=args.column,
        recursive=not args.no_recursive,
    )
    written = write_preflight_reports(
        report,
        out_json=args.out_json,
        out_md=args.out_md,
        out_html=args.out_html,
        title=args.title,
    )
    if written:
        report["reports_written"] = written

    if args.json:
        _print_json(report)
    else:
        print(render_preflight_markdown(report))
        for k, v in written.items():
            print(f"Saved {k} preflight report -> {v}", file=sys.stderr)

    if args.strict and report["summary"]["fail"] > 0:
        return 2
    return 0


def _cmd_replace_doc_figures(args: argparse.Namespace) -> int:
    replacements: dict[str, str] = {}
    if args.map_json:
        from pathlib import Path

        raw_map = json.loads(Path(args.map_json).read_text(encoding="utf-8-sig"))
        if not isinstance(raw_map, dict):
            raise ValueError("--map-json must contain a JSON object of {media_name: replacement_path}.")
        for k, v in raw_map.items():
            replacements[str(k)] = str(v)
    for item in args.map or []:
        if "=" not in item:
            raise ValueError(f"Invalid --map argument '{item}'. Expected MEDIA_NAME=REPLACEMENT_PATH.")
        k, v = item.split("=", 1)
        replacements[k.strip()] = v.strip()

    res = replace_docx_figures(
        args.source_docx,
        args.out,
        replacements=replacements or None,
        from_dir=args.from_dir,
        allow_overwrite=args.allow_overwrite,
    )
    if args.json:
        _print_json(res)
    else:
        print(f"Copied manuscript safely -> {res['output_path']} (source unchanged: {res['source_unchanged']})")
        print(f"Replaced {res['replaced_count']} media file(s); {res['unchanged_media_count']} unchanged.")
        for it in res["replaced_items"]:
            print(
                f"  - {it['old_media_path']} -> {it['new_media_path']} "
                f"({it['old_size_bytes']} B -> {it['new_size_bytes']} B)"
            )
    return 0


def _cmd_templates(args: argparse.Namespace) -> int:
    data = {
        "templates": list_templates(),
        "skins": [s.to_dict() for s in SKINS.values()],
    }
    if args.json:
        _print_json(data)
        return 0
    print("Built-in diagram templates:")
    for t in data["templates"]:
        print(f"  - {t['name']:20} {t['title']}: {t['description']}")
    print("\nSkins:")
    for s in data["skins"]:
        print(f"  - {s['name']:12} ({s['polarity']:5}) {s['description']}")
    return 0


def _cmd_diagram(args: argparse.Namespace) -> int:
    res = render_diagram_from_file(
        args.spec,
        args.out_dir,
        template=args.template,
        skin_name=args.skin,
        dpi=args.dpi,
        export_png=not args.no_png,
        font_source=args.font_source,
        rasterizer=args.rasterizer,
    )
    if args.json:
        _print_json(res)
    else:
        print(f"Rendered '{res['slug']}' ({res['template']}, skin={res['skin']})")
        print(f"  HTML: {res['html_path']}")
        print(f"  SVG : {res['svg_path']} (geometry_ok={res['geometry_check']['passed']})")
        if res["png_path"]:
            print(f"  PNG : {res['png_path']} ({res['png_size'][0]}x{res['png_size'][1]} @ {res['png_dpi']} DPI via {res['rasterizer_used']})")
        else:
            print("  PNG : skipped")
        for w in res["warnings"]:
            print(f"  WARNING: {w}", file=sys.stderr)
    return 0


def _cmd_plot_csv(args: argparse.Namespace) -> int:
    y_cols = [c.strip() for c in args.y_cols.split(",") if c.strip()] if args.y_cols else None
    res = render_csv_plot(
        data_path=args.data,
        out_dir=args.out_dir,
        kind=args.kind,
        title=args.title,
        subtitle=args.subtitle or "",
        slug=args.slug,
        x_col=args.x_col,
        y_col=args.y_col,
        y_cols=y_cols,
        series_col=args.series_col,
        err_col=args.err_col,
        ci_low_col=args.ci_low_col,
        ci_high_col=args.ci_high_col,
        label_col=args.label_col,
        x_label=args.x_label or "",
        y_label=args.y_label or "",
        palette=args.palette,
        skin_name=args.skin,
        error_style=args.error_style,
        significance=args.sig,
        pareto=args.pareto,
        colormap=args.colormap,
        normalize_rows=args.normalize_rows,
        show_values=not args.no_values,
        ref_y=args.ref_y,
        ref_label=args.ref_label or "",
        width=args.width,
        height=args.height,
        dpi=args.dpi,
        export_png=not args.no_png,
        font_source=args.font_source,
        rasterizer=args.rasterizer,
    )
    if args.json:
        _print_json(res)
    else:
        print(f"Compiled '{res['slug']}' (plot-csv:{res['kind']}, palette={res['palette']}, skin={res['skin']})")
        print(f"  HTML: {res['html_path']}")
        print(f"  SVG : {res['svg_path']} (geometry_ok={res['geometry_check']['passed']})")
        if res["png_path"]:
            print(f"  PNG : {res['png_path']} ({res['png_size'][0]}x{res['png_size'][1]} @ {res['png_dpi']} DPI via {res['rasterizer_used']})")
        else:
            print("  PNG : skipped")
        for w in res["warnings"]:
            print(f"  WARNING: {w}", file=sys.stderr)
    return 0


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="agent-sci-media",
        description="Scientific image super-resolution/deblurring, publication vector diagrams, and read-only thesis figure auditing.",
    )
    parser.add_argument("--version", action="version", version=f"%(prog)s {__version__}")
    sub = parser.add_subparsers(dest="command", required=True)

    p_back = sub.add_parser("backends", help="Probe available enhancement backends and SVG->PNG rasterizers.")
    p_back.add_argument("--json", action="store_true")
    p_back.set_defaults(func=_cmd_backends)

    p_doc = sub.add_parser(
        "doctor",
        help="Diagnose local AI SR engines, weights, PyTorch/CUDA, OpenCV, and SVG->PNG rasterizers with copy-pasteable setup instructions.",
    )
    p_doc.add_argument("--json", action="store_true")
    p_doc.set_defaults(func=_cmd_doctor)

    p_enh = sub.add_parser("enhance", help="Enhance/upscale one image with DPI metadata and comparison sheet.")
    p_enh.add_argument("input", help="Input image path.")
    p_enh.add_argument("--out", help="Output file path.")
    p_enh.add_argument("--scale", type=float, default=2.0, help="Upscale factor (0.25..4.0).")
    p_enh.add_argument("--dpi", type=int, default=300, help="Target DPI metadata (e.g., 300 or 600).")
    p_enh.add_argument("--target-width-cm", type=float, help="Auto-compute scale to hit --dpi at this print width (cm).")
    p_enh.add_argument("--format", default="png", choices=["auto", "png", "tiff", "jpg", "webp"])
    p_enh.add_argument("--backend", default="auto", choices=list(ALL_BACKENDS))
    p_enh.add_argument("--model", help="Real-ESRGAN model name.")
    p_enh.add_argument("--deblur", type=float, default=0.5, help="Classical RL/unsharp strength (0..1).")
    p_enh.add_argument("--denoise", type=float, default=0.2, help="Denoise / DNI strength (0..1).")
    p_enh.add_argument("--tile", type=int, default=0, help="Tile size for Real-ESRGAN (0=auto/none).")
    p_enh.add_argument("--precision", default="fp16", choices=["fp16", "fp32", "bf16"])
    p_enh.add_argument("--gpu-id", type=int, default=None)
    p_enh.add_argument("--tiff-compression", default="tiff_lzw", choices=["tiff_lzw", "tiff_adobe_deflate", "none"])
    p_enh.add_argument("--contact-sheet", help="Explicit output path for before/after PNG contact sheet.")
    p_enh.add_argument("--no-contact-sheet", action="store_true")
    p_enh.add_argument("--allow-overwrite", action="store_true")
    p_enh.add_argument("--json", action="store_true")
    p_enh.set_defaults(func=_cmd_enhance)

    p_batch = sub.add_parser("batch-enhance", help="Batch-enhance a directory into a separate output directory.")
    p_batch.add_argument("input_dir")
    p_batch.add_argument("--out-dir", required=True)
    p_batch.add_argument("--recursive", action="store_true")
    p_batch.add_argument("--scale", type=float, default=2.0)
    p_batch.add_argument("--dpi", type=int, default=300)
    p_batch.add_argument("--target-width-cm", type=float)
    p_batch.add_argument("--format", default="png", choices=["auto", "png", "tiff", "jpg", "webp"])
    p_batch.add_argument("--backend", default="auto", choices=list(ALL_BACKENDS))
    p_batch.add_argument("--model")
    p_batch.add_argument("--deblur", type=float, default=0.5)
    p_batch.add_argument("--denoise", type=float, default=0.2)
    p_batch.add_argument("--tile", type=int, default=0)
    p_batch.add_argument("--precision", default="fp16", choices=["fp16", "fp32", "bf16"])
    p_batch.add_argument("--gpu-id", type=int, default=None)
    p_batch.add_argument("--no-contact-sheet", action="store_true")
    p_batch.add_argument("--allow-same-dir", action="store_true")
    p_batch.add_argument("--json", action="store_true")
    p_batch.set_defaults(func=_cmd_batch_enhance)

    p_aud = sub.add_parser("audit", help="Read-only thesis/paper figure auditor (DPI, aspect ratio, blur).")
    p_aud.add_argument("directory", help="Directory to scan (strictly read-only).")
    p_aud.add_argument("--no-recursive", action="store_true")
    p_aud.add_argument("--target-dpi", type=int, default=300)
    p_aud.add_argument("--print-width-cm", type=float, default=15.0)
    p_aud.add_argument("--preset", choices=list(PRINT_WIDTH_PRESETS_CM.keys()))
    p_aud.add_argument("--max-height-cm", type=float, default=22.0)
    p_aud.add_argument("--min-photo-laplacian", type=float, default=80.0)
    p_aud.add_argument("--min-diagram-edge-p95", type=float, default=65.0)
    p_aud.add_argument("--suggested-out-dir")
    p_aud.add_argument("--out-json")
    p_aud.add_argument("--out-md")
    p_aud.add_argument("--out-html", help="Write an interactive zero-CDN visual triage HTML report with embedded thumbnails.")
    p_aud.add_argument("--strict", action="store_true", help="Exit 2 if any figure fails audit.")
    p_aud.add_argument("--json", action="store_true")
    p_aud.set_defaults(func=_cmd_audit)

    p_pre = sub.add_parser(
        "preflight",
        help="Journal/thesis figure compliance preflight for PNG/JPG/SVG/PDF (IEEE, Nature, Springer LNCS, CN Thesis).",
    )
    p_pre.add_argument("directory", nargs="?", help="Directory to audit (strictly read-only).")
    p_pre.add_argument(
        "--preset",
        default="ieee_trans",
        choices=list(JOURNAL_PREFLIGHT_PRESETS.keys()),
        help="Publication preset (default: ieee_trans).",
    )
    p_pre.add_argument("--column", default="auto", choices=["auto", "single", "double"])
    p_pre.add_argument("--no-recursive", action="store_true")
    p_pre.add_argument("--list-presets", action="store_true", help="List built-in journal/thesis presets and exit.")
    p_pre.add_argument("--out-json", help="Write preflight JSON report outside the audited directory.")
    p_pre.add_argument("--out-md", help="Write preflight Markdown checklist outside the audited directory.")
    p_pre.add_argument("--out-html", help="Write Zero-CDN offline HTML reviewer checklist outside the audited directory.")
    p_pre.add_argument("--title", help="Optional title override for HTML preflight report.")
    p_pre.add_argument("--strict", action="store_true", help="Exit 2 if any figure fails compliance.")
    p_pre.add_argument("--json", action="store_true")
    p_pre.set_defaults(func=_cmd_preflight)

    p_adoc = sub.add_parser(
        "audit-doc",
        help="Strictly read-only full-manuscript figure auditor for .docx (word/media + display size) and .tex (\\includegraphics).",
    )
    p_adoc.add_argument("manuscript", help="Path to .docx or .tex manuscript (strictly read-only).")
    p_adoc.add_argument("--target-dpi", type=int, default=300)
    p_adoc.add_argument("--print-width-cm", type=float, default=15.0)
    p_adoc.add_argument("--column-width-cm", type=float, help="Optional \\columnwidth override for two-column .tex manuscripts.")
    p_adoc.add_argument("--preset", choices=list(PRINT_WIDTH_PRESETS_CM.keys()))
    p_adoc.add_argument("--max-height-cm", type=float, default=22.0)
    p_adoc.add_argument("--max-distortion", type=float, default=0.05, help="Max aspect ratio distortion ratio before warning (default 0.05 = 5%%).")
    p_adoc.add_argument("--min-photo-laplacian", type=float, default=80.0)
    p_adoc.add_argument("--min-diagram-edge-p95", type=float, default=65.0)
    p_adoc.add_argument("--out-json")
    p_adoc.add_argument("--out-md")
    p_adoc.add_argument("--out-html", help="Write an interactive zero-CDN visual triage HTML report with embedded thumbnails.")
    p_adoc.add_argument("--strict", action="store_true", help="Exit 2 if any figure fails audit.")
    p_adoc.add_argument("--json", action="store_true")
    p_adoc.set_defaults(func=_cmd_audit_doc)

    p_rep = sub.add_parser(
        "replace-doc-figures",
        help="Safely copy a .docx manuscript to a new --out path and swap specified word/media/* entries without mutating the original.",
    )
    p_rep.add_argument("source_docx", help="Original .docx manuscript (never mutated).")
    p_rep.add_argument("--out", required=True, help="Distinct destination .docx path.")
    p_rep.add_argument(
        "--map",
        action="append",
        metavar="MEDIA=PATH",
        help="Swap one media entry (e.g., image1.png=enhanced/image1.png or word/media/image1.jpg=enhanced/image1.png). Repeatable.",
    )
    p_rep.add_argument("--map-json", help="JSON file mapping media names to replacement image paths.")
    p_rep.add_argument("--from-dir", help="Auto-match replacement images by filename or stem from a directory.")
    p_rep.add_argument("--allow-overwrite", action="store_true", help="Allow overwriting an existing distinct --out file.")
    p_rep.add_argument("--json", action="store_true")
    p_rep.set_defaults(func=_cmd_replace_doc_figures)

    p_tpl = sub.add_parser("templates", help="List built-in diagram templates and color skins.")
    p_tpl.add_argument("--json", action="store_true")
    p_tpl.set_defaults(func=_cmd_templates)

    p_dia = sub.add_parser("diagram", help="Render JSON/YAML spec to HTML + standalone SVG + high-DPI PNG.")
    p_dia.add_argument("spec", help="Path to JSON or YAML diagram specification.")
    p_dia.add_argument("--out-dir", required=True)
    p_dia.add_argument("--template", choices=list(TEMPLATE_CATALOG.keys()))
    p_dia.add_argument("--skin", choices=list(SKINS.keys()))
    p_dia.add_argument("--dpi", type=int, default=300)
    p_dia.add_argument("--no-png", action="store_true")
    p_dia.add_argument("--font-source", default="system", choices=["system", "web"])
    p_dia.add_argument("--rasterizer", default="auto")
    p_dia.add_argument("--json", action="store_true")
    p_dia.set_defaults(func=_cmd_diagram)

    p_plot = sub.add_parser(
        "plot-csv",
        help="Compile raw experiment .csv/.tsv/.json directly into colorblind-safe publication SVG + HTML + 300-DPI PNG (zero matplotlib).",
    )
    p_plot.add_argument("data", help="Input .csv, .tsv, or .json experiment data file.")
    p_plot.add_argument("--out-dir", required=True, help="Output directory for .svg, .html, and .png.")
    p_plot.add_argument("--kind", default="line", choices=list(SUPPORTED_PLOT_KINDS))
    p_plot.add_argument("--title", default=None)
    p_plot.add_argument("--subtitle", default="")
    p_plot.add_argument("--slug", default=None)
    p_plot.add_argument("--x-col", default=None)
    p_plot.add_argument("--y-col", default=None)
    p_plot.add_argument("--y-cols", default=None, help="Comma-separated Y series column names.")
    p_plot.add_argument("--series-col", default=None, help="Grouping column for tidy/long CSV or scatter plots.")
    p_plot.add_argument("--err-col", default=None)
    p_plot.add_argument("--ci-low-col", default=None)
    p_plot.add_argument("--ci-high-col", default=None)
    p_plot.add_argument("--label-col", default=None)
    p_plot.add_argument("--x-label", default="")
    p_plot.add_argument("--y-label", default="")
    p_plot.add_argument("--palette", default="okabe-ito", choices=list(SUPPORTED_PALETTES))
    p_plot.add_argument("--skin", default="academic", choices=list(SKINS.keys()))
    p_plot.add_argument("--error-style", default="band", choices=["band", "bars", "both"])
    p_plot.add_argument("--sig", action="append", metavar="GROUP:A:B:LABEL", help="Statistical significance bracket (repeatable).")
    p_plot.add_argument("--pareto", default="max-y,min-x", choices=list(SUPPORTED_PARETO_MODES))
    p_plot.add_argument("--colormap", default="auto", choices=["auto", *SUPPORTED_COLORMAPS])
    p_plot.add_argument("--normalize-rows", action="store_true", help="Normalize heatmap rows to percentages.")
    p_plot.add_argument("--no-values", action="store_true", help="Hide bar value labels.")
    p_plot.add_argument("--ref-y", type=float, default=None)
    p_plot.add_argument("--ref-label", default="")
    p_plot.add_argument("--width", type=int, default=880)
    p_plot.add_argument("--height", type=int, default=520)
    p_plot.add_argument("--dpi", type=int, default=300)
    p_plot.add_argument("--no-png", action="store_true")
    p_plot.add_argument("--font-source", default="system", choices=["system", "web"])
    p_plot.add_argument("--rasterizer", default="auto")
    p_plot.add_argument("--json", action="store_true")
    p_plot.set_defaults(func=_cmd_plot_csv)

    p_mcp = sub.add_parser("mcp", help="Run stdio JSON-RPC 2.0 MCP server.")
    p_mcp.set_defaults(func=lambda _args: serve_stdio())

    return parser


def main(argv: list[str] | None = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)
    return int(args.func(args))


if __name__ == "__main__":
    raise SystemExit(main())
