"""Design tokens, WCAG contrast checks, and CJK-aware typography metrics.

Semantic role architecture adapted from diagram-design (MIT License, Cathryn Lavery).
"""

from __future__ import annotations

import math
import re
import unicodedata
from dataclasses import asdict, dataclass
from typing import Any


@dataclass(frozen=True)
class Skin:
    name: str
    description: str
    polarity: str  # "light" | "dark"
    paper: str
    paper_2: str
    surface: str
    ink: str
    muted: str
    soft: str
    rule: str
    rule_solid: str
    accent: str
    accent_tint: str
    link: str
    link_tint: str

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


# Contrast-verified skins (regular text tokens target >= 4.5:1 against paper)
SKINS: dict[str, Skin] = {
    "editorial": Skin(
        name="editorial",
        description="Warm white-smoke paper, jet-black ink, burnt-tangerine editorial focal (diagram-design default).",
        polarity="light",
        paper="#f5f5f5",
        paper_2="#ececec",
        surface="#ffffff",
        ink="#2d3142",
        muted="#4f5d75",
        soft="#5a6580",
        rule="#d8dae0",
        rule_solid="#bfc0c0",
        accent="#bf4520",
        accent_tint="#f3e6e2",
        link="#2e5aa8",
        link_tint="#e6edf7",
    ),
    "academic": Skin(
        name="academic",
        description="Crisp journal paper, deep slate ink, restrained teal focal suited for IEEE/Nature/thesis figures.",
        polarity="light",
        paper="#fafafa",
        paper_2="#f1f5f9",
        surface="#ffffff",
        ink="#1e293b",
        muted="#475569",
        soft="#526277",
        rule="#cbd5e1",
        rule_solid="#94a3b8",
        accent="#0f766e",
        accent_tint="#e6f4f2",
        link="#1d4ed8",
        link_tint="#e8effd",
    ),
    "blueprint": Skin(
        name="blueprint",
        description="Technical drawing sheet with cool ivory paper, navy ink, and cobalt accent.",
        polarity="light",
        paper="#f4f7fa",
        paper_2="#e7eef5",
        surface="#ffffff",
        ink="#1b2a41",
        muted="#3d526b",
        soft="#4a5f78",
        rule="#c7d5e4",
        rule_solid="#8fa5bd",
        accent="#1e4e8c",
        accent_tint="#e3ecf6",
        link="#0e7490",
        link_tint="#e2f2f6",
    ),
    "mono-print": Skin(
        name="mono-print",
        description="Laser-print-safe grayscale theme for B&W printed theses and archival proceedings.",
        polarity="light",
        paper="#f8f8f8",
        paper_2="#ededed",
        surface="#ffffff",
        ink="#18181b",
        muted="#4a4a52",
        soft="#575760",
        rule="#d0d0d5",
        rule_solid="#a1a1aa",
        accent="#111111",
        accent_tint="#e4e4e7",
        link="#3f3f46",
        link_tint="#ececef",
    ),
    "graphite": Skin(
        name="graphite",
        description="Neutral charcoal and zinc with subtle rust editorial highlight.",
        polarity="light",
        paper="#f4f4f6",
        paper_2="#e9e9ed",
        surface="#ffffff",
        ink="#27272a",
        muted="#4b5563",
        soft="#52525b",
        rule="#d4d4d8",
        rule_solid="#a1a1aa",
        accent="#a14424",
        accent_tint="#f1e5e1",
        link="#375a8c",
        link_tint="#e6ecf3",
    ),
    "dark": Skin(
        name="dark",
        description="High-contrast dark mode slide skin with warm coral focal highlight.",
        polarity="dark",
        paper="#2d3142",
        paper_2="#393e53",
        surface="#252938",
        ink="#f5f5f5",
        muted="#cbd5e1",
        soft="#b6c0cf",
        rule="#4c536b",
        rule_solid="#6b728e",
        accent="#f08a59",
        accent_tint="#44383b",
        link="#86b0ef",
        link_tint="#31415c",
    ),
}

# Offline-first system font stacks (no JetBrains Mono; CJK fallbacks included)
FONT_TITLE = "'Instrument Serif', 'Noto Serif', 'Noto Serif SC', Georgia, 'SimSun', serif"
FONT_SANS = "'Geist', 'PingFang SC', 'Noto Sans SC', 'Microsoft YaHei', system-ui, sans-serif"
FONT_MONO = "'Geist Mono', 'Consolas', 'SFMono-Regular', ui-monospace, monospace"

# Desaturated multi-series palettes (adapted from diagram-design style-guide.md).
# Focal series always uses skin.accent; non-focal series cycle through these tokens.
SERIES_PALETTE_LIGHT: tuple[str, ...] = (
    "#5e7a9b",  # dusty-blue
    "#5a7d52",  # darkened sage (better print contrast)
    "#9c6b50",  # rust-brown
    "#6e6479",  # slate
    "#9a7538",  # muted ochre
)
SERIES_PALETTE_DARK: tuple[str, ...] = (
    "#82a0c0",  # dusty-blue light
    "#9caf8f",  # sage light
    "#c9977a",  # rust-brown light
    "#a89eb3",  # slate light
    "#d3ad7a",  # mustard light
)
SERIES_PALETTE_MONO: tuple[str, ...] = (
    "#52525b",
    "#71717a",
    "#3f3f46",
    "#27272a",
    "#8a8a93",
)


