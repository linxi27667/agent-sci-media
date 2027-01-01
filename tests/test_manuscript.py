from __future__ import annotations

import hashlib
import io
import json
import subprocess
import sys
import zipfile
from pathlib import Path

import pytest
from PIL import Image, ImageDraw, ImageFilter

from agent_sci_media.manuscript import (
    EMU_PER_INCH,
    audit_docx,
    audit_manuscript,
    audit_tex,
    render_manuscript_audit_markdown,
    replace_docx_figures,
    write_manuscript_audit_reports,
)


def _png_bytes(w: int, h: int, *, dpi: int | None = 300, blurry: bool = False) -> bytes:
    im = Image.new("RGB", (w, h), (235, 240, 246))
    d = ImageDraw.Draw(im)
    for x in range(10, w - 10, max(12, w // 14)):
        d.line((x, 10, x, h - 10), fill=(35, 50, 75), width=2)
    d.rectangle((w // 6, h // 6, w * 5 // 6, h * 5 // 6), outline=(180, 65, 30), width=4)
    if blurry:
        im = im.filter(ImageFilter.GaussianBlur(radius=2.5))
    buf = io.BytesIO()
    kwargs = {"dpi": (dpi, dpi)} if dpi is not None else {}
    im.save(buf, format="PNG", **kwargs)
    return buf.getvalue()


def _jpg_bytes(w: int, h: int, *, dpi: int | None = 72) -> bytes:
    im = Image.new("RGB", (w, h), (255, 255, 255))
    d = ImageDraw.Draw(im)
    d.rectangle((20, 20, w - 20, h - 20), outline=(20, 30, 40), width=3)
    buf = io.BytesIO()
    kwargs = {"dpi": (dpi, dpi)} if dpi is not None else {}
    im.save(buf, format="JPEG", quality=85, **kwargs)
    return buf.getvalue()


def _build_synthetic_docx(path: Path) -> Path:
    """Create a realistic minimal .docx containing crisp, low-DPI, distorted, missing, and orphan media."""
    # fig1: 1200x900 @ 4x3 in -> 300 DPI exact, 0% distortion -> PASS
    img1 = _png_bytes(1200, 900, dpi=300)
    # fig2: 400x300 @ 4x3 in -> 100 DPI -> FAIL (LOW_EFFECTIVE_DPI) + JPEG diagram
    img2 = _jpg_bytes(400, 300, dpi=72)
    # fig3: 900x900 displayed at 3x1.5 in -> 300x600 DPI but 100% aspect distortion -> FAIL
    img3 = _png_bytes(900, 900, dpi=300)
    # orphan: unreferenced media entry
    orphan = _png_bytes(600, 400, dpi=300)

    def _drawing_xml(rid: str, cx_in: float, cy_in: float, name: str) -> str:
        cx = int(round(cx_in * EMU_PER_INCH))
        cy = int(round(cy_in * EMU_PER_INCH))
        return f"""
        <w:p>
          <w:r>
            <w:drawing>
              <wp:inline>
                <wp:extent cx="{cx}" cy="{cy}"/>
                <wp:docPr id="1" name="{name}"/>
                <a:graphic>
                  <a:graphicData uri="http://schemas.openxmlformats.org/drawingml/2006/picture">
                    <pic:pic>
                      <pic:blipFill>
                        <a:blip r:embed="{rid}"/>
                      </pic:blipFill>
                    </pic:pic>
                  </a:graphicData>
                </a:graphic>
              </wp:inline>
            </w:drawing>
          </w:r>
        </w:p>"""

    doc_xml = f"""<?xml version="1.0" encoding="UTF-8" standalone="yes"?>
<w:document
  xmlns:w="http://schemas.openxmlformats.org/wordprocessingml/2006/main"
  xmlns:r="http://schemas.openxmlformats.org/officeDocument/2006/relationships"
  xmlns:wp="http://schemas.openxmlformats.org/drawingml/2006/wordprocessingDrawing"
  xmlns:a="http://schemas.openxmlformats.org/drawingml/2006/main"
  xmlns:pic="http://schemas.openxmlformats.org/drawingml/2006/picture">
  <w:body>
    {_drawing_xml("rId1", 4.0, 3.0, "Figure 1 Crisp")}
    {_drawing_xml("rId2", 4.0, 3.0, "Figure 2 LowDPI")}
    {_drawing_xml("rId3", 3.0, 1.5, "Figure 3 Distorted")}
    {_drawing_xml("rId4", 4.0, 3.0, "Figure 4 Missing")}
  </w:body>
</w:document>"""

    rels_xml = """<?xml version="1.0" encoding="UTF-8" standalone="yes"?>
<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">
  <Relationship Id="rId1" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/image" Target="media/image1.png"/>
  <Relationship Id="rId2" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/image" Target="media/image2.jpg"/>
  <Relationship Id="rId3" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/image" Target="media/image3.png"/>
  <Relationship Id="rId4" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/image" Target="media/missing_image.png"/>
</Relationships>"""

    ct_xml = """<?xml version="1.0" encoding="UTF-8" standalone="yes"?>
<Types xmlns="http://schemas.openxmlformats.org/package/2006/content-types">
  <Default Extension="rels" ContentType="application/vnd.openxmlformats-package.relationships+xml"/>
  <Default Extension="xml" ContentType="application/xml"/>
  <Default Extension="jpg" ContentType="image/jpeg"/>
</Types>"""

    with zipfile.ZipFile(path, "w", compression=zipfile.ZIP_DEFLATED) as zf:
        zf.writestr("[Content_Types].xml", ct_xml)
        zf.writestr("word/document.xml", doc_xml)
        zf.writestr("word/_rels/document.xml.rels", rels_xml)
        zf.writestr("word/media/image1.png", img1)
        zf.writestr("word/media/image2.jpg", img2)
        zf.writestr("word/media/image3.png", img3)
        zf.writestr("word/media/orphan.png", orphan)
    return path


def test_audit_docx_readonly_dpi_distortion_missing_and_orphan(tmp_path: Path) -> None:
    docx = _build_synthetic_docx(tmp_path / "paper.docx")
    before_sha = hashlib.sha256(docx.read_bytes()).hexdigest()

    report = audit_docx(docx, target_dpi=300)
    after_sha = hashlib.sha256(docx.read_bytes()).hexdigest()
    assert before_sha == after_sha
    assert report["read_only"] is True
    assert report["manuscript_type"] == "docx"

    by_ref = {f["source_ref"]: f for f in report["findings"]}
    assert by_ref["word/media/image1.png"]["effective_dpi"] == pytest.approx(300.0, abs=0.5)
    assert by_ref["word/media/image1.png"]["aspect_distortion_pct"] == 0.0
    assert by_ref["word/media/image1.png"]["severity"] == "pass"

    assert by_ref["word/media/image2.jpg"]["effective_dpi"] == pytest.approx(100.0, abs=0.5)
    assert "LOW_EFFECTIVE_DPI" in by_ref["word/media/image2.jpg"]["issues"]
    assert by_ref["word/media/image2.jpg"]["severity"] == "fail"

    assert "ASPECT_DISTORTION" in by_ref["word/media/image3.png"]["issues"]
    assert by_ref["word/media/image3.png"]["aspect_distortion_pct"] == pytest.approx(100.0, abs=1.0)
    assert by_ref["word/media/image3.png"]["severity"] == "fail"

    assert "MISSING_FILE" in by_ref["word/media/missing_image.png"]["issues"]
    assert by_ref["word/media/missing_image.png"]["severity"] == "fail"

    assert "UNREFERENCED_MEDIA" in by_ref["word/media/orphan.png"]["issues"]
    assert by_ref["word/media/orphan.png"]["referenced"] is False

    md = render_manuscript_audit_markdown(report)
    assert "# Manuscript Figure Audit Report" in md
    assert "ASPECT_DISTORTION" in md
    assert "MISSING_FILE" in md

    # Refuses overwriting the manuscript itself with a report
    with pytest.raises(ValueError, match="Refusing to overwrite"):
        write_manuscript_audit_reports(report, out_json=docx)

    written = write_manuscript_audit_reports(
        report,
        out_json=tmp_path / "out" / "audit.json",
        out_md=tmp_path / "out" / "audit.md",
    )
    assert Path(written["json"]).is_file()
    assert Path(written["markdown"]).is_file()


def test_audit_tex_parses_widths_distortion_vector_and_missing(tmp_path: Path) -> None:
    figs = tmp_path / "figs"
    figs.mkdir()
    (figs / "good.png").write_bytes(_png_bytes(1800, 1200, dpi=300))
    (figs / "lowres.png").write_bytes(_png_bytes(300, 200, dpi=72))
    (figs / "arch.pdf").write_bytes(b"%PDF-1.4\n%%EOF\n")

    tex_path = tmp_path / "main.tex"
    tex_path.write_text(
        r"""
\documentclass{article}
\graphicspath{{figs/}}
\begin{document}
% \includegraphics[width=10cm]{commented_out.png}
\includegraphics[width=0.8\textwidth]{good}
\includegraphics[width=10cm,height=10cm]{lowres.png}
\includegraphics[width=0.9\linewidth]{arch.pdf}
\includegraphics[width=8cm]{does_not_exist.png}
\end{document}
""",
        encoding="utf-8",
    )

    report = audit_tex(tex_path, target_dpi=300, default_print_width_cm=15.0)
    assert report["manuscript_type"] == "tex"
    assert report["summary"]["total_figures"] == 4
    assert report["summary"]["total_vector"] == 1
    assert report["summary"]["missing"] == 1

    by_ref = {f["source_ref"]: f for f in report["findings"]}
    assert "commented_out.png" not in by_ref
    assert by_ref["good"]["display_width_cm"] == pytest.approx(12.0, abs=0.1)
    assert by_ref["good"]["effective_dpi"] == pytest.approx(381.0, abs=1.0)
    assert by_ref["good"]["severity"] == "pass"

    assert "LOW_EFFECTIVE_DPI" in by_ref["lowres.png"]["issues"]
    assert "ASPECT_DISTORTION" in by_ref["lowres.png"]["issues"]

    assert by_ref["arch.pdf"]["is_vector"] is True
    assert by_ref["arch.pdf"]["severity"] == "pass"

    assert "MISSING_FILE" in by_ref["does_not_exist.png"]["issues"]
    assert by_ref["does_not_exist.png"]["severity"] == "fail"


def test_replace_docx_figures_isolated_and_cross_extension_safe(tmp_path: Path) -> None:
    src_docx = _build_synthetic_docx(tmp_path / "orig.docx")
    orig_bytes = src_docx.read_bytes()
    orig_sha = hashlib.sha256(orig_bytes).hexdigest()

    # Strictly refuses in-place overwrite
    enh_png = tmp_path / "enhanced_image2.png"
    enh_png.write_bytes(_png_bytes(1200, 900, dpi=300))

    with pytest.raises(ValueError, match="Refusing to mutate original manuscript"):
        replace_docx_figures(src_docx, src_docx, {"image2.jpg": enh_png})

    # Cross-extension replacement (image2.jpg -> image2.png) updates rels & Content_Types
    out_docx = tmp_path / "fixed.docx"
    res = replace_docx_figures(src_docx, out_docx, {"image2.jpg": enh_png})
    assert res["source_unchanged"] is True
    assert res["source_sha256"] == orig_sha
    assert src_docx.read_bytes() == orig_bytes
    assert res["replaced_count"] == 1
    assert res["replaced_items"][0]["old_media_path"] == "word/media/image2.jpg"
    assert res["replaced_items"][0]["new_media_path"] == "word/media/image2.png"
    assert res["replaced_items"][0]["extension_changed"] is True

    # Re-auditing the copied .docx shows image2 is now 300 DPI and PASS!
    re_audit = audit_manuscript(out_docx, target_dpi=300)
    by_ref = {f["source_ref"]: f for f in re_audit["findings"]}
    assert "word/media/image2.png" in by_ref
    assert by_ref["word/media/image2.png"]["effective_dpi"] == pytest.approx(300.0, abs=0.5)
    assert by_ref["word/media/image2.png"]["severity"] == "pass"

    # Verify Content_Types registered png
    with zipfile.ZipFile(out_docx, "r") as zf:
        ct_text = zf.read("[Content_Types].xml").decode("utf-8")
        assert 'Extension="png"' in ct_text


def test_cli_audit_doc_and_replace_doc_figures(tmp_path: Path) -> None:
    src_docx = _build_synthetic_docx(tmp_path / "thesis.docx")
    enh_dir = tmp_path / "enhanced"
    enh_dir.mkdir()
    (enh_dir / "image2.png").write_bytes(_png_bytes(1200, 900, dpi=300))

    p_aud = subprocess.run(
        [
            sys.executable,
            "-m",
            "agent_sci_media.cli",
            "audit-doc",
            str(src_docx),
            "--out-md",
            str(tmp_path / "doc_audit.md"),
            "--out-json",
            str(tmp_path / "doc_audit.json"),
            "--json",
        ],
        text=True,
        capture_output=True,
        check=False,
        timeout=30,
    )
    assert p_aud.returncode == 0, p_aud.stderr
    adata = json.loads(p_aud.stdout)
    assert adata["summary"]["fail"] >= 2
    assert (tmp_path / "doc_audit.md").is_file()
    assert (tmp_path / "doc_audit.json").is_file()

    out_docx = tmp_path / "thesis_fixed.docx"
    p_rep = subprocess.run(
        [
            sys.executable,
            "-m",
            "agent_sci_media.cli",
            "replace-doc-figures",
            str(src_docx),
            "--out",
            str(out_docx),
            "--from-dir",
            str(enh_dir),
            "--json",
        ],
        text=True,
        capture_output=True,
        check=False,
        timeout=30,
    )
    assert p_rep.returncode == 0, p_rep.stderr
    rdata = json.loads(p_rep.stdout)
    assert rdata["source_unchanged"] is True
    assert rdata["replaced_count"] == 1
    assert out_docx.is_file()
