from __future__ import annotations

from dataclasses import dataclass


def hex_to_rgb(hex_str: str, fallback: tuple[int, int, int] = (16, 185, 129)) -> tuple[int, int, int]:
    """Convert a #RRGGBB or #RGB hex string into an (R, G, B) integer tuple."""
    cleaned = (hex_str or "").strip().lstrip("#")
    if len(cleaned) == 3:
        cleaned = "".join(c * 2 for c in cleaned)
    if len(cleaned) != 6:
        return fallback
    try:
        return (
            int(cleaned[0:2], 16),
            int(cleaned[2:4], 16),
            int(cleaned[4:6], 16),
        )
    except ValueError:
        return fallback


def mix_rgb(
    c1: tuple[int, int, int],
    c2: tuple[int, int, int],
    alpha: float,
) -> tuple[int, int, int]:
    """Linearly interpolate between c1 (alpha=0) and c2 (alpha=1)."""
    a = 0.0 if alpha <= 0.0 else (1.0 if alpha >= 1.0 else float(alpha))
    return (
        int(round(c1[0] * (1.0 - a) + c2[0] * a)),
        int(round(c1[1] * (1.0 - a) + c2[1] * a)),
        int(round(c1[2] * (1.0 - a) + c2[2] * a)),
    )


@dataclass(frozen=True)
class VisualTheme:
    name: str
    display_name: str
    bg_top: str
    bg_bottom: str
    is_light: bool
    bg_style: str
    accent: str
    secondary: str
    text_primary: str
    text_secondary: str
    text_muted: str
    surface: str
    surface_alt: str
    border: str
    danger: str = "#EF4444"
    warn: str = "#F59E0B"
    ok: str = "#22C55E"

    @property
    def bg_top_rgb(self) -> tuple[int, int, int]:
        return hex_to_rgb(self.bg_top, (9, 9, 11))

    @property
    def bg_bottom_rgb(self) -> tuple[int, int, int]:
        return hex_to_rgb(self.bg_bottom, (18, 18, 24))

    @property
    def accent_rgb(self) -> tuple[int, int, int]:
        return hex_to_rgb(self.accent, (16, 185, 129))

    @property
    def secondary_rgb(self) -> tuple[int, int, int]:
        return hex_to_rgb(self.secondary, (163, 230, 53))

    @property
    def text_primary_rgb(self) -> tuple[int, int, int]:
        return hex_to_rgb(self.text_primary, (250, 250, 250))

    @property
    def text_secondary_rgb(self) -> tuple[int, int, int]:
        return hex_to_rgb(self.text_secondary, (161, 161, 170))

    @property
    def text_muted_rgb(self) -> tuple[int, int, int]:
        return hex_to_rgb(self.text_muted, (113, 113, 122))

    @property
    def surface_rgb(self) -> tuple[int, int, int]:
        return hex_to_rgb(self.surface, (17, 17, 21))

    @property
    def surface_alt_rgb(self) -> tuple[int, int, int]:
        return hex_to_rgb(self.surface_alt, (24, 24, 29))

    @property
    def border_rgb(self) -> tuple[int, int, int]:
        return hex_to_rgb(self.border, (46, 46, 54))

    @property
    def danger_rgb(self) -> tuple[int, int, int]:
        return hex_to_rgb(self.danger, (239, 68, 68))

    @property
    def warn_rgb(self) -> tuple[int, int, int]:
        return hex_to_rgb(self.warn, (245, 158, 11))

    @property
    def ok_rgb(self) -> tuple[int, int, int]:
        return hex_to_rgb(self.ok, (34, 197, 94))


THEMES: dict[str, VisualTheme] = {
    "cyber_emerald": VisualTheme(
        name="cyber_emerald",
        display_name="Cyber Emerald",
        bg_top="#06130E",
        bg_bottom="#0D2E20",
        is_light=False,
        bg_style="synth_grid",
        accent="#10B981",
        secondary="#A3E635",
        text_primary="#F0FDF4",
        text_secondary="#A7F3D0",
        text_muted="#6EE7B7",
        surface="#0A1F17",
        surface_alt="#113326",
        border="#1B4D3A",
    ),
    "studio_crimson": VisualTheme(
        name="studio_crimson",
        display_name="Studio Crimson",
        bg_top="#110914",
        bg_bottom="#2B0F20",
        is_light=False,
        bg_style="light_beams",
        accent="#FF3355",
        secondary="#FFB020",
        text_primary="#FFF1F2",
        text_secondary="#FECDD3",
        text_muted="#FDA4AF",
        surface="#1B0E1D",
        surface_alt="#2B1426",
        border="#4C1D35",
    ),
    "electric_cobalt": VisualTheme(
        name="electric_cobalt",
        display_name="Electric Cobalt",
        bg_top="#07102B",
        bg_bottom="#14265E",
        is_light=False,
        bg_style="aurora_waves",
        accent="#38BDF8",
        secondary="#F472B6",
        text_primary="#F0F9FF",
        text_secondary="#BAE6FD",
        text_muted="#7DD3FC",
        surface="#0B173D",
        surface_alt="#132559",
        border="#1E3A8A",
    ),
    "sunset_amber": VisualTheme(
        name="sunset_amber",
        display_name="Sunset Amber",
        bg_top="#180C06",
        bg_bottom="#33190B",
        is_light=False,
        bg_style="sonar_rings",
        accent="#FB923C",
        secondary="#FACC15",
        text_primary="#FFFBEB",
        text_secondary="#FDE68A",
        text_muted="#FDBA74",
        surface="#241209",
        surface_alt="#381C0D",
        border="#5C2D14",
    ),
    "arctic_minimal": VisualTheme(
        name="arctic_minimal",
        display_name="Arctic Minimal",
        bg_top="#F4F7FC",
        bg_bottom="#DCE7F6",
        is_light=True,
        bg_style="geo_float",
        accent="#2563EB",
        secondary="#F43F5E",
        text_primary="#0F172A",
        text_secondary="#334155",
        text_muted="#64748B",
        surface="#FFFFFF",
        surface_alt="#EAF0F9",
        border="#CBD5E1",
    ),
    "paper_studio": VisualTheme(
        name="paper_studio",
        display_name="Paper Studio",
        bg_top="#F8F7F2",
        bg_bottom="#F1EFE6",
        is_light=True,
        bg_style="editorial_grid",
        accent="#FF6B1A",
        secondary="#111111",
        text_primary="#111111",
        text_secondary="#292524",
        text_muted="#57534E",
        surface="#FFFFFF",
        surface_alt="#F4F2EA",
        border="#18181B",
    ),
    "neon_violet": VisualTheme(
        name="neon_violet",
        display_name="Neon Violet",
        bg_top="#0F071E",
        bg_bottom="#26104A",
        is_light=False,
        bg_style="constellation",
        accent="#A855F7",
        secondary="#22D3EE",
        text_primary="#FAF5FF",
        text_secondary="#E9D5FF",
        text_muted="#C084FC",
        surface="#170C2E",
        surface_alt="#231245",
        border="#4C1D95",
    ),
}

DEFAULT_THEME_NAME = "cyber_emerald"


def list_theme_names() -> list[str]:
    return list(THEMES.keys())


def get_theme(name: str) -> VisualTheme:
    key = (name or "").strip().lower()
    if key in THEMES:
        return THEMES[key]
    return THEMES[DEFAULT_THEME_NAME]


__all__ = [
    "DEFAULT_THEME_NAME",
    "THEMES",
    "VisualTheme",
    "get_theme",
    "hex_to_rgb",
    "list_theme_names",
    "mix_rgb",
]
