"""Image enhancement, publication DPI standardization, and before/after contact sheets."""

from __future__ import annotations

import json
import math
from dataclasses import asdict, dataclass, field
from pathlib import Path
from typing import Any

import numpy as np
from PIL import Image, ImageDraw, ImageFont

from agent_sci_media.backends import ResolvedBackend, run_backend, select_backend

IMAGE_EXTENSIONS = {".png", ".jpg", ".jpeg", ".tif", ".tiff", ".bmp", ".webp"}


@dataclass
class SharpnessMetrics:
    width: int
    height: int
    laplacian_var: float
    tenengrad_energy: float
    edge_sharpness_p95: float
    hf_energy_ratio: float
    flat_pixel_ratio: float
    kind_guess: str  # "photo" | "diagram_or_ui" | "icon_or_logo"

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


@dataclass
class EnhanceResult:
    input_path: str
    output_path: str
    contact_sheet_path: str | None
    format: str
    scale_used: float
    target_dpi: int
    original_size: tuple[int, int]
    output_size: tuple[int, int]
    original_file_bytes: int
    output_file_bytes: int
    backend_requested: str
    backend_used: str
    is_ai_super_resolution: bool
    model_used: str
    fallback_reasons: list[str] = field(default_factory=list)
    warnings: list[str] = field(default_factory=list)
    metrics_before: dict[str, Any] = field(default_factory=dict)
    metrics_after: dict[str, Any] = field(default_factory=dict)
    bilinear_baseline_laplacian_var: float = 0.0
    sharpness_gain_vs_bilinear: float = 1.0

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


def _load_ui_font(size: int, *, bold: bool = False) -> ImageFont.ImageFont | ImageFont.FreeTypeFont:
    candidates: list[str] = []
    if bold:
        candidates.extend(
            [
                r"C:\Windows\Fonts\msyhbd.ttc",
                r"C:\Windows\Fonts\segoeuib.ttf",
                r"C:\Windows\Fonts\arialbd.ttf",
                "/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf",
                "/System/Library/Fonts/Helvetica.ttc",
            ]
        )
    else:
        candidates.extend(
            [
                r"C:\Windows\Fonts\msyh.ttc",
                r"C:\Windows\Fonts\segoeui.ttf",
                r"C:\Windows\Fonts\arial.ttf",
                "/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf",
                "/System/Library/Fonts/Helvetica.ttc",
            ]
        )
    for path in candidates:
        if Path(path).is_file():
            try:
                return ImageFont.truetype(path, size=size)
            except OSError:
                continue
    return ImageFont.load_default()


def _to_luma_float(image: Image.Image) -> np.ndarray:
    """Convert any PIL Image (including RGBA) onto white background and return float64 luma [0..255]."""
    if image.mode in ("RGBA", "LA") or (image.mode == "P" and "transparency" in image.info):
        rgba = image.convert("RGBA")
        bg = Image.new("RGBA", rgba.size, (255, 255, 255, 255))
        gray = Image.alpha_composite(bg, rgba).convert("L")
    else:
        gray = image.convert("L")
    return np.asarray(gray, dtype=np.float64)


