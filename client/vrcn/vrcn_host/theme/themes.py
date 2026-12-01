"""vrcn_host.theme.themes - the built-in base themes of VRCN as complete semantic token sets.

Every theme has the SAME keys (`KEYS`; tests/vrcn/test_theme_engine.py checks it). The names are semantic, not colour names, so the Appearance page
and `.vrcntheme` files address "the hover colour" and not "that red":

  bg0 app background (titlebar, inputs)   bg1 sidebar / right column / status bar   bg2 content area   bg3 cards, popups   bg4 hover, secondary buttons
  line separators                         text / text2 (secondary) / text3 (muted)
  accent + accent_hover + accent_text     ok / warn / danger / info (+ `*_bg`: a translucent background for pills; "" = derived from the colour)
  selection, shadow                       font_ui, font_mono, font_size (pt)      radius_sm / radius_md / radius_lg / radius_pill
  density compact | normal | roomy        nav_width, right_width (px)             chart1..chart6 (series colours)
  trust_visitor .. trust_friend           the VRChat trust ranks (shared by every page that shows people)
  bg_image, bg_image_opacity, bg_image_blur, bg_image_fit (fill | fit | tile): a wallpaper behind the content (QWidget#root paints it)

`noir` is yesterday's design (theme/tokens.py, the dashboard palette); `midnight` is the default (Discord-like dark blue-grey, the Neglect red only as the
accent); `daylight` the light twin; `amoled` pure black. Theme.resolve() fills the derived values (`accent_hover`, `*_bg`, `accent_text`, row heights)."""

from __future__ import annotations

KEYS: tuple[str, ...] = (
    "bg0", "bg1", "bg2", "bg3", "bg4", "line", "text", "text2", "text3",
    "accent", "accent_hover", "accent_text", "ok", "warn", "danger", "info", "ok_bg", "warn_bg", "danger_bg", "info_bg", "selection", "shadow",
    "font_ui", "font_mono", "font_size", "radius_sm", "radius_md", "radius_lg", "radius_pill", "density", "nav_width", "right_width",
    "chart1", "chart2", "chart3", "chart4", "chart5", "chart6",
    "trust_visitor", "trust_new", "trust_user", "trust_known", "trust_trusted", "trust_nuisance", "trust_friend",
    "bg_image", "bg_image_opacity", "bg_image_blur", "bg_image_fit",
)

# VRChat's trust colours (the same in every theme; Appearance may override them)
_TRUST = {
    "trust_visitor": "#cccccc", "trust_new": "#1778ff", "trust_user": "#2bcf5c", "trust_known": "#ff7b42", "trust_trusted": "#8143e6",
    "trust_nuisance": "#782f2f", "trust_friend": "#ffff00",
}
_SHAPE = {
    "font_ui": "Segoe UI", "font_mono": "Cascadia Mono", "font_size": "10pt", "radius_sm": "6px", "radius_md": "8px", "radius_lg": "12px",
    "radius_pill": "999px", "density": "normal", "nav_width": "232px", "right_width": "280px",
    "bg_image": "", "bg_image_opacity": "1", "bg_image_blur": "0", "bg_image_fit": "fill",
}
_DERIVED_EMPTY = {"accent_hover": "", "accent_text": "", "ok_bg": "", "warn_bg": "", "danger_bg": "", "info_bg": ""}

