"""Tests for the journal/thesis figure compliance preflight engine and v0.4 SVG templates."""

from __future__ import annotations

import json
from pathlib import Path

import pytest
from PIL import Image, ImageDraw

from agent_sci_media.cli import main as cli_main
from agent_sci_media.diagram import render_diagram
from agent_sci_media.diagram.svg_primitives import check_svg_geometry
from agent_sci_media.journal_preflight import (
    JOURNAL_PREFLIGHT_PRESETS,
    list_preflight_presets,
    preflight_directory,
    render_preflight_html,
    write_preflight_reports,
)
from agent_sci_media.mcp_server import handle_jsonrpc_message


def _make_clean_png(path: Path, width: int = 1200, height: int = 800, dpi: tuple[int, int] = (300, 300)) -> None:
    im = Image.new("RGB", (width, height), (250, 250, 250))
    draw = ImageDraw.Draw(im)
    # Crisp non-red-green technical diagram filling most of the canvas (tight margin)
    for y in range(40, height - 40, 80):
        draw.line((40, y, width - 40, y), fill=(210, 215, 220), width=2)
    draw.rectangle((60, 60, width - 60, height - 60), outline=(20, 35, 55), width=6)
    draw.rectangle((140, 140, 520, 420), fill=(29, 78, 216), outline=(15, 23, 42), width=4)
    draw.rectangle((620, 220, 1060, 620), fill=(217, 119, 6), outline=(15, 23, 42), width=4)
    im.save(path, format="PNG", dpi=dpi)


def _make_problematic_png(path: Path) -> None:
    # Low resolution + RGBA alpha + huge whitespace margin + red-green conflict + anisotropic DPI
    im = Image.new("RGBA", (420, 320), (255, 255, 255, 255))
    draw = ImageDraw.Draw(im)
    draw.rectangle((150, 110, 210, 190), fill=(225, 25, 25, 255))
    draw.rectangle((220, 110, 280, 190), fill=(20, 185, 40, 255))
    im.save(path, format="PNG", dpi=(150, 300))


def _make_minimal_pdf(path: Path, width_pt: float, height_pt: float, *, low_res_img: bool = False) -> None:
    img_block = (
        b"4 0 obj\n<< /Type /XObject /Subtype /Image /Width 200 /Height 150 /ColorSpace /DeviceRGB /BitsPerComponent 8 >>\nendobj\n"
        if low_res_img
        else b""
    )
    pdf = (
        b"%PDF-1.4\n"
        b"1 0 obj\n<< /Type /Catalog /Pages 2 0 R >>\nendobj\n"
        b"2 0 obj\n<< /Type /Pages /Kids [3 0 R] /Count 1 >>\nendobj\n"
        + f"3 0 obj\n<< /Type /Page /Parent 2 0 R /MediaBox [0 0 {width_pt:.1f} {height_pt:.1f}] >>\nendobj\n".encode("ascii")
        + img_block
        + b"%%EOF\n"
    )
    path.write_bytes(pdf)


