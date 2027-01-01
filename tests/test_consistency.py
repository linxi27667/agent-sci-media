"""Tests for cross-figure style consistency auditor, colorblind checks, and interactive HTML triage report."""

from __future__ import annotations

import io
import json
import zipfile
from pathlib import Path

import pytest
from PIL import Image, ImageDraw

from agent_sci_media.audit import audit_directory, render_audit_markdown, write_audit_reports
from agent_sci_media.cli import main as cli_main
from agent_sci_media.consistency import analyze_figure_color_accessibility, render_audit_html
from agent_sci_media.manuscript import EMU_PER_INCH, audit_docx, write_manuscript_audit_reports


def _save_red_green_diagram(path: Path, *, size: tuple[int, int] = (1800, 1200), dpi: int = 300) -> None:
    im = Image.new("RGB", size, (255, 255, 255))
    d = ImageDraw.Draw(im)
    d.rectangle((120, 180, 760, 520), fill=(220, 32, 32), outline=(25, 25, 25), width=4)
    d.rectangle((960, 180, 1620, 520), fill=(24, 175, 45), outline=(25, 25, 25), width=4)
    d.line((120, 720, 1620, 720), fill=(30, 30, 40), width=4)
    im.save(path, format="PNG", dpi=(dpi, dpi))


