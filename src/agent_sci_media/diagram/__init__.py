"""Publication-grade HTML + SVG vector diagram generator informed by diagram-design (MIT)."""

from agent_sci_media.diagram.render import render_diagram, render_diagram_from_file
from agent_sci_media.diagram.templates import TEMPLATE_CATALOG, list_templates
from agent_sci_media.diagram.themes import SKINS, get_skin

__all__ = [
    "SKINS",
    "TEMPLATE_CATALOG",
    "get_skin",
    "list_templates",
    "render_diagram",
    "render_diagram_from_file",
]