def compute_sharpness_metrics(image: Image.Image, *, has_alpha: bool = False) -> SharpnessMetrics:
    """Compute vectorized optical blur/sharpness metrics without requiring OpenCV."""
    w, h = image.size
    luma = _to_luma_float(image)

    # Downsample very large images solely for FFT runtime safety while keeping gradients exact on native <=2400px
    if max(w, h) >= 3:
        # 3x3 discrete Laplacian: [0,1,0; 1,-4,1; 0,1,0]
        lap = (
            luma[:-2, 1:-1]
            + luma[2:, 1:-1]
            + luma[1:-1, :-2]
            + luma[1:-1, 2:]
            - 4.0 * luma[1:-1, 1:-1]
        )
        lap_var = float(np.var(lap))

        # 3x3 Sobel gradients
        gx = (
            -luma[:-2, :-2]
            + luma[:-2, 2:]
            - 2.0 * luma[1:-1, :-2]
            + 2.0 * luma[1:-1, 2:]
            - luma[2:, :-2]
            + luma[2:, 2:]
        )
        gy = (
            -luma[:-2, :-2]
            - 2.0 * luma[:-2, 1:-1]
            - luma[:-2, 2:]
            + luma[2:, :-2]
            + 2.0 * luma[2:, 1:-1]
            + luma[2:, 2:]
        )
        grad_sq = gx * gx + gy * gy
        grad_mag = np.sqrt(grad_sq)
        tenengrad = float(np.mean(grad_sq))
        # Measure edge sharpness on active edge pixels so sparse white-background diagrams are not misjudged
        active_edges = grad_mag[grad_mag >= 12.0]
        edge_p95 = float(np.percentile(active_edges, 90)) if active_edges.size > 0 else 0.0
        flat_ratio = float(np.mean(grad_mag < 8.0))
    else:
        lap_var = 0.0
        tenengrad = 0.0
        edge_p95 = 0.0
        flat_ratio = 1.0

    # FFT high-frequency energy ratio on a bounded central crop/downsample (<=512px)
    fft_img = luma
    if max(fft_img.shape) > 512:
        step = max(1, int(math.ceil(max(fft_img.shape) / 512)))
        fft_img = fft_img[::step, ::step]
    fh, fw = fft_img.shape
    if fh >= 8 and fw >= 8:
        fft_centered = fft_img - np.mean(fft_img)
        spec = np.abs(np.fft.fftshift(np.fft.fft2(fft_centered))) ** 2
        cy, cx = fh / 2.0, fw / 2.0
        yy, xx = np.ogrid[:fh, :fw]
        dist = np.sqrt(((yy - cy) / (fh / 2.0)) ** 2 + ((xx - cx) / (fw / 2.0)) ** 2)
        total_energy = float(np.sum(spec))
        hf_energy = float(np.sum(spec[dist >= 0.30])) if total_energy > 1e-9 else 0.0
        hf_ratio = hf_energy / total_energy if total_energy > 1e-9 else 0.0
    else:
        hf_ratio = 0.0

    # Heuristic kind classification so flat-background diagrams aren't misjudged as blurry photos
    if max(w, h) <= 450 and (has_alpha or flat_ratio >= 0.50):
        kind = "icon_or_logo"
    elif flat_ratio >= 0.65:
        kind = "diagram_or_ui"
    else:
        kind = "photo"

    return SharpnessMetrics(
        width=w,
        height=h,
        laplacian_var=round(lap_var, 2),
        tenengrad_energy=round(tenengrad, 2),
        edge_sharpness_p95=round(edge_p95, 2),
        hf_energy_ratio=round(hf_ratio, 4),
        flat_pixel_ratio=round(flat_ratio, 4),
        kind_guess=kind,
    )


