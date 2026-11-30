"""vrcn_host.theme.tokens - the design tokens, copied from neglect/web_static/style.css `:root` (keys without the leading `--`, values verbatim).

Keep this in step with style.css: tests/vrcn/test_theme_tokens.py reads the `:root` block and compares every key that exists in both. A token the host
needs beyond the CSS (a Qt-only value) goes into QT_TOKENS, never into TOKENS. Gradients (`glass`, `glass2`) are CSS values: the QSS builder of workstream A
translates them (`qlineargradient`), `color()` returns a plain colour for them."""

TOKENS: dict[str, str] = {
    "bg": "#050304",
    "text": "#f7efe6",
    "muted": "#b3a59a",
    "red": "#d0121f",
    "red2": "#ff4452",
    "crimson": "#7d0a15",
    "wine": "#2b060b",
    "gold": "#c4bcb4",
    "goldbright": "#f0eae2",
    "golddim": "rgba(196, 188, 180, .28)",
    "glass": "linear-gradient(155deg, rgba(120, 10, 24, .42) 0%, rgba(34, 8, 12, .8) 42%, rgba(9, 5, 6, .92) 100%)",
    "glass2": "linear-gradient(155deg, rgba(150, 14, 30, .5) 0%, rgba(48, 9, 15, .85) 100%)",
    "card2": "rgba(255, 255, 255, .06)",
    "line": "rgba(255, 255, 255, .07)",
    "accent": "#d0121f",
    "accent2": "#ff6a75",
    "green": "#4ade9d",
    "greenbg": "rgba(30, 140, 90, .18)",
    "redbg": "rgba(208, 18, 31, .2)",
    "amber": "#f5b942",
    "amberbg": "rgba(245, 185, 66, .14)",
    "blue": "#7db4ff",
    "radius": "20px",
    "shadow": "0 14px 40px rgba(0, 0, 0, .55)",
    "serif": '"Palatino Linotype", Palatino, "Book Antiqua", "Iowan Old Style", Georgia, serif',
}

# Qt-only additions (not in style.css): the UI font and the sizes QSS needs as numbers.
QT_TOKENS: dict[str, str] = {
    "sans": "Segoe UI, Inter, Arial, sans-serif",
    "radius_small": "10px",
    "nav_width": "220px",
    "right_width": "300px",
}

__all__ = ["QT_TOKENS", "TOKENS"]
