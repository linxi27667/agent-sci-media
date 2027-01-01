from __future__ import annotations

import json
import subprocess
import sys
from pathlib import Path

from PIL import Image, ImageDraw, ImageFilter

from agent_sci_media.mcp_server import handle_jsonrpc_message, schema_size_bytes


def test_mcp_protocol_initialize_list_and_calls(tmp_path: Path) -> None:
    init = handle_jsonrpc_message({"jsonrpc": "2.0", "id": 1, "method": "initialize", "params": {}})
    assert init is not None
    assert init["result"]["serverInfo"]["name"] == "agent-sci-media"

    ping = handle_jsonrpc_message({"jsonrpc": "2.0", "id": 2, "method": "ping"})
    assert ping == {"jsonrpc": "2.0", "id": 2, "result": {}}

    notif = handle_jsonrpc_message({"jsonrpc": "2.0", "method": "notifications/initialized"})
    assert notif is None

    listed = handle_jsonrpc_message({"jsonrpc": "2.0", "id": 3, "method": "tools/list"})
    assert listed is not None
    tool_names = {t["name"] for t in listed["result"]["tools"]}
    assert {
        "doctor",
        "list_backends",
        "get_image_metrics",
        "audit_images",
        "audit_manuscript",
        "enhance_image",
        "batch_enhance_images",
        "list_diagram_templates",
        "render_diagram",
        "render_csv_plot",
        "preflight_figures",
    }.issubset(tool_names)
    assert len(listed["result"]["tools"]) == 11
    # Keep MCP tools/list JSON schema compact
    assert 2000 < schema_size_bytes() < 12_000

    # Verify MCP schema enumerates all 14 diagram templates
    render_tool = next(t for t in listed["result"]["tools"] if t["name"] == "render_diagram")
    tpl_enum = set(render_tool["inputSchema"]["properties"]["template"]["enum"])
    assert tpl_enum == {
        "architecture",
        "flowchart",
        "layered_stack",
        "comparison_matrix",
        "timing_wave",
        "hardware_topology",
        "metric_chart",
        "roadmap",
        "state_machine",
        "ablation_table",
        "hardware_block_diagram",
        "protocol_sequence",
        "confusion_matrix",
        "ablation_bars",
    }

    r_tpl = handle_jsonrpc_message(
        {"jsonrpc": "2.0", "id": 32, "method": "tools/call", "params": {"name": "list_diagram_templates", "arguments": {}}}
    )
    assert r_tpl is not None and r_tpl["result"]["isError"] is False
    t_payload = json.loads(r_tpl["result"]["content"][0]["text"])
    assert len(t_payload["templates"]) == 14

    # Call doctor
    rdoc = handle_jsonrpc_message(
        {"jsonrpc": "2.0", "id": 31, "method": "tools/call", "params": {"name": "doctor", "arguments": {}}}
    )
    assert rdoc is not None and rdoc["result"]["isError"] is False
    doc_payload = json.loads(rdoc["result"]["content"][0]["text"])
    assert doc_payload["overall_status"] in {"ready_ai", "ready_classic_only", "degraded"}
    assert "remediation_steps" in doc_payload

    # Call list_backends
    rb = handle_jsonrpc_message(
        {"jsonrpc": "2.0", "id": 4, "method": "tools/call", "params": {"name": "list_backends", "arguments": {}}}
    )
    assert rb is not None and rb["result"]["isError"] is False
    b_payload = json.loads(rb["result"]["content"][0]["text"])
    assert "auto_selected" in b_payload

    # Call enhance_image + audit_images + render_diagram
    figs = tmp_path / "figs"
    figs.mkdir()
    img = Image.new("RGB", (200, 150), (220, 225, 230))
    ImageDraw.Draw(img).rectangle((20, 20, 180, 130), fill=(50, 60, 80))
    img = img.filter(ImageFilter.GaussianBlur(radius=2.0))
    img_path = figs / "sample.png"
    img.save(img_path, format="PNG")

    re = handle_jsonrpc_message(
        {
            "jsonrpc": "2.0",
            "id": 5,
            "method": "tools/call",
            "params": {
                "name": "enhance_image",
                "arguments": {
                    "input_path": str(img_path),
                    "output_path": str(tmp_path / "enh" / "sample.png"),
                    "scale": 2,
                    "target_dpi": 300,
                    "backend": "pillow_numpy_classic",
                },
            },
        }
    )
    assert re is not None and re["result"]["isError"] is False
    e_payload = json.loads(re["result"]["content"][0]["text"])
    assert e_payload["output_size"] == [400, 300]
    assert e_payload["is_ai_super_resolution"] is False

    ra = handle_jsonrpc_message(
        {
            "jsonrpc": "2.0",
            "id": 6,
            "method": "tools/call",
            "params": {"name": "audit_images", "arguments": {"directory": str(figs)}},
        }
    )
    assert ra is not None and ra["result"]["isError"] is False
    a_payload = json.loads(ra["result"]["content"][0]["text"])
    assert a_payload["summary"]["total_raster"] == 1

    rd = handle_jsonrpc_message(
        {
            "jsonrpc": "2.0",
            "id": 7,
            "method": "tools/call",
            "params": {
                "name": "render_diagram",
                "arguments": {
                    "out_dir": str(tmp_path / "diag"),
                    "export_png": False,
                    "spec": {
                        "template": "comparison_matrix",
                        "title": "MCP Matrix",
                        "columns": [{"name": "A"}, {"name": "B", "focal": True}],
                        "rows": [{"metric": "Speed", "values": ["partial", "full"]}],
                    },
                },
            },
        }
    )
    assert rd is not None and rd["result"]["isError"] is False
    d_payload = json.loads(rd["result"]["content"][0]["text"])
    assert Path(d_payload["svg_path"]).is_file()

    # Render one of the new engineering templates via MCP
    rd2 = handle_jsonrpc_message(
        {
            "jsonrpc": "2.0",
            "id": 8,
            "method": "tools/call",
            "params": {
                "name": "render_diagram",
                "arguments": {
                    "out_dir": str(tmp_path / "diag_tw"),
                    "template": "timing_wave",
                    "export_png": False,
                    "spec": {
                        "title": "MCP SPI Timing",
                        "slots": 8,
                        "signals": [
                            {"name": "CS#", "wave": "10000001"},
                            {"name": "SCLK", "kind": "clock", "wave": "0pppppp0"},
                        ],
                    },
                },
            },
        }
    )
    assert rd2 is not None and rd2["result"]["isError"] is False
    d2_payload = json.loads(rd2["result"]["content"][0]["text"])
    assert Path(d2_payload["svg_path"]).is_file()
    assert d2_payload["geometry_check"]["passed"] is True

    # Call audit_manuscript on a .tex file via MCP
    tex_file = tmp_path / "paper.tex"
    tex_file.write_text(
        "\\includegraphics[width=10cm]{figs/sample.png}\n\\includegraphics[width=8cm]{missing.png}\n",
        encoding="utf-8",
    )
    r_man = handle_jsonrpc_message(
        {
            "jsonrpc": "2.0",
            "id": 99,
            "method": "tools/call",
            "params": {"name": "audit_manuscript", "arguments": {"manuscript_path": str(tex_file)}},
        }
    )
    assert r_man is not None and r_man["result"]["isError"] is False
    man_payload = json.loads(r_man["result"]["content"][0]["text"])
    assert man_payload["manuscript_type"] == "tex"
    assert man_payload["summary"]["missing"] == 1
    assert "consistency" in man_payload

    # Call render_csv_plot via MCP with inline data + audit_images --out-html
    r_plot = handle_jsonrpc_message(
        {
            "jsonrpc": "2.0",
            "id": 100,
            "method": "tools/call",
            "params": {
                "name": "render_csv_plot",
                "arguments": {
                    "out_dir": str(tmp_path / "mcp_plot"),
                    "kind": "scatter",
                    "title": "MCP Pareto",
                    "pareto": "max-y,min-x",
                    "export_png": False,
                    "data": [
                        {"model": "A", "latency": 5.0, "acc": 85.0},
                        {"model": "B", "latency": 12.0, "acc": 83.0},
                        {"model": "C", "latency": 9.0, "acc": 92.0},
                    ],
                },
            },
        }
    )
    assert r_plot is not None and r_plot["result"]["isError"] is False
    p_payload = json.loads(r_plot["result"]["content"][0]["text"])
    assert p_payload["geometry_check"]["passed"] is True
    assert p_payload["stats"]["pareto_count"] == 2
    assert Path(p_payload["svg_path"]).is_file()

    out_html = tmp_path / "mcp_audit.html"
    ra_html = handle_jsonrpc_message(
        {
            "jsonrpc": "2.0",
            "id": 101,
            "method": "tools/call",
            "params": {
                "name": "audit_images",
                "arguments": {"directory": str(figs), "out_html": str(out_html)},
            },
        }
    )
    assert ra_html is not None and ra_html["result"]["isError"] is False
    assert out_html.is_file()
    assert "data:image/jpeg;base64," in out_html.read_text(encoding="utf-8")


def test_mcp_stdio_roundtrip() -> None:
    req = json.dumps({"jsonrpc": "2.0", "id": 9, "method": "tools/list"}) + "\n"
    proc = subprocess.run(
        [sys.executable, "-m", "agent_sci_media.cli", "mcp"],
        input=req,
        text=True,
        capture_output=True,
        check=True,
        timeout=15,
    )
    line = proc.stdout.strip().splitlines()[0]
    resp = json.loads(line)
    assert resp["id"] == 9
    assert len(resp["result"]["tools"]) >= 6
