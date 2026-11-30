"""vrcn_host.theme - the noir design of VRCN: the tokens of the dashboard (neglect/web_static/style.css `:root`, `tokens.py`) and the QSS built from them.

Rule (docs/Project/RULES.md "Website / dashboard design"): ONE design, black + crimson + bone-silver, serif headings. `tokens.TOKENS` mirrors the CSS
custom properties one to one; tests/vrcn/test_theme_tokens.py parses style.css and fails when the two drift.

`Theme` (the contract's protocol):
  tokens          name -> CSS value (TOKENS; `accent` / `bg` may be changed by the Appearance page: `set_accent`, `set_background`)
  color(name)     the token as Qt understands it: `#rrggbb`, `rgba(r, g, b, 0-255)`; a CSS gradient gives its middle stop colour
  qss(extra)      the host stylesheet (theme/noir.qss with `{token}` placeholders filled in) + what packages added with `add_qss` + `extra` rendered
  icon(name)      path of `assets/icons/<name>.svg` ("" when unknown); a path that exists is returned as it is

Placeholders: `{name}` is replaced when `name` is a token (CSS or Qt-only); every other brace stays, and `{{` / `}}` are collapsed to one brace so a
template written for `str.format` (the Qt-free FakeTheme of the tests) renders the same way."""

from __future__ import annotations

import math
import re
from pathlib import Path

from vrcn_host.theme.tokens import QT_TOKENS, TOKENS

ASSETS = Path(__file__).resolve().parent.parent / "assets"
TEMPLATE = Path(__file__).resolve().parent / "noir.qss"
# Qt-only values the QSS needs beyond tokens.py (which stays a 1:1 mirror of style.css)
QT_EXTRA: dict[str, str] = {"radius_card": "14px", "radius_pill": "999px", "serif_qt": "Palatino Linotype", "sans_qt": "Segoe UI", "font_size": "10pt", "nav_item_height": "34px"}
_PLACEHOLDER = re.compile(r"\{([A-Za-z_][A-Za-z0-9_]*)\}")
_RGBA = re.compile(r"rgba?\(\s*([\d.]+)\s*,\s*([\d.]+)\s*,\s*([\d.]+)\s*(?:,\s*([\d.]+%?)\s*)?\)")
_GRADIENT = re.compile(r"linear-gradient\(\s*([\d.]+)deg\s*,\s*(.*)\)\s*$", re.S)
_STOP = re.compile(r"(#[0-9a-fA-F]{3,8}|rgba?\([^)]*\))\s*([\d.]+)%")


def _alpha255(a: str | None) -> int:
    if a is None:
        return 255
    if a.endswith("%"):
        return max(0, min(255, round(float(a[:-1]) / 100 * 255)))
    v = float(a)
    return max(0, min(255, round(v * 255 if v <= 1 else v)))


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
    """Any token value as the QSS wants it (gradients become qlineargradient, the serif font list its first family, rgba alphas 0-255)."""
    if value.startswith("linear-gradient"):
        return qt_gradient(value)
    if name in ("serif", "sans"):
        first = value.split(",")[0].strip().strip('"').strip("'")
        return f'"{first}"'
    if name == "shadow":
        return "none"
    return qt_color(value)


def render(template: str, values: dict[str, str]) -> str:
    """Replace `{token}` placeholders; leave every other brace; collapse `{{` / `}}`."""
    def sub(m: re.Match) -> str:
        return values.get(m.group(1)) or m.group(0)

    out = _PLACEHOLDER.sub(sub, template.replace("{{", "\x00").replace("}}", "\x01"))
    return out.replace("\x00", "{").replace("\x01", "}")


class Theme:
    def __init__(self, template: str | None = None, assets: Path | None = None):
        self.tokens: dict[str, str] = dict(TOKENS)
        self.qt_tokens: dict[str, str] = {**QT_TOKENS, **QT_EXTRA}
        self.assets = Path(assets) if assets else ASSETS
        self._template = template if template is not None else (TEMPLATE.read_text("utf-8") if TEMPLATE.exists() else "")
        self._extra: list[str] = []

    # -- values
    def values(self) -> dict[str, str]:
        out = {name: qt_value(name, value) for name, value in self.tokens.items()}
        out.update({name: qt_value(name, value) for name, value in self.qt_tokens.items()})
        return out

    def color(self, name: str) -> str:
        value = self.tokens.get(name) or self.qt_tokens.get(name) or ""
        if value.startswith("linear-gradient"):
            return gradient_middle(value)
        return qt_color(value) if value else "#ff00ff"

    def set_accent(self, css_color: str) -> dict[str, str]:
        """The Appearance page: a new accent (hex). `accent2` follows as a lighter tint. Returns the token dict (for `Bus.theme_changed`)."""
        if css_color:
            self.tokens["accent"] = css_color
            self.tokens["accent2"] = lighten(css_color, 0.35)
        return dict(self.tokens)

    def set_background(self, css_color: str) -> dict[str, str]:
        if css_color:
            self.tokens["bg"] = css_color
        return dict(self.tokens)

    def reset(self) -> dict[str, str]:
        self.tokens = dict(TOKENS)
        return dict(self.tokens)

    # -- stylesheets
    def render(self, template: str) -> str:
        return render(template, self.values())

    def add_qss(self, text: str) -> None:
        if text and text not in self._extra:
            self._extra.append(text)

    def qss(self, extra: str = "") -> str:
        parts = [self.render(self._template), *(self.render(t) for t in self._extra)]
        if extra:
            parts.append(self.render(extra))
        return "\n".join(p for p in parts if p)

    # -- icons
    def icon(self, name: str) -> str:
        if not name:
            return ""
        p = Path(name)
        if p.suffix and p.exists():
            return str(p)
        cand = self.assets / "icons" / f"{name}.svg"
        return str(cand) if cand.exists() else ""


def lighten(hex_color: str, amount: float) -> str:
    """`#rrggbb` mixed towards white by `amount` (0..1); anything else is returned unchanged."""
    h = hex_color.strip().lstrip("#")
    if len(h) == 3:
        h = "".join(c * 2 for c in h)
    if len(h) != 6:
        return hex_color
    try:
        r, g, b = (int(h[i:i + 2], 16) for i in (0, 2, 4))
    except ValueError:
        return hex_color
    mix = lambda c: max(0, min(255, round(c + (255 - c) * amount)))  # noqa: E731
    return f"#{mix(r):02x}{mix(g):02x}{mix(b):02x}"


__all__ = ["ASSETS", "QT_EXTRA", "TEMPLATE", "TOKENS", "Theme", "gradient_middle", "lighten", "qt_color", "qt_gradient", "qt_value", "render"]
