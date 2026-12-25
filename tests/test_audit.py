from __future__ import annotations

from pathlib import Path

from PIL import Image, ImageDraw, ImageFilter

from agent_sci_media.audit import audit_directory, render_audit_markdown, write_audit_reports


def _seed_mixed_fig_dir(root: Path) -> None:
    root.mkdir(parents=True, exist_ok=True)
    # 1. Passing sharp high-res image with 300 DPI metadata
    ok_img = Image.new("RGB", (1800, 1200), (240, 240, 245))
    d = ImageDraw.Draw(ok_img)
    for x in range(0, 1800, 30):
        d.line((x, 0, x, 1200), fill=(40, 50, 70), width=2)
    for y in range(0, 1200, 30):
        d.line((0, y, 1800, y), fill=(70, 80, 100), width=2)
    ok_img.save(root / "fig_good.png", format="PNG", dpi=(300, 300))

    # 2. Blurry low-res photo without DPI
    blur = Image.new("RGB", (600, 450), (140, 150, 160))
    d2 = ImageDraw.Draw(blur)
    for x in range(0, 600, 20):
        d2.rectangle((x, 50, x + 10, 400), fill=(80, 90, 110))
    blur = blur.filter(ImageFilter.GaussianBlur(radius=4.5))
    blur.save(root / "photo_blurry.jpg", format="JPEG")

    # 3. Clean white diagram mistakenly saved as JPEG
    diag = Image.new("RGB", (1800, 1000), (255, 255, 255))
    d3 = ImageDraw.Draw(diag)
    d3.rectangle((100, 150, 600, 450), outline=(30, 40, 60), width=4)
    d3.rectangle((1100, 150, 1600, 450), outline=(30, 40, 60), width=4)
    d3.line((600, 300, 1100, 300), fill=(30, 40, 60), width=4)
    diag.save(root / "diag_jpeg.jpg", format="JPEG", dpi=(300, 300))

    # 4. Vector SVG (should be listed separately and exempt)
    (root / "fig_vector.svg").write_text(
        '<svg xmlns="http://www.w3.org/2000/svg" width="100" height="100"></svg>',
        encoding="utf-8",
    )


def test_audit_is_read_only_and_classifies_issues(tmp_path: Path) -> None:
    fig_dir = tmp_path / "figs"
    _seed_mixed_fig_dir(fig_dir)
    before_files = sorted(p.name for p in fig_dir.iterdir())

    report = audit_directory(fig_dir, target_dpi=300, print_width_cm=15.0)
    after_files = sorted(p.name for p in fig_dir.iterdir())
    assert before_files == after_files  # strictly read-only

    assert report["summary"]["total_raster"] == 3
    assert report["summary"]["total_vector"] == 1
    by_name = {f["relative_path"]: f for f in report["findings"]}

    assert by_name["fig_good.png"]["severity"] == "pass"
    assert "LOW_EFFECTIVE_DPI" in by_name["photo_blurry.jpg"]["issues"]
    assert "MISSING_DPI_META" in by_name["photo_blurry.jpg"]["issues"]
    assert "BLURRY" in by_name["photo_blurry.jpg"]["issues"]
    assert by_name["photo_blurry.jpg"]["severity"] == "fail"
    assert by_name["photo_blurry.jpg"]["fix_command"] is not None

    assert by_name["diag_jpeg.jpg"]["kind_guess"] == "diagram_or_ui"
    assert "LOSSY_DIAGRAM_JPEG" in by_name["diag_jpeg.jpg"]["issues"]
    assert "BLURRY" not in by_name["diag_jpeg.jpg"]["issues"]

    md = render_audit_markdown(report)
    assert "photo_blurry.jpg" in md
    assert "fig_vector.svg" in md


def test_audit_refuses_writing_report_inside_source_dir(tmp_path: Path) -> None:
    fig_dir = tmp_path / "figs"
    _seed_mixed_fig_dir(fig_dir)
    report = audit_directory(fig_dir)
    try:
        write_audit_reports(report, out_md=fig_dir / "audit.md")
    except ValueError as exc:
        assert "Refusing to write" in str(exc)
    else:
        raise AssertionError("Expected ValueError when writing report inside audited dir")