def _save_clean_diagram(path: Path, *, size: tuple[int, int], fmt: str = "PNG", dpi: int | None = 300) -> None:
    im = Image.new("RGB", size, (250, 250, 252))
    d = ImageDraw.Draw(im)
    d.rectangle((40, 40, size[0] - 40, size[1] - 40), outline=(15, 118, 110), width=4)
    d.rectangle((size[0] // 4, size[1] // 4, size[0] * 3 // 4, size[1] * 3 // 4), fill=(0, 114, 178))
    kwargs = {"dpi": (dpi, dpi)} if dpi is not None else {}
    im.save(path, format=fmt, **kwargs)


def test_colorblind_red_green_detection_on_diagrams_only(tmp_path: Path) -> None:
    rg_path = tmp_path / "rg_diagram.png"
    _save_red_green_diagram(rg_path)
    with Image.open(rg_path) as im:
        cb_diag = analyze_figure_color_accessibility(im, kind_guess="diagram_or_ui")
        cb_photo = analyze_figure_color_accessibility(im, kind_guess="photo")

    assert cb_diag["checked"] is True
    assert cb_diag["red_green_risk"] is True
    assert "COLORBLIND_RED_GREEN_RISK" in cb_diag["issues"]
    assert cb_diag["colorblind_safe"] is False
    # Natural photos must be skipped to prevent false positives
    assert cb_photo["checked"] is False
    assert cb_photo["issues"] == []


def test_cross_figure_consistency_and_zero_cdn_html_report_for_directory(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    fig_dir = tmp_path / "paper_figs"
    fig_dir.mkdir()
    # 1. Crisp wide 300 DPI PNG diagram with red-green colorblind clash (aspect 2.5)
    _save_red_green_diagram(fig_dir / "fig1_wide_rg.png", size=(2000, 800), dpi=300)
    # 2. Low-DPI portrait JPEG diagram (aspect 0.75 -> 3.33x spread + mixed DPI tier + mixed JPEG/PNG diagrams)
    _save_clean_diagram(fig_dir / "fig2_tall_jpeg.jpg", size=(450, 600), fmt="JPEG", dpi=72)
    # 3. Clean 300 DPI PNG diagram (missing DPI metadata)
    _save_clean_diagram(fig_dir / "fig3_no_meta.png", size=(1800, 1200), fmt="PNG", dpi=None)

    report = audit_directory(fig_dir, target_dpi=300, print_width_cm=15.0)
    cons = report["consistency"]
    codes = {w["code"] for w in cons["warnings"]}
    assert "INCONSISTENT_DPI_TIERS" in codes
    assert "MISMATCHED_ASPECT_RATIOS" in codes
    assert "MIXED_DIAGRAM_FORMATS" in codes
    assert "COLORBLIND_CONTRAST_RISK" in codes
    assert cons["consistency_score"] < 70
    assert "fig1_wide_rg.png" in cons["colorblind_flagged"]

    md = render_audit_markdown(report)
    assert "Cross-Figure Style Consistency" in md
    assert "COLORBLIND_CONTRAST_RISK" in md

    # Refuse writing HTML inside audited read-only directory
    with pytest.raises(ValueError, match="Refusing to write"):
        write_audit_reports(report, out_html=fig_dir / "triage.html")

    # CLI --out-html writes interactive Zero-CDN triage report with embedded thumbnails & copy-paste fix commands
    html_out = tmp_path / "reports" / "triage.html"
    assert (
        cli_main(
            [
                "audit",
                str(fig_dir),
                "--out-html",
                str(html_out),
                "--json",
            ]
        )
        == 0
    )
    cli_payload = json.loads(capsys.readouterr().out)
    assert cli_payload["reports_written"]["html"] == str(html_out.resolve())
    html_text = html_out.read_text(encoding="utf-8")
    assert "data:image/jpeg;base64," in html_text
    assert "agent-sci-media enhance" in html_text
    assert "COLORBLIND_RED_GREEN_RISK" in html_text
    for cdn in ("fonts.googleapis.com", "cdn.jsdelivr.net", "unpkg.com", "cdnjs.cloudflare.com"):
        assert cdn not in html_text.lower()


def test_docx_manuscript_consistency_and_embedded_thumbnail_html_report(tmp_path: Path) -> None:
    docx_path = tmp_path / "thesis.docx"

    # Build minimal .docx with two figures (one crisp PNG, one red-green JPEG low-DPI)
    buf1 = io.BytesIO()
    im1 = Image.new("RGB", (1200, 900), (250, 250, 252))
    ImageDraw.Draw(im1).rectangle((80, 80, 1120, 820), outline=(0, 114, 178), width=5)
    im1.save(buf1, format="PNG", dpi=(300, 300))

    buf2 = io.BytesIO()
    im2 = Image.new("RGB", (600, 300), (255, 255, 255))
    d2 = ImageDraw.Draw(im2)
    d2.rectangle((30, 40, 260, 240), fill=(225, 30, 30))
    d2.rectangle((330, 40, 560, 240), fill=(25, 175, 45))
    im2.save(buf2, format="JPEG", dpi=(72, 72))

    def _draw_xml(rid: str, cx_in: float, cy_in: float, name: str) -> str:
        return (
            f'<w:p><w:r><w:drawing><wp:inline>'
            f'<wp:extent cx="{int(cx_in * EMU_PER_INCH)}" cy="{int(cy_in * EMU_PER_INCH)}"/>'
            f'<wp:docPr id="1" name="{name}"/>'
            f'<a:graphic><a:graphicData uri="http://schemas.openxmlformats.org/drawingml/2006/picture">'
            f'<pic:pic><pic:blipFill><a:blip r:embed="{rid}"/></pic:blipFill></pic:pic>'
            f'</a:graphicData></a:graphic></wp:inline></w:drawing></w:r></w:p>'
        )

    doc_xml = (
        '<?xml version="1.0" encoding="UTF-8"?>'
        '<w:document xmlns:w="http://schemas.openxmlformats.org/wordprocessingml/2006/main"'
        ' xmlns:r="http://schemas.openxmlformats.org/officeDocument/2006/relationships"'
        ' xmlns:wp="http://schemas.openxmlformats.org/drawingml/2006/wordprocessingDrawing"'
        ' xmlns:a="http://schemas.openxmlformats.org/drawingml/2006/main"'
        ' xmlns:pic="http://schemas.openxmlformats.org/drawingml/2006/picture"><w:body>'
        + _draw_xml("rId1", 4.0, 3.0, "Fig 1")
        + _draw_xml("rId2", 5.0, 2.5, "Fig 2")
        + "</w:body></w:document>"
    )
    rels_xml = (
        '<?xml version="1.0" encoding="UTF-8"?>'
        '<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">'
        '<Relationship Id="rId1" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/image" Target="media/image1.png"/>'
        '<Relationship Id="rId2" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/image" Target="media/image2.jpg"/>'
        "</Relationships>"
    )
    with zipfile.ZipFile(docx_path, "w") as zf:
        zf.writestr("word/document.xml", doc_xml)
        zf.writestr("word/_rels/document.xml.rels", rels_xml)
        zf.writestr("word/media/image1.png", buf1.getvalue())
        zf.writestr("word/media/image2.jpg", buf2.getvalue())

    report = audit_docx(docx_path, target_dpi=300)
    cons_codes = {w["code"] for w in report["consistency"]["warnings"]}
    assert "INCONSISTENT_DPI_TIERS" in cons_codes
    assert "MIXED_DIAGRAM_FORMATS" in cons_codes
    assert "COLORBLIND_CONTRAST_RISK" in cons_codes

    out_html = tmp_path / "docx_triage.html"
    written = write_manuscript_audit_reports(report, out_html=out_html)
    assert written["html"] == str(out_html.resolve())
    html_text = out_html.read_text(encoding="utf-8")
    assert html_text.count("data:image/jpeg;base64,") == 2  # both embedded docx figures previewed!
    assert "Cross-Figure Manuscript Consistency" in html_text
    assert render_audit_html(report, embed_thumbnails=False)