def get_series_palette(skin: Skin) -> tuple[str, ...]:
    """Return a skin-appropriate desaturated palette for multi-series charts."""
    if skin.name == "mono-print":
        return SERIES_PALETTE_MONO
    if skin.polarity == "dark":
        return SERIES_PALETTE_DARK
    return SERIES_PALETTE_LIGHT

GOOGLE_FONTS_LINK = (
    "https://fonts.googleapis.com/css2?family=Instrument+Serif:ital@0;1"
    "&family=Geist:wght@400;500;600&family=Geist+Mono:wght@400;500;600"
    "&family=Noto+Sans+SC:wght@400;500;600&family=Noto+Serif+SC:wght@400;600&display=swap"
)

_HEX_RE = re.compile(r"^#([0-9a-fA-F]{6})$")


def get_skin(name: str = "editorial") -> Skin:
    key = name.lower().strip()
    if key not in SKINS:
        raise ValueError(f"Unknown skin '{name}'. Available: {', '.join(sorted(SKINS))}")
    return SKINS[key]


def _hex_to_rgb(color: str) -> tuple[float, float, float]:
    m = _HEX_RE.match(color.strip())
    if not m:
        raise ValueError(f"Expected 6-digit hex color, got '{color}'")
    h = m.group(1)
    return (int(h[0:2], 16) / 255.0, int(h[2:4], 16) / 255.0, int(h[4:6], 16) / 255.0)


def relative_luminance(color: str) -> float:
    """Compute WCAG 2.x relative luminance for a 6-digit hex color."""
    r, g, b = _hex_to_rgb(color)

    def lin(c: float) -> float:
        return c / 12.92 if c <= 0.03928 else ((c + 0.055) / 1.055) ** 2.4

    return 0.2126 * lin(r) + 0.7152 * lin(g) + 0.0722 * lin(b)


def contrast_ratio(fg: str, bg: str) -> float:
    """Compute WCAG 2.x contrast ratio between two hex colors."""
    l1 = relative_luminance(fg)
    l2 = relative_luminance(bg)
    hi, lo = (l1, l2) if l1 >= l2 else (l2, l1)
    return (hi + 0.05) / (lo + 0.05)


def validate_skin_contrast(skin: Skin, *, min_ratio: float = 4.5) -> dict[str, Any]:
    """Verify every text semantic role meets WCAG contrast against skin paper."""
    checks: dict[str, float] = {}
    failures: list[str] = []
    for role in ("ink", "muted", "soft", "accent", "link"):
        ratio = round(contrast_ratio(getattr(skin, role), skin.paper), 2)
        checks[role] = ratio
        if ratio < min_ratio:
            failures.append(f"{role} ({getattr(skin, role)} on {skin.paper}) = {ratio:.2f}:1 < {min_ratio:.1f}:1")
    return {"skin": skin.name, "passed": not failures, "ratios": checks, "failures": failures}


def contains_cjk(text: str) -> bool:
    """Return True if text contains any East Asian wide/Han/Hangul/Kana character."""
    for ch in text:
        code = ord(ch)
        if (
            0x4E00 <= code <= 0x9FFF
            or 0x3400 <= code <= 0x4DBF
            or 0x3000 <= code <= 0x303F
            or 0xFF00 <= code <= 0xFFEF
            or 0xAC00 <= code <= 0xD7AF
            or 0x3040 <= code <= 0x30FF
        ):
            return True
    return False


def estimate_text_width(
    text: str,
    font_size: float,
    *,
    is_mono: bool = False,
    letter_spacing: float = 0.0,
) -> float:
    """Per-character width budget from diagram-design: wide=1.0em, sans=0.60em, mono=0.62em."""
    if not text:
        return 0.0
    em_total = 0.0
    latin_adv = 0.62 if is_mono else 0.60
    for ch in text:
        cat = unicodedata.category(ch)
        if cat in ("Mn", "Me"):
            continue
        if unicodedata.east_asian_width(ch) in ("W", "F"):
            em_total += 1.04
        elif ch == " ":
            em_total += 0.34 if not is_mono else 0.62
        else:
            em_total += latin_adv
    spacing_extra = max(0, len(text) - 1) * letter_spacing
    return em_total * font_size + spacing_extra


def snap4(value: float, *, mode: str = "ceil") -> int:
    """Snap a numeric geometry value to the 4px structural grid."""
    if mode == "floor":
        return int(math.floor(value / 4.0) * 4)
    if mode == "round":
        return int(round(value / 4.0) * 4)
    return int(math.ceil(value / 4.0) * 4)
