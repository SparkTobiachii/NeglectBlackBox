"""vrcn_host.theme - the theme engine of Nebula: named base themes (themes.py), user overrides, a Discord-like QSS template (base.qss), a matching QPalette,
tinted SVG icons, `.vrcntheme` files and the settings keys that persist all of it.

Rule for every widget (host and package): NO literal colours. Colours come from `ctx.theme.color("accent")` / `rgba("text", .1)` AT PAINT TIME, from
`{token}` placeholders in a QSS template (`add_qss`), or from objectName + `role` / `tone` / `level` properties that base.qss styles. Widgets that paint
with QPainter connect `Bus.theme_changed` (mixin `vrcn_host.ui.widgets.ThemeAware`). tests/vrcn/test_no_hardcoded_colours.py enforces it.

`Theme` (the contract's protocol, additive since contracts 1):
  mode / base / overrides / custom_qss   the user's choice: "dark" | "light" | "system" (Windows: AppsUseLightTheme, elsewhere dark), a THEMES name,
                                         token overrides, free QSS appended last. `load(settings)` / `save(settings)` keep them in `theme.*`
  tokens          the RESOLVED tokens (Qt-ready strings) PLUS the 25 old noir keys mapped onto them (`bg`->bg0, `muted`->text3, `red2`->danger, ...)
                  so package code written against tokens.py keeps rendering until it migrates
  resolve()       base -> overrides -> derived values (accent_hover, accent_text, *_bg, density heights, font sizes); rebuilds `tokens`
  color(name)     a token as Qt understands it (`#rrggbb` or `rgba(r, g, b, 0-255)`); rgba(name, alpha) the same colour with another alpha
  qcolor(name)    a QColor;  font(role) a QFont;  metric(name) an int px value;  is_dark from the luminance of bg2
  qss(extra)      base.qss + every `add_qss` template (re-rendered on every call) + custom_qss + `extra`
  palette()       a QPalette for widgets without a stylesheet rule (dialogs, tooltips, item views)
  apply(app, bus) palette + stylesheet + repolish of every top-level widget + `bus.theme_changed.emit(tokens)`
  icon(name)      the SVG path (""), icon(name, colour) / qicon(name) a QIcon tinted with a token (cached)
  export() / import_(), available_themes(), themes_dir(paths)   `.vrcntheme` JSON: {"name", "author", "base", "overrides", "custom_qss"}

Placeholders: `{name}` is replaced when `name` is a token; every other brace stays, and `{{` / `}}` collapse to one brace, so a template written for
`str.format` renders the same way."""

from __future__ import annotations

import json
import logging
import math
import re
import sys
from pathlib import Path
from typing import Any

from vrcn_host.theme.themes import (
    ANIM_FACTOR,
    DARK_TWIN,
    DEFAULT_THEME,
    DENSITY,
    KEYS,
    LIGHT_TWIN,
    NAMES,
    THEME_REV,
    THEMES,
)
from vrcn_host.theme.tokens import QT_TOKENS, TOKENS

log = logging.getLogger("vrcn.theme")
ASSETS = Path(__file__).resolve().parent.parent / "assets"
TEMPLATE = Path(__file__).resolve().parent / "base.qss"
MODES = ("dark", "light", "system")
SETTINGS_KEYS = ("theme.mode", "theme.base", "theme.overrides", "theme.custom_qss")
THEME_SUFFIX = ".vrcntheme"
# Qt-only compatibility values (the old QT_EXTRA names); kept so package templates written for them still render
QT_EXTRA: dict[str, str] = {"radius_card": "{radius_md}", "serif_qt": "{font_ui}", "sans_qt": "{font_ui}", "nav_item_height": "{nav_item_height}"}
# old tokens.py name -> semantic token (the noir compatibility layer in `tokens`)
COMPAT: dict[str, str] = {
    "bg": "bg0", "text": "text", "muted": "text3", "red": "accent", "red2": "danger", "crimson": "selection", "wine": "bg4", "gold": "text2",
    "goldbright": "text", "golddim": "text3", "glass": "bg3", "glass2": "bg4", "card2": "bg3", "line": "line", "accent": "accent", "accent2": "accent_hover",
    "green": "ok", "greenbg": "ok_bg", "redbg": "danger_bg", "amber": "warn", "amberbg": "warn_bg", "blue": "info", "radius": "radius_md",
    "shadow": "shadow", "serif": "font_ui", "sans": "font_ui", "radius_small": "radius_sm",
}
_PLACEHOLDER = re.compile(r"\{([A-Za-z_][A-Za-z0-9_]*)\}")
_RGBA = re.compile(r"rgba?\(\s*([\d.]+)\s*,\s*([\d.]+)\s*,\s*([\d.]+)\s*(?:,\s*([\d.]+%?)\s*)?\)")
_GRADIENT = re.compile(r"linear-gradient\(\s*([\d.]+)deg\s*,\s*(.*)\)\s*$", re.S)
_STOP = re.compile(r"(#[0-9a-fA-F]{3,8}|rgba?\([^)]*\))\s*([\d.]+)%")
_HEX = re.compile(r"^#([0-9a-fA-F]{3}|[0-9a-fA-F]{6}|[0-9a-fA-F]{8})$")
_FONT_KEYS = ("font_ui", "font_mono")