def _find_best_roi_box(image: Image.Image, roi_w: int, roi_h: int) -> tuple[int, int, int, int]:
    """Pick the highest-gradient-energy window so the ROI zoom inspects real detail."""
    w, h = image.size
    rw = min(w, max(16, roi_w))
    rh = min(h, max(16, roi_h))
    if rw == w and rh == h:
        return (0, 0, w, h)

    luma = _to_luma_float(image)
    gx = np.abs(np.diff(luma, axis=1, prepend=luma[:, :1]))
    gy = np.abs(np.diff(luma, axis=0, prepend=luma[:1, :]))
    energy = gx + gy

    stride_x = max(8, rw // 4)
    stride_y = max(8, rh // 4)
    best_score = -1.0
    best_box = ((w - rw) // 2, (h - rh) // 2, (w - rw) // 2 + rw, (h - rh) // 2 + rh)
    for y in range(0, max(1, h - rh + 1), stride_y):
        for x in range(0, max(1, w - rw + 1), stride_x):
            score = float(np.mean(energy[y : y + rh, x : x + rw]))
            if score > best_score:
                best_score = score
                best_box = (x, y, x + rw, y + rh)
    return best_box


def build_contact_sheet(
    original: Image.Image,
    enhanced: Image.Image,
    out_path: Path,
    *,
    title: str,
    resolved: ResolvedBackend,
    target_dpi: int,
    scale_used: float,
    metrics_before: SharpnessMetrics,
    metrics_after: SharpnessMetrics,
    bilinear_lap_var: float,
    sharpness_gain: float,
) -> Path:
    """Render an editorial side-by-side before/after comparison sheet with 2x ROI zoom."""
    paper = (245, 245, 245)
    ink = (45, 49, 66)
    muted = (79, 93, 117)
    rule = (191, 192, 192)
    badge_bg = (15, 118, 110) if resolved.is_ai_super_resolution else (191, 69, 32)
    badge_text = "AI SUPER-RESOLUTION" if resolved.is_ai_super_resolution else "CLASSICAL FALLBACK"

    panel_w = 560
    pad = 28
    header_h = 84
    label_h = 28
    roi_h = 220

    # Fit original and enhanced into matching panel dimensions
    orig_match = original.convert("RGB").resize(enhanced.size, Image.Resampling.BILINEAR)
    aspect = enhanced.height / max(1, enhanced.width)
    panel_h = max(240, min(520, int(round(panel_w * aspect))))

    orig_view = orig_match.resize((panel_w, panel_h), Image.Resampling.LANCZOS)
    enh_view = enhanced.convert("RGB").resize((panel_w, panel_h), Image.Resampling.LANCZOS)

    # High-detail ROI crop at exact enhanced pixel coordinates (shown side-by-side zoomed)
    crop_w = min(enhanced.width, max(64, enhanced.width // 3))
    crop_h = min(enhanced.height, max(48, int(round(crop_w * roi_h / panel_w))))
    roi_box = _find_best_roi_box(enhanced, crop_w, crop_h)
    orig_roi = orig_match.crop(roi_box).resize((panel_w, roi_h), Image.Resampling.NEAREST)
    enh_roi = enhanced.convert("RGB").crop(roi_box).resize((panel_w, roi_h), Image.Resampling.NEAREST)

    # Mark ROI rectangle lightly on top previews
    sx = panel_w / max(1, enhanced.width)
    sy = panel_h / max(1, enhanced.height)
    rect_coords = (
        int(roi_box[0] * sx),
        int(roi_box[1] * sy),
        int(roi_box[2] * sx),
        int(roi_box[3] * sy),
    )
    ImageDraw.Draw(orig_view).rectangle(rect_coords, outline=(191, 69, 32), width=2)
    ImageDraw.Draw(enh_view).rectangle(rect_coords, outline=(191, 69, 32), width=2)

    canvas_w = pad * 3 + panel_w * 2
    canvas_h = header_h + label_h + panel_h + pad + label_h + roi_h + pad + 26
    canvas = Image.new("RGB", (canvas_w, canvas_h), paper)
    draw = ImageDraw.Draw(canvas)

    font_title = _load_ui_font(20, bold=True)
    font_meta = _load_ui_font(13, bold=False)
    font_badge = _load_ui_font(12, bold=True)

    # Header
    draw.text((pad, 18), f"Before / After — {title}", fill=ink, font=font_title)
    subtitle = (
        f"{original.width}×{original.height} (1× LapVar {metrics_before.laplacian_var:.1f}) → "
        f"{enhanced.width}×{enhanced.height} ({scale_used:.2f}×) · {target_dpi} DPI · "
        f"Backend: {resolved.selected} ({resolved.model_used}) · Gain vs bilinear: {sharpness_gain:.2f}×"
    )
    draw.text((pad, 48), subtitle, fill=muted, font=font_meta)

    # Honesty badge top-right
    bw = int(draw.textlength(badge_text, font=font_badge)) + 20
    bx1 = canvas_w - pad
    bx0 = bx1 - bw
    draw.rounded_rectangle((bx0, 18, bx1, 42), radius=4, fill=badge_bg)
    draw.text((bx0 + 10, 22), badge_text, fill=(255, 255, 255), font=font_badge)

    draw.line((pad, header_h - 6, canvas_w - pad, header_h - 6), fill=rule, width=1)

    # Main comparison row
    y_lbl = header_h + 4
    y_img = y_lbl + label_h
    draw.text(
        (pad, y_lbl),
        f"ORIGINAL (bilinear matched) · LapVar {bilinear_lap_var:.2f}",
        fill=muted,
        font=font_badge,
    )
    draw.text(
        (pad * 2 + panel_w, y_lbl),
        f"ENHANCED ({resolved.selected}) · LapVar {metrics_after.laplacian_var:.2f}",
        fill=ink,
        font=font_badge,
    )
    canvas.paste(orig_view, (pad, y_img))
    canvas.paste(enh_view, (pad * 2 + panel_w, y_img))
    draw.rectangle((pad, y_img, pad + panel_w, y_img + panel_h), outline=rule, width=1)
    draw.rectangle((pad * 2 + panel_w, y_img, pad * 2 + panel_w * 2, y_img + panel_h), outline=ink, width=1)

    # Zoomed ROI row
    y_roi_lbl = y_img + panel_h + pad
    y_roi = y_roi_lbl + label_h
    draw.text(
        (pad, y_roi_lbl),
        f"ROI ZOOM (peak detail patch {roi_box[0]},{roi_box[1]}–{roi_box[2]},{roi_box[3]}) · ORIGINAL",
        fill=muted,
        font=font_badge,
    )
    draw.text(
        (pad * 2 + panel_w, y_roi_lbl),
        "ROI ZOOM · ENHANCED",
        fill=ink,
        font=font_badge,
    )
    canvas.paste(orig_roi, (pad, y_roi))
    canvas.paste(enh_roi, (pad * 2 + panel_w, y_roi))
    draw.rectangle((pad, y_roi, pad + panel_w, y_roi + roi_h), outline=rule, width=1)
    draw.rectangle((pad * 2 + panel_w, y_roi, pad * 2 + panel_w * 2, y_roi + roi_h), outline=ink, width=1)

    # Footer note
    draw.text(
        (pad, canvas_h - 24),
        "Generated by agent-sci-media · Orange box marks peak-gradient ROI used for side-by-side magnification.",
        fill=muted,
        font=font_meta,
    )

    out_path.parent.mkdir(parents=True, exist_ok=True)
    canvas.save(out_path, format="PNG", dpi=(target_dpi, target_dpi))
    return out_path


def _resolve_output_format(fmt: str, input_path: Path, output_path: Path | None) -> str:
    val = fmt.lower().lstrip(".")
    if val == "jpeg":
        val = "jpg"
    if val == "auto":
        if output_path and output_path.suffix:
            ext = output_path.suffix.lower().lstrip(".")
            return "jpg" if ext == "jpeg" else ext
        ext = input_path.suffix.lower().lstrip(".")
        return "jpg" if ext == "jpeg" else (ext if ext in ("png", "tiff", "tif", "jpg", "webp") else "png")
    if val == "tif":
        val = "tiff"
    if val not in ("png", "tiff", "jpg", "webp"):
        raise ValueError(f"Unsupported output format '{fmt}'. Use auto, png, tiff, jpg, or webp.")
    return val


def _save_image_with_dpi(
    img: Image.Image,
    out_path: Path,
    *,
    fmt: str,
    target_dpi: int,
    icc_profile: bytes | None = None,
    tiff_compression: str = "tiff_lzw",
    warnings: list[str] | None = None,
) -> None:
    out_path.parent.mkdir(parents=True, exist_ok=True)
    dpi_tuple = (int(target_dpi), int(target_dpi))
    save_kwargs: dict[str, Any] = {"dpi": dpi_tuple}
    if icc_profile and fmt in ("png", "tiff", "jpg"):
        save_kwargs["icc_profile"] = icc_profile

    to_save = img
    if fmt == "png":
        pil_fmt = "PNG"
        save_kwargs["optimize"] = True
    elif fmt in ("tiff", "tif"):
        pil_fmt = "TIFF"
        if tiff_compression and tiff_compression != "none":
            save_kwargs["compression"] = tiff_compression
    elif fmt == "jpg":
        pil_fmt = "JPEG"
        save_kwargs["quality"] = 95
        save_kwargs["subsampling"] = 0
        if img.mode in ("RGBA", "LA", "P"):
            bg = Image.new("RGB", img.size, (255, 255, 255))
            rgba = img.convert("RGBA")
            bg.paste(rgba, mask=rgba.split()[-1])
            to_save = bg
            if warnings is not None:
                warnings.append("Source had alpha channel; composited onto white background for JPEG export.")
        else:
            to_save = img.convert("RGB")
    elif fmt == "webp":
        pil_fmt = "WEBP"
        save_kwargs["lossless"] = True
    else:
        raise ValueError(f"Unsupported format: {fmt}")

    to_save.save(out_path, format=pil_fmt, **save_kwargs)


def enhance_image(
    input_path: str | Path,
    output_path: str | Path | None = None,
    *,
    scale: float | None = 2.0,
    target_dpi: int = 300,
    target_width_cm: float | None = None,
    fmt: str = "png",
    backend: str = "auto",
    model: str | None = None,
    deblur_strength: float = 0.5,
    denoise_strength: float = 0.2,
    tile_size: int = 0,
    precision: str = "fp16",
    gpu_id: int | None = None,
    tiff_compression: str = "tiff_lzw",
    make_contact_sheet: bool = True,
    contact_sheet_path: str | Path | None = None,
    allow_overwrite: bool = False,
) -> EnhanceResult:
    """Enhance a single image, stamp publication DPI metadata, and optionally write a contact sheet."""
    src = Path(input_path).resolve()
    if not src.is_file():
        raise FileNotFoundError(f"Input image not found: {src}")
    if target_dpi <= 0:
        raise ValueError("target_dpi must be positive.")

    resolved_fmt = _resolve_output_format(fmt, src, Path(output_path) if output_path else None)
    ext = f".{resolved_fmt}"
    if output_path is None:
        dst = src.parent / f"{src.stem}_enhanced_{target_dpi}dpi{ext}"
    else:
        dst = Path(output_path).resolve()
        if dst.suffix == "":
            dst = dst.with_suffix(ext)

    if dst == src and not allow_overwrite:
        raise ValueError(
            f"Refusing to overwrite source image '{src}'. Pass a different --out path or allow_overwrite=True."
        )

    resolved_backend = select_backend(requested=backend, model=model)
    warnings: list[str] = []
    if not resolved_backend.is_ai_super_resolution:
        reasons = "; ".join(r.rstrip(".") for r in resolved_backend.fallback_reasons)
        warnings.append(
            f"NON-AI FALLBACK USED: '{resolved_backend.selected}' ran deterministic classical resampling/deblurring "
            f"(not neural Real-ESRGAN). Reasons: {reasons or 'explicitly selected'}."
        )

    with Image.open(src) as opened:
        has_alpha = opened.mode in ("RGBA", "LA") or (opened.mode == "P" and "transparency" in opened.info)
        icc_profile = opened.info.get("icc_profile")
        orig_img = opened.copy()

    # Determine scale factor automatically if target_width_cm is specified
    if target_width_cm is not None and target_width_cm > 0:
        needed_px = (target_width_cm / 2.54) * float(target_dpi)
        auto_scale = max(1.0, needed_px / max(1, orig_img.width))
        scale_used = float(min(4.0, round(auto_scale, 3)))
        if auto_scale > 4.0:
            warnings.append(
                f"Target width {target_width_cm} cm @ {target_dpi} DPI requires {auto_scale:.2f}x upscale; capped at 4.0x."
            )
    else:
        scale_used = float(scale if scale is not None else 2.0)

    if not (0.25 <= scale_used <= 4.0):
        raise ValueError(f"scale must be between 0.25 and 4.0 (got {scale_used}).")

    metrics_before = compute_sharpness_metrics(orig_img, has_alpha=has_alpha)
    enhanced = run_backend(
        orig_img,
        resolved_backend,
        scale=scale_used,
        deblur_strength=deblur_strength,
        denoise_strength=denoise_strength,
        tile_size=tile_size,
        precision=precision,
        gpu_id=gpu_id,
    )
    metrics_after = compute_sharpness_metrics(enhanced, has_alpha=has_alpha)

    # Fair sharpness comparison against naive bilinear upscale at exact output resolution
    bilinear_ref = orig_img.resize(enhanced.size, Image.Resampling.BILINEAR)
    bilinear_metrics = compute_sharpness_metrics(bilinear_ref, has_alpha=has_alpha)
    gain = (
        round(metrics_after.laplacian_var / max(bilinear_metrics.laplacian_var, 1e-3), 3)
        if bilinear_metrics.laplacian_var > 0
        else 1.0
    )

    _save_image_with_dpi(
        enhanced,
        dst,
        fmt=resolved_fmt,
        target_dpi=target_dpi,
        icc_profile=icc_profile,
        tiff_compression=tiff_compression,
        warnings=warnings,
    )

    cs_path_str: str | None = None
    if make_contact_sheet:
        cs_dst = (
            Path(contact_sheet_path).resolve()
            if contact_sheet_path
            else dst.parent / f"{dst.stem}_compare.png"
        )
        build_contact_sheet(
            orig_img,
            enhanced,
            cs_dst,
            title=src.name,
            resolved=resolved_backend,
            target_dpi=target_dpi,
            scale_used=scale_used,
            metrics_before=metrics_before,
            metrics_after=metrics_after,
            bilinear_lap_var=bilinear_metrics.laplacian_var,
            sharpness_gain=gain,
        )
        cs_path_str = str(cs_dst)

    return EnhanceResult(
        input_path=str(src),
        output_path=str(dst),
        contact_sheet_path=cs_path_str,
        format=resolved_fmt,
        scale_used=scale_used,
        target_dpi=target_dpi,
        original_size=orig_img.size,
        output_size=enhanced.size,
        original_file_bytes=src.stat().st_size,
        output_file_bytes=dst.stat().st_size,
        backend_requested=resolved_backend.requested,
        backend_used=resolved_backend.selected,
        is_ai_super_resolution=resolved_backend.is_ai_super_resolution,
        model_used=resolved_backend.model_used,
        fallback_reasons=resolved_backend.fallback_reasons,
        warnings=warnings,
        metrics_before=metrics_before.to_dict(),
        metrics_after=metrics_after.to_dict(),
        bilinear_baseline_laplacian_var=bilinear_metrics.laplacian_var,
        sharpness_gain_vs_bilinear=gain,
    )


def batch_enhance_images(
    input_dir: str | Path,
    output_dir: str | Path,
    *,
    recursive: bool = False,
    scale: float | None = 2.0,
    target_dpi: int = 300,
    target_width_cm: float | None = None,
    fmt: str = "png",
    backend: str = "auto",
    model: str | None = None,
    deblur_strength: float = 0.5,
    denoise_strength: float = 0.2,
    tile_size: int = 0,
    precision: str = "fp16",
    gpu_id: int | None = None,
    make_contact_sheet: bool = True,
    allow_same_dir: bool = False,
) -> dict[str, Any]:
    """Batch-enhance all raster images in a directory and write batch_manifest.json."""
    src_dir = Path(input_dir).resolve()
    dst_dir = Path(output_dir).resolve()
    if not src_dir.is_dir():
        raise FileNotFoundError(f"Input directory not found: {src_dir}")
    if src_dir == dst_dir and not allow_same_dir:
        raise ValueError(
            "Refusing to write batch outputs directly into the source directory. Choose a separate --out-dir."
        )

    iterator = src_dir.rglob("*") if recursive else src_dir.iterdir()
    files = sorted(
        p for p in iterator if p.is_file() and p.suffix.lower() in IMAGE_EXTENSIONS
    )

    dst_dir.mkdir(parents=True, exist_ok=True)
    results: list[dict[str, Any]] = []
    errors: list[dict[str, str]] = []

    for f in files:
        rel = f.relative_to(src_dir)
        out_ext = f".{_resolve_output_format(fmt, f, None)}"
        out_file = (dst_dir / rel).with_suffix(out_ext)
        cs_file = out_file.parent / f"{out_file.stem}_compare.png" if make_contact_sheet else None
        try:
            res = enhance_image(
                f,
                out_file,
                scale=scale,
                target_dpi=target_dpi,
                target_width_cm=target_width_cm,
                fmt=fmt,
                backend=backend,
                model=model,
                deblur_strength=deblur_strength,
                denoise_strength=denoise_strength,
                tile_size=tile_size,
                precision=precision,
                gpu_id=gpu_id,
                make_contact_sheet=make_contact_sheet,
                contact_sheet_path=cs_file,
                allow_overwrite=False,
            )
            results.append(res.to_dict())
        except Exception as exc:
            errors.append({"input_path": str(f), "error": str(exc)})

    manifest = {
        "input_dir": str(src_dir),
        "output_dir": str(dst_dir),
        "total_found": len(files),
        "processed": len(results),
        "failed": len(errors),
        "results": results,
        "errors": errors,
    }
    manifest_path = dst_dir / "batch_manifest.json"
    manifest_path.write_text(json.dumps(manifest, ensure_ascii=False, indent=2), encoding="utf-8")
    manifest["manifest_path"] = str(manifest_path)
    return manifest