def test_preflight_presets_catalog_and_all_asset_types(tmp_path: Path) -> None:
    presets = list_preflight_presets()
    assert {p["name"] for p in presets} == {
        "ieee_trans",
        "nature_single_double",
        "springer_lncs",
        "cn_thesis_bachelor",
    }
    assert len(JOURNAL_PREFLIGHT_PRESETS) == 4

    figs = tmp_path / "figs"
    figs.mkdir()

    # 1. Clean high-res PNG (600 DPI single column for IEEE line art)
    _make_clean_png(figs / "fig1_clean.png", width=2160, height=1440, dpi=(600, 600))
    # 2. Problematic PNG (low DPI, anisotropic DPI, alpha, red-green conflict, huge blank margins)
    _make_problematic_png(figs / "fig2_issues.png")
    # 3. Clean JPEG photo-like tile
    _make_clean_png(figs / "fig3_diagram.jpg", width=1100, height=740, dpi=(300, 300))
    # 4. Vector SVG with red-green palette & embedded raster
    (figs / "fig4_vector.svg").write_text(
        '<svg xmlns="http://www.w3.org/2000/svg" width="88mm" height="60mm" viewBox="0 0 332 226">'
        '<rect width="332" height="226" fill="#FFFFFF"/>'
        '<rect x="10" y="10" width="80" height="40" fill="#E02020"/>'
        '<rect x="110" y="10" width="80" height="40" fill="#18B830"/>'
        "</svg>\n",
        encoding="utf-8",
    )
    # 5. Pure vector PDF matching IEEE single column (~88.9mm = 252pt) & low-res raster PDF
    _make_minimal_pdf(figs / "fig5_vec.pdf", 252.0, 180.0, low_res_img=False)
    _make_minimal_pdf(figs / "fig6_lowres.pdf", 252.0, 180.0, low_res_img=True)

    rep = preflight_directory(figs, preset="ieee_trans", column="single")
    assert rep["read_only"] is True
    assert rep["summary"]["total"] == 6
    assert rep["summary"]["by_type"] == {"png": 2, "jpg": 1, "svg": 1, "pdf": 2}
    assert rep["summary"]["submission_ready"] is False

    by_name = {f["relative_path"]: f for f in rep["findings"]}
    assert by_name["fig1_clean.png"]["severity"] == "pass"
    assert by_name["fig1_clean.png"]["effective_dpi"] >= 600.0

    bad = by_name["fig2_issues.png"]
    assert bad["severity"] == "fail"
    assert "LOW_EFFECTIVE_DPI" in bad["issues"]
    assert "ANISOTROPIC_DPI_DISTORTION" in bad["issues"]
    assert "ALPHA_CHANNEL_FOR_PRINT" in bad["issues"]
    assert "EXCESSIVE_WHITESPACE_MARGIN" in bad["issues"]
    assert "COLORBLIND_RED_GREEN_CONFLICT" in bad["issues"]
    assert bad["colorblind_safe"] is False

    assert "LOSSY_JPEG_DIAGRAM" in by_name["fig3_diagram.jpg"]["issues"]
    assert "COLORBLIND_RED_GREEN_CONFLICT" in by_name["fig4_vector.svg"]["issues"]
    assert by_name["fig5_vec.pdf"]["severity"] == "pass"
    assert by_name["fig5_vec.pdf"]["physical_width_mm"] == pytest.approx(88.9, abs=0.5)
    assert "PDF_LOW_EMBEDDED_RASTER_DPI" in by_name["fig6_lowres.pdf"]["issues"]

    # Check all 4 presets execute cleanly
    for pname in ("nature_single_double", "springer_lncs", "cn_thesis_bachelor"):
        r_p = preflight_directory(figs, preset=pname)
        assert r_p["preset"]["name"] == pname
        assert r_p["summary"]["total"] == 6

    # Refuse writing reports inside audited directory
    with pytest.raises(ValueError):
        write_preflight_reports(rep, out_html=figs / "bad.html")

    # Write Zero-CDN offline HTML report outside audited dir
    out_dir = tmp_path / "reports"
    written = write_preflight_reports(
        rep,
        out_json=out_dir / "preflight.json",
        out_md=out_dir / "preflight.md",
        out_html=out_dir / "preflight.html",
    )
    html_text = Path(written["html"]).read_text(encoding="utf-8")
    assert "data:image/jpeg;base64," in html_text
    assert "<script src=" not in html_text.lower()
    assert "fonts.googleapis.com" not in html_text.lower()
    assert "ieee_trans" in html_text
    assert render_preflight_html(rep).startswith("<!DOCTYPE html>")