# ---------------------------------------------------------------- colour maths
def _alpha255(a: str | None) -> int:
    if a is None:
        return 255
    if a.endswith("%"):
        return max(0, min(255, round(float(a[:-1]) / 100 * 255)))
    v = float(a)
    return max(0, min(255, round(v * 255 if v <= 1 else v)))


def parse_rgb(value: str) -> tuple[int, int, int, int] | None:
    """`#rgb` / `#rrggbb` / `#rrggbbaa` / `rgba(...)` -> (r, g, b, a 0-255); None for anything else (gradients, names, "")."""
    value = (value or "").strip()
    m = _HEX.match(value)
    if m:
        h = m.group(1)
        if len(h) == 3:
            h = "".join(c * 2 for c in h)
        r, g, b = (int(h[i:i + 2], 16) for i in (0, 2, 4))
        return r, g, b, int(h[6:8], 16) if len(h) == 8 else 255
    m = _RGBA.fullmatch(value)
    if m:
        return int(float(m.group(1))), int(float(m.group(2))), int(float(m.group(3))), _alpha255(m.group(4))
    return None


def _hex(r: float, g: float, b: float) -> str:
    clamp = lambda c: max(0, min(255, round(c)))  # noqa: E731
    return f"#{clamp(r):02x}{clamp(g):02x}{clamp(b):02x}"


def qt_color(value: str) -> str:
    """One CSS colour -> Qt stylesheet colour (`rgba(r, g, b, .28)` becomes `rgba(r, g, b, 71)`; hex and names pass through)."""
    value = value.strip()
    m = _RGBA.fullmatch(value)
    if m:
        r, g, b = (int(float(m.group(i))) for i in (1, 2, 3))
        return f"rgba({r}, {g}, {b}, {_alpha255(m.group(4))})"
    return value


def qt_gradient(value: str) -> str:
    """`linear-gradient(155deg, c1 0%, c2 42%, c3 100%)` -> `qlineargradient(x1, y1, x2, y2, stop:...)` with the angle turned into a unit vector."""
    m = _GRADIENT.match(value.strip())
    if not m:
        return qt_color(value)
    angle = math.radians(float(m.group(1)))
    dx, dy = math.sin(angle), -math.cos(angle)  # CSS: 0deg = to top, 90deg = to right
    x1, y1, x2, y2 = (0.5 - dx / 2, 0.5 - dy / 2, 0.5 + dx / 2, 0.5 + dy / 2)
    stops = [f"stop:{float(pos) / 100:.2f} {qt_color(col)}" for col, pos in _STOP.findall(m.group(2))]
    if not stops:
        return qt_color(value)
    return f"qlineargradient(x1:{x1:.3f}, y1:{y1:.3f}, x2:{x2:.3f}, y2:{y2:.3f}, {', '.join(stops)})"


