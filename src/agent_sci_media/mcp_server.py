"""Zero-SDK stdio JSON-RPC 2.0 MCP Server exposing agent-sci-media tools."""

from __future__ import annotations

import json
import sys
from pathlib import Path
from typing import Any

from PIL import Image

from agent_sci_media import __version__
from agent_sci_media.audit import PRINT_WIDTH_PRESETS_CM, audit_directory, write_audit_reports
from agent_sci_media.backends import list_backends_report
from agent_sci_media.diagram import (
    TEMPLATE_CATALOG,
    list_templates,
    render_diagram,
    render_diagram_from_file,
)
from agent_sci_media.diagram.themes import SKINS
from agent_sci_media.doctor import run_doctor
from agent_sci_media.enhance import batch_enhance_images, compute_sharpness_metrics, enhance_image
from agent_sci_media.manuscript import audit_manuscript, write_manuscript_audit_reports

TOOLS: list[dict[str, Any]] = [
    {
        "name": "doctor",
        "description": "Honest local environment diagnostic checking realesrgan-ncnn-vulkan, model weight directories, PyTorch/CUDA, Pillow/NumPy/OpenCV, Playwright/Edge/Chrome/CairoSVG, GPU availability, and copy-pasteable installation instructions.",
        "inputSchema": {"type": "object", "properties": {}},
    },
    {
        "name": "list_backends",
        "description": "Probe available super-resolution backends (realesrgan-ncnn-vulkan, PyTorch Real-ESRGAN, OpenCV classical fallback, Pillow/NumPy classical fallback), SR model catalog, and SVG->PNG rasterizers (Playwright/Edge/Chrome/CairoSVG).",
        "inputSchema": {"type": "object", "properties": {}},
    },
    {
        "name": "get_image_metrics",
        "description": "Read-only inspection of a single image's pixel dimensions, DPI metadata, aspect ratio, blur/sharpness metrics (Laplacian variance, Tenengrad energy, edge p95, FFT high-frequency ratio), and heuristic kind (photo/diagram_or_ui/icon_or_logo).",
        "inputSchema": {
            "type": "object",
            "properties": {"image_path": {"type": "string"}},
            "required": ["image_path"],
        },
    },
    {
        "name": "audit_images",
        "description": "Strictly read-only scan of a paper/thesis figure directory. Flags missing/low DPI metadata, low effective DPI for a print width, blur/softness, extreme aspect ratios, and lossy diagram JPEGs. Optionally writes JSON/Markdown reports outside the scanned directory.",
        "inputSchema": {
            "type": "object",
            "properties": {
                "directory": {"type": "string"},
                "recursive": {"type": "boolean", "default": True},
                "target_dpi": {"type": "integer", "default": 300},
                "print_width_cm": {"type": "number", "default": 15.0},
                "preset": {"type": "string", "enum": list(PRINT_WIDTH_PRESETS_CM.keys())},
                "max_height_cm": {"type": "number", "default": 22.0},
                "min_photo_laplacian": {"type": "number", "default": 80.0},
                "min_diagram_edge_p95": {"type": "number", "default": 65.0},
                "out_json": {"type": "string"},
                "out_md": {"type": "string"},
            },
            "required": ["directory"],
        },
    },
    {
        "name": "audit_manuscript",
        "description": "Strictly read-only full-manuscript figure audit for .docx (parses word/media/* and word/document.xml print extents) and .tex (parses \\includegraphics display dimensions). Flags low effective print DPI, aspect distortion, missing files, blur, and unreferenced media.",
        "inputSchema": {
            "type": "object",
            "properties": {
                "manuscript_path": {"type": "string"},
                "target_dpi": {"type": "integer", "default": 300},
                "print_width_cm": {"type": "number", "default": 15.0},
                "column_width_cm": {"type": "number"},
                "preset": {"type": "string", "enum": list(PRINT_WIDTH_PRESETS_CM.keys())},
                "max_height_cm": {"type": "number", "default": 22.0},
                "max_aspect_distortion": {"type": "number", "default": 0.05},
                "min_photo_laplacian": {"type": "number", "default": 80.0},
                "min_diagram_edge_p95": {"type": "number", "default": 65.0},
                "out_json": {"type": "string"},
                "out_md": {"type": "string"},
            },
            "required": ["manuscript_path"],
        },
    },
    {
        "name": "enhance_image",
        "description": "Upscale/deblur a single image via multi-backend routing (AI Real-ESRGAN if installed, otherwise honest deterministic classical fallback), stamp 300/600 DPI metadata, export lossless PNG/TIFF/WebP or JPEG, and generate a before/after ROI contact sheet.",
        "inputSchema": {
            "type": "object",
            "properties": {
                "input_path": {"type": "string"},
                "output_path": {"type": "string"},
                "scale": {"type": "number", "default": 2.0},
                "target_dpi": {"type": "integer", "default": 300},
                "target_width_cm": {"type": "number"},
                "format": {"type": "string", "enum": ["auto", "png", "tiff", "jpg", "webp"], "default": "png"},
                "backend": {"type": "string", "enum": ["auto", "realesrgan_ncnn_vulkan", "realesrgan_pytorch", "opencv_classic", "pillow_numpy_classic"], "default": "auto"},
                "model": {"type": "string"},
                "deblur_strength": {"type": "number", "default": 0.5},
                "denoise_strength": {"type": "number", "default": 0.2},
                "tile_size": {"type": "integer", "default": 0},
                "precision": {"type": "string", "enum": ["fp16", "fp32", "bf16"], "default": "fp16"},
                "make_contact_sheet": {"type": "boolean", "default": True},
            },
            "required": ["input_path"],
        },
    },
    {
        "name": "batch_enhance_images",
        "description": "Batch-enhance all raster images in a directory into a separate output directory, writing batch_manifest.json with honest backend provenance and optional contact sheets.",
        "inputSchema": {
            "type": "object",
            "properties": {
                "input_dir": {"type": "string"},
                "output_dir": {"type": "string"},
                "recursive": {"type": "boolean", "default": False},
                "scale": {"type": "number", "default": 2.0},
                "target_dpi": {"type": "integer", "default": 300},
                "target_width_cm": {"type": "number"},
                "format": {"type": "string", "enum": ["auto", "png", "tiff", "jpg", "webp"], "default": "png"},
                "backend": {"type": "string", "enum": ["auto", "realesrgan_ncnn_vulkan", "realesrgan_pytorch", "opencv_classic", "pillow_numpy_classic"], "default": "auto"},
                "model": {"type": "string"},
                "deblur_strength": {"type": "number", "default": 0.5},
                "denoise_strength": {"type": "number", "default": 0.2},
                "make_contact_sheet": {"type": "boolean", "default": True},
            },
            "required": ["input_dir", "output_dir"],
        },
    },
    {
        "name": "list_diagram_templates",
        "description": f"List built-in publication vector diagram templates ({', '.join(TEMPLATE_CATALOG.keys())}) and contrast-verified color skins.",
        "inputSchema": {"type": "object", "properties": {}},
    },
    {
        "name": "render_diagram",
        "description": "Render a JSON/YAML spec file or inline spec object into a self-contained HTML file, accessible standalone XML-valid SVG, and high-DPI PNG (300/600 DPI) via auto-detected Playwright/Edge/Chrome/CairoSVG.",
        "inputSchema": {
            "type": "object",
            "properties": {
                "spec_path": {"type": "string"},
                "spec": {"type": "object"},
                "out_dir": {"type": "string"},
                "template": {"type": "string", "enum": list(TEMPLATE_CATALOG.keys())},
                "skin": {"type": "string", "enum": list(SKINS.keys())},
                "dpi": {"type": "integer", "default": 300},
                "export_png": {"type": "boolean", "default": True},
                "font_source": {"type": "string", "enum": ["system", "web"], "default": "system"},
                "rasterizer": {"type": "string", "default": "auto"},
            },
            "required": ["out_dir"],
        },
    },
]