THEMES: dict[str, dict[str, str]] = {
    "midnight": {
        "bg0": "#1e1f22", "bg1": "#2b2d31", "bg2": "#313338", "bg3": "#383a40", "bg4": "#404249", "line": "#3f4147",
        "text": "#dbdee1", "text2": "#b5bac1", "text3": "#949ba4",
        "accent": "#d0121f", "ok": "#23a55a", "warn": "#f0b232", "danger": "#f23f43", "info": "#5865f2", "selection": "#4b4e58", "shadow": "rgba(0, 0, 0, 0.45)",
        "chart1": "#5865f2", "chart2": "#23a55a", "chart3": "#f0b232", "chart4": "#eb459e", "chart5": "#3ba55c", "chart6": "#faa61a",
        **_TRUST, **_SHAPE, **_DERIVED_EMPTY,
    },
    "daylight": {
        "bg0": "#e3e5e8", "bg1": "#f2f3f5", "bg2": "#ffffff", "bg3": "#f2f3f5", "bg4": "#e3e5e8", "line": "#d7d9dc",
        "text": "#313338", "text2": "#4e5058", "text3": "#6d6f78",
        "accent": "#d0121f", "ok": "#1f8b4c", "warn": "#b7791f", "danger": "#d83c3e", "info": "#5865f2", "selection": "#c7ccd1", "shadow": "rgba(0, 0, 0, 0.15)",
        "chart1": "#5865f2", "chart2": "#1f8b4c", "chart3": "#b7791f", "chart4": "#c2286c", "chart5": "#2f7d57", "chart6": "#d9822b",
        **_TRUST, "trust_friend": "#b5a800", "trust_visitor": "#8a8f98", **_SHAPE, **_DERIVED_EMPTY,
    },
    "noir": {
        "bg0": "#050304", "bg1": "#050304", "bg2": "#0b0708", "bg3": "#19090c", "bg4": "#2b060b", "line": "#2a2224",
        "text": "#f7efe6", "text2": "#c4bcb4", "text3": "#b3a59a",
        "accent": "#d0121f", "accent_hover": "#ff4452", "ok": "#4ade9d", "warn": "#f5b942", "danger": "#ff4452", "info": "#7db4ff", "selection": "#7d0a15",
        "shadow": "rgba(0, 0, 0, 0.55)",
        "chart1": "#d0121f", "chart2": "#c4bcb4", "chart3": "#4ade9d", "chart4": "#f5b942", "chart5": "#7db4ff", "chart6": "#ff6a75",
        **_TRUST, **_SHAPE, **{k: v for k, v in _DERIVED_EMPTY.items() if k != "accent_hover"}, "radius_md": "14px", "radius_lg": "20px", "radius_sm": "10px",
    },
    "amoled": {
        "bg0": "#000000", "bg1": "#000000", "bg2": "#000000", "bg3": "#111214", "bg4": "#1c1d21", "line": "#1f2024",
        "text": "#e6e8eb", "text2": "#b0b4ba", "text3": "#7f848c",
        "accent": "#d0121f", "ok": "#23a55a", "warn": "#f0b232", "danger": "#f23f43", "info": "#5865f2", "selection": "#2a2c33", "shadow": "rgba(0, 0, 0, 0.7)",
        "chart1": "#5865f2", "chart2": "#23a55a", "chart3": "#f0b232", "chart4": "#eb459e", "chart5": "#3ba55c", "chart6": "#faa61a",
        **_TRUST, **_SHAPE, **_DERIVED_EMPTY,
    },
}
DEFAULT_THEME = "midnight"
# the twin a theme falls back to when `mode` asks for the other brightness (Theme.effective_base)
LIGHT_TWIN: dict[str, str] = {"midnight": "daylight", "noir": "daylight", "amoled": "daylight"}
DARK_TWIN: dict[str, str] = {"daylight": "midnight"}
DENSITY: dict[str, dict[str, int]] = {  # px: list rows, nav items, controls (buttons / inputs), card padding
    "compact": {"row_height": 26, "nav_item_height": 28, "control_height": 26, "pad": 10},
    "normal": {"row_height": 32, "nav_item_height": 34, "control_height": 30, "pad": 14},
    "roomy": {"row_height": 38, "nav_item_height": 40, "control_height": 34, "pad": 18},
}

__all__ = ["DARK_TWIN", "DEFAULT_THEME", "DENSITY", "KEYS", "LIGHT_TWIN", "THEMES"]