def gradient_middle(value: str) -> str:
    m = _GRADIENT.match(value.strip())
    stops = _STOP.findall(m.group(2)) if m else []
    return qt_color(stops[len(stops) // 2][0]) if stops else qt_color(value)


def qt_value(name: str, value: str) -> str:
    """Any token value as the QSS wants it (gradients become qlineargradient, font lists their first family in quotes, rgba alphas 0-255)."""
    value = str(value)
    if value.startswith("linear-gradient"):
        return qt_gradient(value)
    if name in _FONT_KEYS or name in ("serif", "sans"):
        first = value.split(",")[0].strip().strip('"').strip("'")
        return f'"{first}"'
    return qt_color(value)


def mix(a: str, b: str, amount: float) -> str:
    """`a` moved towards `b` by `amount` (0..1); a colour that cannot be parsed is returned as it is."""
    ca, cb = parse_rgb(a), parse_rgb(b)
    if ca is None or cb is None:
        return a
    return _hex(*(ca[i] + (cb[i] - ca[i]) * amount for i in range(3)))


def lighten(hex_color: str, amount: float) -> str:
    """Mixed towards white by `amount` (0..1); anything that is not a colour is returned unchanged."""
    return mix(hex_color, "#ffffff", amount)


def darken(hex_color: str, amount: float) -> str:
    return mix(hex_color, "#000000", amount)


def luminance(value: str) -> float:
    """Relative luminance 0..1 (WCAG); 0 for a value that is not a colour."""
    c = parse_rgb(value)
    if c is None:
        return 0.0

    def lin(x: int) -> float:
        s = x / 255
        return s / 12.92 if s <= 0.03928 else ((s + 0.055) / 1.055) ** 2.4

    return 0.2126 * lin(c[0]) + 0.7152 * lin(c[1]) + 0.0722 * lin(c[2])


def contrast_text(background: str, dark: str = "#1e1f22", light: str = "#ffffff") -> str:
    """The text colour that reads on `background`: `light` on dark backgrounds, `dark` on light ones."""
    return light if luminance(background) < 0.4 else dark


def with_alpha(value: str, alpha: float) -> str:
    """`value` (hex / rgba) as `rgba(r, g, b, A)` with alpha 0..1 (or 0..255)."""
    c = parse_rgb(value)
    if c is None:
        return value
    return f"rgba({c[0]}, {c[1]}, {c[2]}, {_alpha255(str(alpha))})"


def render(template: str, values: dict[str, str]) -> str:
    """Replace `{token}` placeholders; leave every other brace; collapse `{{` / `}}`."""
    def sub(m: re.Match) -> str:
        return values.get(m.group(1)) or m.group(0)

    out = _PLACEHOLDER.sub(sub, template.replace("{{", "\x00").replace("}}", "\x01"))
    return out.replace("\x00", "{").replace("\x01", "}")


def system_is_light() -> bool:
    """Windows: HKCU\\...\\Themes\\Personalize AppsUseLightTheme; every other platform answers "dark"."""
    if sys.platform != "win32":
        return False
    try:
        import winreg  # type: ignore[import-not-found]

        with winreg.OpenKey(winreg.HKEY_CURRENT_USER, r"Software\Microsoft\Windows\CurrentVersion\Themes\Personalize") as key:  # type: ignore[attr-defined]
            return int(winreg.QueryValueEx(key, "AppsUseLightTheme")[0]) == 1  # type: ignore[attr-defined]
    except OSError:
        return False


def _px(value: Any, default: int = 0) -> int:
    try:
        return round(float(str(value).strip().rstrip("px").rstrip("pt")))
    except ValueError:
        return default


def _clamp(value: Any, lo: float, hi: float, default: float) -> float:
    try:
        return max(lo, min(hi, float(str(value).strip() or default)))
    except ValueError:
        return default


def _pt(value: Any, default: int = 10) -> int:
    return _px(value, default)


# ---------------------------------------------------------------- the theme
class Theme:
    _current: Theme | None = None

    def __init__(self, template: str | None = None, assets: Path | None = None, base: str = DEFAULT_THEME, mode: str = ""):
        self.base = base if base in THEMES else DEFAULT_THEME
        self.mode = mode if mode in MODES else ("dark" if luminance(THEMES[self.base]["bg2"]) < 0.4 else "light")
        self.overrides: dict[str, str] = {}
        self.custom_qss = ""
        self.assets = Path(assets) if assets else ASSETS
        self._template = template if template is not None else (TEMPLATE.read_text("utf-8") if TEMPLATE.exists() else "")
        self._extra: list[str] = []
        self._qss_images: dict[tuple[str, str], str] = {}  # (image, colour) -> QSS value (host 1.3.1)
        self._icons: dict[tuple[str, str], Any] = {}
        self.tokens: dict[str, str] = {}
        self.qt_tokens: dict[str, str] = {}
        self.resolve()
        Theme._current = self

    @classmethod
    def current(cls) -> Theme:
        """The last created / applied theme (for widgets that have no `ctx`, e.g. the status bar lamps)."""
        return cls._current if cls._current is not None else Theme()

    # -- resolution
    def effective_base(self) -> str:
        """`base`, swapped for its light / dark twin when `mode` asks for the other brightness."""
        want_light = self.mode == "light" or (self.mode == "system" and system_is_light())
        base_dark = luminance(THEMES[self.base]["bg2"]) < 0.4
        if want_light and base_dark:
            return LIGHT_TWIN.get(self.base, "daylight")
        if self.mode in ("dark", "system") and not want_light and not base_dark:
            return DARK_TWIN.get(self.base, DEFAULT_THEME)
        return self.base

    def resolve(self) -> dict[str, str]:
        """base -> overrides -> derived values; refreshes `tokens` (Qt-ready) and returns the semantic dict (incl. derived, without the compat keys)."""
        t: dict[str, str] = {k: str(v) for k, v in THEMES[self.effective_base()].items()}
        t.update({str(k): str(v) for k, v in self.overrides.items() if str(k) in KEYS and v is not None})
        dark = luminance(t["bg2"]) < 0.4
        t["accent_hover"] = t.get("accent_hover") or (lighten(t["accent"], 0.14) if dark else darken(t["accent"], 0.12))
        t["accent_text"] = t.get("accent_text") or contrast_text(t["accent"])
        for name in ("ok", "warn", "danger", "info"):
            t[f"{name}_bg"] = t.get(f"{name}_bg") or with_alpha(t[name], 0.18 if dark else 0.14)
        t["accent_bg"] = with_alpha(t["accent"], 0.18 if dark else 0.14)
        t["text_bg"] = with_alpha(t["text"], 0.08 if dark else 0.06)
        t["hover"] = t["bg4"]
        t["pressed"] = lighten(t["bg4"], 0.06) if dark else darken(t["bg4"], 0.06)
        t["scroll"] = with_alpha(t["text3"], 0.35)
        t["is_dark"] = "1" if dark else "0"
        size = _pt(t["font_size"], 10)
        t["font_size"] = f"{size}pt"
        t["font_size_sm"] = f"{max(7, size - 2)}pt"
        t["font_size_xs"] = f"{max(6, size - 3)}pt"
        t["font_size_h1"] = f"{size + 6}pt"  # host 1.3.0: calmer headings (was +10 / +5)
        t["font_size_h2"] = f"{size + 3}pt"
        t["font_size_section"] = f"{max(7, size - 1)}pt"
        t["font_size_title"] = f"{size + 1}pt"
        t["density"] = t["density"] if t["density"] in DENSITY else "normal"
        for k, v in DENSITY[t["density"]].items():
            t[k] = f"{v}px"
        t["pad_sm"] = f"{max(4, DENSITY[t['density']]['pad'] - 6)}px"
        for k in ("nav_width", "right_width", "radius_sm", "radius_md", "radius_lg", "radius_pill", "bg_image_blur"):
            t[k] = f"{_px(t[k])}px"
        t["bg_image_opacity"] = str(_clamp(t["bg_image_opacity"], 0.0, 1.0, 1.0))
        t["bg_gradient"] = "on" if str(t["bg_gradient"]).lower() in ("on", "1", "true", "yes") else "off"
        t["bg_gradient_strength"] = str(_clamp(t["bg_gradient_strength"], 0.0, 1.0, 0.5))
        glass = _clamp(t["glass_opacity"], 0.3, 1.0, 1.0)
        t["glass_opacity"] = str(glass)
        # glass surfaces (host 1.2.0): the side surfaces / cards with the theme's glass opacity, a soft 1 px edge, the accent glow of active items
        border = _clamp(t["glass_border"], 0.0, 1.0, 0.5)
        highlight = _clamp(t["glass_highlight"], 0.0, 1.0, 0.0)
        glow = _clamp(t["glow_strength"], 0.0, 1.0, 0.6)
        t["glass_border"], t["glass_highlight"], t["glow_strength"] = str(border), str(highlight), str(glow)
        t["glass_blur"] = str(round(_clamp(t["glass_blur"], 0, 40, 10)))
        t["anim_speed"] = t["anim_speed"] if t["anim_speed"] in ANIM_FACTOR else "normal"
        t["window_radius"] = f"{round(_clamp(str(t['window_radius']).rstrip('px'), 0, 24, 10))}px"
        t["bg_gradient_color"] = t["bg_gradient_color"] if parse_rgb(t["bg_gradient_color"]) else t["accent"]
        t["glass_bg"] = with_alpha(t["bg1"], glass)
        t["glass_card"] = with_alpha(t["bg3"], min(1.0, glass + 0.12))
        t["glass_hover"] = with_alpha(t["text"], 0.07 if dark else 0.06)
        t["glass_line"] = with_alpha(t["text"], (0.18 if dark else 0.2) * border) if glass < 1 else (t["line"] if border >= 0.5 else with_alpha(t["line"], border * 2))
        t["glass_shine"] = with_alpha("#ffffff", (0.16 if dark else 0.7) * highlight)
        t["glow"] = with_alpha(t["accent"], (0.6 if dark else 0.4) * glow)
        t["accent_soft"] = with_alpha(t["accent"], 0.24 if dark else 0.14)
        t["bg_image_fit"] = t["bg_image_fit"] if t["bg_image_fit"] in ("fill", "fit", "tile") else "fill"
        self._semantic = t
        qt = {name: qt_value(name, value) for name, value in t.items()}
        for old, new in COMPAT.items():
            qt.setdefault(old, qt[new])
        for name, tpl in QT_EXTRA.items():
            qt[name] = render(tpl, qt)
        self.tokens = qt
        self.qt_tokens = {k: qt[k] for k in ("nav_width", "right_width", "radius_sm", "radius_md", "radius_lg", "radius_pill", "nav_item_height", "font_size", "font_ui", "font_mono")}
        self.qt_tokens.update({k: qt[k] for k in QT_TOKENS if k in qt})
        self.qt_tokens.update({k: qt[k] for k in QT_EXTRA})
        return dict(t)

    @property
    def semantic(self) -> dict[str, str]:
        """The resolved semantic tokens (CSS-ish values, no compat keys) - what `.vrcntheme` overrides address."""
        return dict(self._semantic)

    @property
    def is_dark(self) -> bool:
        return self._semantic.get("is_dark") == "1"

    # -- values
    def values(self) -> dict[str, str]:
        return dict(self.tokens)

    def color(self, name: str) -> str:
        value = self.tokens.get(name) or ""
        if value.startswith("linear-gradient"):
            return gradient_middle(value)
        return qt_color(value) if value else "#ff00ff"

    def rgba(self, name: str, alpha: float) -> str:
        return with_alpha(self.color(name), alpha)

    def qcolor(self, name: str, alpha: float | None = None):
        from PySide6.QtGui import QColor

        c = parse_rgb(self.color(name)) or (255, 0, 255, 255)
        col = QColor(c[0], c[1], c[2], c[3])
        if alpha is not None:
            col.setAlpha(_alpha255(str(alpha)))
        return col

    def metric(self, name: str, default: int = 0) -> int:
        """A size token as an int in px (or pt for font sizes)."""
        return _px(self.tokens.get(name, default), default)

    def anim_ms(self, base_ms: int) -> int:
        """A transition length scaled by the token anim_speed (0 = no animation)."""
        return round(base_ms * ANIM_FACTOR.get(self._semantic.get("anim_speed", "normal"), 1.0))

    def font(self, role: str = ""):
        """A QFont for a text role: "" (body), "h1", "h2", "section", "mono", "small"."""
        from PySide6.QtGui import QFont

        size = _pt(self._semantic["font_size"], 10)
        family = self._semantic["font_mono"] if role == "mono" else self._semantic["font_ui"]
        f = QFont(family.split(",")[0].strip().strip('"'))
        f.setPointSize({"h1": size + 6, "h2": size + 3, "section": max(7, size - 1), "small": max(7, size - 2)}.get(role, size))
        if role in ("h1", "h2", "section"):
            f.setWeight(QFont.Weight.DemiBold)
        return f

    # -- user changes
    def set_token(self, name: str, value: str | None) -> dict[str, str]:
        """Override one semantic token (`None` / "" removes the override). Returns the token dict (for `Bus.theme_changed`)."""
        if name not in KEYS:
            raise KeyError(name)
        if value in (None, ""):
            self.overrides.pop(name, None)
        else:
            self.overrides[name] = str(value)
        self.resolve()
        return dict(self.tokens)

    def set_base(self, name: str, keep_overrides: bool = True) -> dict[str, str]:
        if name not in THEMES:
            raise KeyError(name)
        self.base = name
        if self.mode != "system":  # picking a theme means wanting its brightness
            self.mode = "dark" if luminance(THEMES[name]["bg2"]) < 0.4 else "light"
        if not keep_overrides:
            self.overrides.clear()
        self.resolve()
        return dict(self.tokens)

    def set_mode(self, mode: str) -> dict[str, str]:
        self.mode = mode if mode in MODES else "dark"
        self.resolve()
        return dict(self.tokens)

    def set_accent(self, css_color: str) -> dict[str, str]:
        """Compatibility (the old Appearance page): a new accent; `accent_hover` follows."""
        if css_color:
            self.overrides["accent"] = css_color
            self.overrides.pop("accent_hover", None)
            self.resolve()
        return dict(self.tokens)

    def set_background(self, css_color: str) -> dict[str, str]:
        if css_color:
            self.overrides["bg0"] = css_color
            self.resolve()
        return dict(self.tokens)

    def reset(self) -> dict[str, str]:
        """Drop every override and the custom QSS (base and mode stay)."""
        self.overrides.clear()
        self.custom_qss = ""
        self.resolve()
        return dict(self.tokens)

    # -- stylesheets
    def render(self, template: str) -> str:
        if "{icon_" in template:  # host 1.3.1: QSS image placeholders (the checkbox tick), only when a template asks for one
            return render(template, {**self.tokens, **self.qss_images()})
        return render(template, self.tokens)

    def qss_images(self) -> dict[str, str]:
        """QSS values for images the stylesheet needs (host 1.3.1): `icon_check` = `url(...)` of the tick of a checked box, tinted in
        `accent_text`, written as PNG + @2x PNG (Qt picks @2x on scaled screens) into the temp folder; `none` without a Qt application or on
        any error, so the stylesheet always stays valid."""
        colour = self.color("accent_text")
        key = ("check", colour)
        cached = self._qss_images.get(key)
        if cached is not None:
            return {"icon_check": cached}
        value = "none"
        try:
            from PySide6.QtCore import QByteArray, QCoreApplication

            if QCoreApplication.instance() is not None:
                import tempfile

                from PySide6.QtGui import QImage, QPainter
                from PySide6.QtSvg import QSvgRenderer

                data = self.icon_svg("check", colour).replace(b'stroke-width="1.8"', b'stroke-width="2.8"').replace(b'viewBox="0 0 24 24"', b'viewBox="3 3 18 18"')
                renderer = QSvgRenderer(QByteArray(data))
                folder = Path(tempfile.gettempdir()) / "vrcn-theme"
                folder.mkdir(parents=True, exist_ok=True)
                stem = "check-" + colour.lstrip("#").replace("(", "").replace(")", "").replace(",", "-").replace(" ", "")
                for suffix, size in (("", 14), ("@2x", 28)):
                    img = QImage(size, size, QImage.Format.Format_ARGB32_Premultiplied)
                    img.fill(0)
                    painter = QPainter(img)
                    renderer.render(painter)
                    painter.end()
                    img.save(str(folder / f"{stem}{suffix}.png"), "PNG")
                value = 'url("' + (folder / f"{stem}.png").as_posix() + '")'
        except Exception:
            value = "none"
        self._qss_images[key] = value
        return {"icon_check": value}

    def add_qss(self, text: str) -> None:
        """A package template with `{token}` placeholders; rendered afresh on every `qss()` so it follows every theme change."""
        if text and text not in self._extra:
            self._extra.append(text)

    def qss(self, extra: str = "") -> str:
        parts = [self.render(self._template), *(self.render(t) for t in self._extra)]
        if self.custom_qss:
            parts.append(self.render(self.custom_qss))
        if extra:
            parts.append(self.render(extra))
        return "\n".join(p for p in parts if p)

    def palette(self):
        """A QPalette in the theme's colours for everything the stylesheet does not reach."""
        from PySide6.QtGui import QPalette

        p = QPalette()
        q = self.qcolor
        roles = {
            QPalette.ColorRole.Window: "bg2", QPalette.ColorRole.WindowText: "text", QPalette.ColorRole.Base: "bg0", QPalette.ColorRole.AlternateBase: "bg3",
            QPalette.ColorRole.ToolTipBase: "bg3", QPalette.ColorRole.ToolTipText: "text", QPalette.ColorRole.Text: "text", QPalette.ColorRole.Button: "bg3",
            QPalette.ColorRole.ButtonText: "text", QPalette.ColorRole.BrightText: "accent_text", QPalette.ColorRole.Highlight: "selection",
            QPalette.ColorRole.HighlightedText: "text", QPalette.ColorRole.Link: "info", QPalette.ColorRole.LinkVisited: "info", QPalette.ColorRole.PlaceholderText: "text3",
            QPalette.ColorRole.Mid: "line", QPalette.ColorRole.Dark: "bg0", QPalette.ColorRole.Light: "bg4", QPalette.ColorRole.Shadow: "bg0",
        }
        for role, name in roles.items():
            p.setColor(role, q(name))
        for role in (QPalette.ColorRole.WindowText, QPalette.ColorRole.Text, QPalette.ColorRole.ButtonText):
            p.setColor(QPalette.ColorGroup.Disabled, role, q("text3"))
        return p

    def apply(self, app, bus=None) -> dict[str, str]:
        """Palette + stylesheet on the application, repolish every widget, tell the Bus. Returns the token dict."""
        from PySide6.QtWidgets import QApplication

        self.resolve()
        Theme._current = self
        self._icons.clear()
        self._qss_images.clear()  # re-written on the next qss() (a cleaned temp folder never leaves a box without its tick)
        if app is not None:
            if hasattr(app, "setPalette"):
                app.setPalette(self.palette())
            if hasattr(app, "setStyleSheet"):
                app.setStyleSheet(self.qss())
            if isinstance(app, QApplication):
                repolish_all(app)
        if bus is not None:
            try:
                bus.theme_changed.emit(dict(self.tokens))
            except Exception:
                log.debug("theme_changed not delivered", exc_info=True)
        return dict(self.tokens)

    # -- persistence
    def load(self, settings) -> Theme:
        """`theme.mode / theme.base / theme.overrides / theme.custom_qss` from the settings (unknown values fall back to the defaults)."""
        mode = str(settings.get("theme.mode", "dark") or "dark")
        self.mode = mode if mode in MODES else "dark"
        base = str(settings.get("theme.base", DEFAULT_THEME) or DEFAULT_THEME)
        self.base = base if base in THEMES else DEFAULT_THEME
        overrides = settings.get("theme.overrides", {}) or {}
        self.overrides = {str(k): str(v) for k, v in overrides.items() if str(k) in KEYS} if isinstance(overrides, dict) else {}
        self.custom_qss = str(settings.get("theme.custom_qss", "") or "")
        try:
            rev = int(settings.get("theme.rev", 0) or 0)
        except (TypeError, ValueError):
            rev = 0
        if rev < THEME_REV:  # host 1.2.0: an untouched Midnight (the old default) becomes the new default VRCN Noir (Nebula Noir since 2.0.0) once
            if self.base == "midnight" and not self.overrides and not self.custom_qss:
                self.base = DEFAULT_THEME
            settings.set("theme.rev", THEME_REV)
        self.resolve()
        return self

    def save(self, settings) -> None:
        settings.set("theme.mode", self.mode)
        settings.set("theme.base", self.base)
        settings.set("theme.overrides", dict(self.overrides))
        settings.set("theme.custom_qss", self.custom_qss)
        settings.set("theme.rev", THEME_REV)

    def export(self, name: str = "", author: str = "") -> dict[str, Any]:
        """The `.vrcntheme` document of the current state."""
        return {"format": "vrcntheme", "version": 1, "name": name or self.base.title(), "author": author, "base": self.base, "overrides": dict(self.overrides), "custom_qss": self.custom_qss}

    def export_file(self, path: Path, name: str = "", author: str = "") -> Path:
        path = Path(path)
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(json.dumps(self.export(name, author), indent=2, ensure_ascii=False), "utf-8")
        return path

    def import_(self, doc: dict[str, Any] | str | Path, keep_overrides: bool = False) -> dict[str, str]:
        """Take over base, overrides and custom QSS from a `.vrcntheme` dict or file. `keep_overrides` merges the file over the user's overrides."""
        if not isinstance(doc, dict):
            doc = json.loads(Path(doc).read_text("utf-8"))
        if not isinstance(doc, dict) or doc.get("format", "vrcntheme") != "vrcntheme":
            raise ValueError("not a .vrcntheme document")
        base = str(doc.get("base") or DEFAULT_THEME)
        if base not in THEMES:
            raise ValueError(f"unknown base theme {base!r}")
        if self.mode != "system":
            self.mode = "dark" if luminance(THEMES[base]["bg2"]) < 0.4 else "light"
        overrides = doc.get("overrides") or {}
        if not isinstance(overrides, dict):
            raise ValueError("overrides must be an object")
        clean = {str(k): str(v) for k, v in overrides.items() if str(k) in KEYS and v not in (None, "")}
        self.base = base
        self.overrides = {**self.overrides, **clean} if keep_overrides else clean
        self.custom_qss = str(doc.get("custom_qss") or "")
        self.resolve()
        return dict(self.tokens)

    @staticmethod
    def themes_dir(paths) -> Path:
        """`%APPDATA%\\Nebula\\themes` - the user's `.vrcntheme` files."""
        return Path(paths.appdata) / "themes"

    def available_themes(self, paths=None) -> dict[str, dict[str, Any]]:
        """key -> `.vrcntheme` document (+ "file", "builtin"): the bundled presets of assets/themes, then the user's files (same key = the user wins)."""
        out: dict[str, dict[str, Any]] = {}
        for name in THEMES:  # always, even without preset files
            out[name] = {"format": "vrcntheme", "name": NAMES.get(name, name.title()), "author": "Nebula", "base": name, "overrides": {}, "custom_qss": "", "builtin": True, "file": ""}
        folders = [self.assets / "themes"] + ([self.themes_dir(paths)] if paths is not None else [])
        for folder in folders:
            if not folder.is_dir():
                continue
            for f in sorted(folder.glob(f"*{THEME_SUFFIX}")):
                try:
                    doc = json.loads(f.read_text("utf-8"))
                    if not isinstance(doc, dict) or str(doc.get("base")) not in THEMES:
                        raise ValueError("bad base")
                except (OSError, ValueError) as e:
                    log.warning("theme file %s skipped: %s", f, e)
                    continue
                key = f.stem.lower()
                out[key] = {**doc, "name": str(doc.get("name") or f.stem), "builtin": folder.parent == self.assets, "file": str(f)}
        return out

    # -- icons
    def icon(self, name: str, colour: str | None = None):
        """Without `colour`: the path of `assets/icons/<name>.svg` ("" when unknown; an existing path is returned as it is). With a colour (a token
        name or a colour string): a QIcon tinted with it."""
        if colour is not None:
            return self.qicon(name, colour)
        if not name:
            return ""
        p = Path(name)
        if p.suffix and p.exists():
            return str(p)
        cand = self.assets / "icons" / f"{name}.svg"
        return str(cand) if cand.exists() else ""

    def icon_svg(self, name: str, colour: str = "text2") -> bytes:
        """The SVG text with `currentColor` (and the legacy stroke colour) replaced by the token / colour; b"" when unknown."""
        path = self.icon(name)
        if not path:
            return b""
        try:
            svg = Path(path).read_text("utf-8")
        except OSError:
            return b""
        col = self.color(colour) if colour in self.tokens else colour
        return svg.replace("currentColor", col).replace("#f7efe6", col).encode("utf-8")

    def qicon(self, name: str, colour: str = "text2"):
        """A QIcon of the tinted SVG (cached per name + colour until the next `apply`); an empty QIcon when the name is unknown."""
        from PySide6.QtCore import QByteArray
        from PySide6.QtGui import QIcon, QImage, QPainter, QPixmap

        key = (name, colour)
        if key in self._icons:
            return self._icons[key]
        icon = QIcon()
        data = self.icon_svg(name, colour)
        if data:
            try:
                from PySide6.QtSvg import QSvgRenderer

                renderer = QSvgRenderer(QByteArray(data))
                for size in (16, 20, 24, 32, 48):
                    img = QImage(size, size, QImage.Format.Format_ARGB32_Premultiplied)
                    img.fill(0)
                    p = QPainter(img)
                    renderer.render(p)
                    p.end()
                    icon.addPixmap(QPixmap.fromImage(img))
            except ImportError:
                pix = QPixmap(self.icon(name))
                if not pix.isNull():
                    icon.addPixmap(pix)
        self._icons[key] = icon
        return icon


def repolish_all(app) -> int:
    """unpolish + polish + update every widget of every top-level window (after a stylesheet change). Returns how many widgets were touched."""
    from PySide6.QtWidgets import QWidget

    n = 0
    for top in app.topLevelWidgets():
        for w in [top, *top.findChildren(QWidget)]:
            try:
                style = w.style()
                style.unpolish(w)
                style.polish(w)
                w.update()
                n += 1
            except RuntimeError:
                continue
    return n


__all__ = [
    "ASSETS", "COMPAT", "MODES", "NAMES", "QT_EXTRA", "SETTINGS_KEYS", "TEMPLATE", "THEMES", "THEME_SUFFIX", "TOKENS", "Theme", "contrast_text", "darken",
    "gradient_middle", "lighten", "luminance", "mix", "parse_rgb", "qt_color", "qt_gradient", "qt_value", "render", "repolish_all", "system_is_light", "with_alpha",
]