def dispatch_tool(name: str, args: dict[str, Any]) -> dict[str, Any]:
    if name == "doctor":
        return run_doctor()

    if name == "list_backends":
        return list_backends_report()

    if name == "get_image_metrics":
        p = Path(args["image_path"]).resolve()
        if not p.is_file():
            raise FileNotFoundError(f"Image not found: {p}")
        with Image.open(p) as im:
            has_alpha = im.mode in ("RGBA", "LA") or (im.mode == "P" and "transparency" in im.info)
            m = compute_sharpness_metrics(im, has_alpha=has_alpha).to_dict()
            m["path"] = str(p)
            m["format"] = im.format
            m["mode"] = im.mode
            m["file_size_bytes"] = p.stat().st_size
            dpi = im.info.get("dpi")
            m["metadata_dpi"] = [round(float(dpi[0]), 2), round(float(dpi[1]), 2)] if isinstance(dpi, tuple) and len(dpi) >= 2 else None
            return m

    if name == "audit_images":
        preset = args.get("preset")
        width_cm = PRINT_WIDTH_PRESETS_CM[preset] if preset else float(args.get("print_width_cm", 15.0))
        report = audit_directory(
            args["directory"],
            recursive=bool(args.get("recursive", True)),
            target_dpi=int(args.get("target_dpi", 300)),
            print_width_cm=width_cm,
            max_height_cm=float(args.get("max_height_cm", 22.0)),
            min_photo_laplacian=float(args.get("min_photo_laplacian", 80.0)),
            min_diagram_edge_p95=float(args.get("min_diagram_edge_p95", 65.0)),
        )
        written = write_audit_reports(report, out_json=args.get("out_json"), out_md=args.get("out_md"))
        if written:
            report["reports_written"] = written
        return report

    if name == "audit_manuscript":
        preset = args.get("preset")
        width_cm = PRINT_WIDTH_PRESETS_CM[preset] if preset else float(args.get("print_width_cm", 15.0))
        report = audit_manuscript(
            args["manuscript_path"],
            target_dpi=int(args.get("target_dpi", 300)),
            print_width_cm=width_cm,
            column_width_cm=float(args["column_width_cm"]) if args.get("column_width_cm") is not None else None,
            max_height_cm=float(args.get("max_height_cm", 22.0)),
            max_aspect_distortion=float(args.get("max_aspect_distortion", 0.05)),
            min_photo_laplacian=float(args.get("min_photo_laplacian", 80.0)),
            min_diagram_edge_p95=float(args.get("min_diagram_edge_p95", 65.0)),
        )
        written = write_manuscript_audit_reports(report, out_json=args.get("out_json"), out_md=args.get("out_md"))
        if written:
            report["reports_written"] = written
        return report

    if name == "enhance_image":
        res = enhance_image(
            args["input_path"],
            args.get("output_path"),
            scale=args.get("scale", 2.0),
            target_dpi=int(args.get("target_dpi", 300)),
            target_width_cm=args.get("target_width_cm"),
            fmt=str(args.get("format", "png")),
            backend=str(args.get("backend", "auto")),
            model=args.get("model"),
            deblur_strength=float(args.get("deblur_strength", 0.5)),
            denoise_strength=float(args.get("denoise_strength", 0.2)),
            tile_size=int(args.get("tile_size", 0)),
            precision=str(args.get("precision", "fp16")),
            make_contact_sheet=bool(args.get("make_contact_sheet", True)),
        )
        return res.to_dict()

    if name == "batch_enhance_images":
        return batch_enhance_images(
            args["input_dir"],
            args["output_dir"],
            recursive=bool(args.get("recursive", False)),
            scale=args.get("scale", 2.0),
            target_dpi=int(args.get("target_dpi", 300)),
            target_width_cm=args.get("target_width_cm"),
            fmt=str(args.get("format", "png")),
            backend=str(args.get("backend", "auto")),
            model=args.get("model"),
            deblur_strength=float(args.get("deblur_strength", 0.5)),
            denoise_strength=float(args.get("denoise_strength", 0.2)),
            make_contact_sheet=bool(args.get("make_contact_sheet", True)),
        )

    if name == "list_diagram_templates":
        return {
            "templates": list_templates(),
            "skins": [s.to_dict() for s in SKINS.values()],
        }

    if name == "render_diagram":
        kwargs = {
            "template": args.get("template"),
            "skin_name": args.get("skin"),
            "dpi": int(args.get("dpi", 300)),
            "export_png": bool(args.get("export_png", True)),
            "font_source": str(args.get("font_source", "system")),
            "rasterizer": str(args.get("rasterizer", "auto")),
        }
        if args.get("spec") is not None:
            return render_diagram(args["spec"], args["out_dir"], **kwargs)
        if args.get("spec_path"):
            return render_diagram_from_file(args["spec_path"], args["out_dir"], **kwargs)
        raise ValueError("Provide either 'spec_path' or inline 'spec' object.")

    raise ValueError(f"Unknown MCP tool: {name}")


