from __future__ import annotations

import json
from pathlib import Path

from PIL import Image, ImageDraw, ImageFilter

from agent_sci_media.enhance import (
    batch_enhance_images,
    compute_sharpness_metrics,
    enhance_image,
)


def _make_synthetic_blurry_photo(path: Path, size: tuple[int, int] = (240, 180)) -> Path:
    img = Image.new("RGB", size, (235, 238, 242))
    draw = ImageDraw.Draw(img)
    for x in range(0, size[0], 20):
        draw.line((x, 0, x, size[1]), fill=(60, 75, 100), width=2)
    for y in range(0, size[1], 20):
        draw.line((0, y, size[0], y), fill=(90, 110, 140), width=2)
    draw.rectangle((40, 36, 180, 130), fill=(45, 49, 66), outline=(191, 69, 32), width=3)
    draw.text((58, 72), "TEST 123", fill=(255, 255, 255))
    blurry = img.filter(ImageFilter.GaussianBlur(radius=2.2))
    blurry.save(path, format="PNG")
    return path


def test_enhance_single_image_deblurs_and_stamps_dpi(tmp_path: Path) -> None:
    src = _make_synthetic_blurry_photo(tmp_path / "blurry.png")
    out = tmp_path / "out" / "blurry_2x.png"
    res = enhance_image(
        src,
        out,
        scale=2.0,
        target_dpi=300,
        fmt="png",
        backend="pillow_numpy_classic",
        deblur_strength=0.7,
        make_contact_sheet=True,
    )
    assert Path(res.output_path).is_file()
    assert res.contact_sheet_path and Path(res.contact_sheet_path).is_file()
    assert res.output_size == (480, 360)
    assert res.backend_used == "pillow_numpy_classic"
    assert res.is_ai_super_resolution is False
    assert res.sharpness_gain_vs_bilinear > 1.2
    assert any("NON-AI FALLBACK" in w for w in res.warnings)

    with Image.open(out) as im:
        dpi = im.info.get("dpi")
        assert dpi is not None
        assert round(dpi[0]) == 300 and round(dpi[1]) == 300


def test_enhance_tiff_600dpi_and_auto_width_scale(tmp_path: Path) -> None:
    src = _make_synthetic_blurry_photo(tmp_path / "sample.png", size=(300, 200))
    out = tmp_path / "sample_600.tiff"
    res = enhance_image(
        src,
        out,
        target_width_cm=5.08,  # 2 inches * 600 DPI = 1200 px -> capped at 4x = 1200px!
        target_dpi=600,
        fmt="tiff",
        backend="pillow_numpy_classic",
        make_contact_sheet=False,
    )
    assert res.output_size == (1200, 800)
    assert res.contact_sheet_path is None
    with Image.open(out) as im:
        assert im.format == "TIFF"
        assert round(im.info["dpi"][0]) == 600


def test_enhance_refuses_overwrite_by_default(tmp_path: Path) -> None:
    src = _make_synthetic_blurry_photo(tmp_path / "orig.png")
    try:
        enhance_image(src, src, scale=2.0, backend="pillow_numpy_classic")
    except ValueError as exc:
        assert "Refusing to overwrite" in str(exc)
    else:
        raise AssertionError("Expected ValueError refusing source overwrite")


def test_batch_enhance_creates_manifest(tmp_path: Path) -> None:
    in_dir = tmp_path / "in"
    out_dir = tmp_path / "out"
    in_dir.mkdir()
    _make_synthetic_blurry_photo(in_dir / "a.png", size=(160, 120))
    _make_synthetic_blurry_photo(in_dir / "b.png", size=(200, 140))

    manifest = batch_enhance_images(
        in_dir,
        out_dir,
        scale=2.0,
        target_dpi=300,
        fmt="png",
        backend="pillow_numpy_classic",
        make_contact_sheet=True,
    )
    assert manifest["total_found"] == 2
    assert manifest["processed"] == 2
    assert manifest["failed"] == 0
    mpath = Path(manifest["manifest_path"])
    assert mpath.is_file()
    loaded = json.loads(mpath.read_text(encoding="utf-8"))
    assert len(loaded["results"]) == 2
    assert all(r["is_ai_super_resolution"] is False for r in loaded["results"])


def test_sharpness_metric_ranks_sharp_above_blurry(tmp_path: Path) -> None:
    sharp = Image.new("RGB", (240, 180), (245, 245, 245))
    d = ImageDraw.Draw(sharp)
    for x in range(10, 230, 16):
        d.line((x, 10, x, 170), fill=(20, 20, 20), width=2)
    for y in range(10, 170, 16):
        d.line((10, y, 230, y), fill=(20, 20, 20), width=2)
    blurry = sharp.filter(ImageFilter.GaussianBlur(radius=3.0))
    ms = compute_sharpness_metrics(sharp)
    mb = compute_sharpness_metrics(blurry)
    assert ms.laplacian_var > mb.laplacian_var * 5
    assert ms.tenengrad_energy > mb.tenengrad_energy * 2