def test_preflight_cli_and_mcp_tool(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    figs = tmp_path / "thesis_figs"
    figs.mkdir()
    _make_clean_png(figs / "ok.png", width=1800, height=1200, dpi=(300, 300))

    assert cli_main(["preflight", "--list-presets", "--json"]) == 0
    presets_out = json.loads(capsys.readouterr().out)
    assert len(presets_out["presets"]) == 4

    out_html = tmp_path / "out" / "checklist.html"
    rc = cli_main([
        "preflight",
        str(figs),
        "--preset", "cn_thesis_bachelor",
        "--out-html", str(out_html),
        "--strict",
        "--json",
    ])
    assert rc == 0
    cli_rep = json.loads(capsys.readouterr().out)
    assert cli_rep["summary"]["pass"] == 1
    assert out_html.is_file()

    # MCP call
    resp = handle_jsonrpc_message({
        "jsonrpc": "2.0",
        "id": 77,
        "method": "tools/call",
        "params": {
            "name": "preflight_figures",
            "arguments": {
                "directory": str(figs),
                "preset": "springer_lncs",
                "out_html": str(tmp_path / "out" / "mcp_preflight.html"),
            },
        },
    })
    assert resp is not None and resp["result"]["isError"] is False
    mcp_rep = json.loads(resp["result"]["content"][0]["text"])
    assert mcp_rep["preset"]["name"] == "springer_lncs"
    assert (tmp_path / "out" / "mcp_preflight.html").is_file()


def test_v04_new_svg_templates_cjk_and_edge_cases(tmp_path: Path) -> None:
    # 1. CJK hardware_block_diagram
    r_hw = render_diagram(
        {
            "template": "hardware_block_diagram",
            "title": "嵌入式控制板硬件框图",
            "core": {"name": "主控 MCU", "subtitle": "ARM Cortex-M4"},
            "top_blocks": [{"name": "24V 电源模块", "kind": "power", "bus": "3.3V"}],
            "left_blocks": [{"name": "压力传感器", "bus": "ADC"}],
            "right_blocks": [{"name": "隔离 CAN 总线", "kind": "interface", "bus": "CAN-FD"}],
            "bottom_blocks": [{"name": "铁电存储器", "kind": "memory", "bus": "SPI"}],
        },
        tmp_path / "hw",
        export_png=False,
    )
    assert r_hw["geometry_check"]["passed"] is True
    assert r_hw["geometry_check"]["font_warnings"] == []

    # 2. CJK protocol_sequence with self-call and phase band
    r_seq = render_diagram(
        {
            "template": "protocol_sequence",
            "title": "Modbus 轮询时序图",
            "participants": [
                {"id": "h", "name": "主站控制器", "focal": True},
                {"id": "s", "name": "变频从站"},
            ],
            "phases": [{"kind": "LOOP", "label": "周期采集", "from_step": 1, "to_step": 3}],
            "messages": [
                {"from": "h", "to": "s", "label": "读保持寄存器 0x03", "latency": "0 ms"},
                {"from": "s", "to": "h", "label": "返回温度与电流", "kind": "response", "latency": "14 ms"},
                {"from": "h", "to": "h", "label": "CRC16 校验", "role": "accent"},
            ],
        },
        tmp_path / "seq",
        export_png=False,
    )
    assert r_seq["geometry_check"]["passed"] is True
    assert r_seq["geometry_check"]["diagonal_lines"] == 0

    # 3. confusion_matrix raw counts mode & dark skin
    r_cm = render_diagram(
        {
            "template": "confusion_matrix",
            "title": "故障分类混淆矩阵",
            "labels": ["正常", "过流", "过温"],
            "matrix": [[48, 1, 1], [2, 46, 2], [0, 2, 48]],
            "normalize": False,
        },
        tmp_path / "cm",
        skin_name="dark",
        export_png=False,
    )
    assert r_cm["geometry_check"]["passed"] is True
    assert check_svg_geometry(Path(r_cm["svg_path"]).read_text(encoding="utf-8"))["passed"] is True

    # 4. ablation_bars truncated axis warning + delta badges
    r_ab = render_diagram(
        {
            "template": "ablation_bars",
            "title": "消融实验柱状图",
            "metric_label": "准确率 (%)",
            "axis_min": 50,
            "axis_max": 100,
            "variants": [
                {"name": "基线模型", "value": 78.0, "err": 1.0, "baseline": True},
                {"name": "加入注意力", "value": 85.5, "err": 0.8},
                {"name": "完整方案", "value": 93.2, "err": 0.5, "focal": True},
            ],
        },
        tmp_path / "ab",
        export_png=False,
    )
    assert r_ab["geometry_check"]["passed"] is True
    assert any("does not start at 0" in w for w in r_ab["warnings"])
    assert "+15.2%" in Path(r_ab["svg_path"]).read_text(encoding="utf-8")