def handle_jsonrpc_message(msg: dict[str, Any]) -> dict[str, Any] | None:
    method = msg.get("method")
    msg_id = msg.get("id")
    if method == "notifications/initialized":
        return None
    if method == "ping":
        return {"jsonrpc": "2.0", "id": msg_id, "result": {}}
    if method == "initialize":
        return {
            "jsonrpc": "2.0",
            "id": msg_id,
            "result": {
                "protocolVersion": "2024-11-05",
                "capabilities": {"tools": {}},
                "serverInfo": {"name": "agent-sci-media", "version": __version__},
            },
        }
    if method == "tools/list":
        return {"jsonrpc": "2.0", "id": msg_id, "result": {"tools": TOOLS}}
    if method == "tools/call":
        params = msg.get("params", {})
        tname = params.get("name", "")
        targs = params.get("arguments", {}) or {}
        try:
            payload = dispatch_tool(tname, targs)
            return {
                "jsonrpc": "2.0",
                "id": msg_id,
                "result": {
                    "content": [{"type": "text", "text": json.dumps(payload, ensure_ascii=False, indent=2)}],
                    "isError": False,
                },
            }
        except Exception as exc:
            return {
                "jsonrpc": "2.0",
                "id": msg_id,
                "result": {
                    "content": [{"type": "text", "text": f"[ERROR] {exc}"}],
                    "isError": True,
                },
            }
    return {
        "jsonrpc": "2.0",
        "id": msg_id,
        "error": {"code": -32601, "message": f"Method not found: {method}"},
    }


def serve_stdio() -> int:
    for raw in sys.stdin:
        line = raw.strip()
        if not line:
            continue
        try:
            msg = json.loads(line)
        except json.JSONDecodeError:
            continue
        resp = handle_jsonrpc_message(msg)
        if resp is not None:
            sys.stdout.write(json.dumps(resp, ensure_ascii=False) + "\n")
            sys.stdout.flush()
    return 0
