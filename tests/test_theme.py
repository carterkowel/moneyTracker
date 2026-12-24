"""The dark theme: the chart colors, the page's colors and the stylesheet agree, and stay readable."""
import re
from pathlib import Path

import pandas as pd

from components import theme
from core import db, plot_theme
from core.plot_theme import DARK, DARK_STEPS, NEEDS_COLOR, WANTS_COLOR, on_theme, paint

CSS = (Path(__file__).resolve().parents[1] / "src" / "assets" / "theme.css").read_text(encoding="utf-8")


def tokens(selector):
    [block] = re.findall(re.escape(selector) + r"\s*\{(.*?)\}", CSS, flags=re.S)
    return dict(re.findall(r"(--[\w-]+):\s*([^;]+);", block))


def contrast(a, b):
    def luminance(color):
        channels = [int(color[i:i + 2], 16) / 255 for i in (1, 3, 5)]
        r, g, b = [c / 12.92 if c <= 0.04045 else ((c + 0.055) / 1.055) ** 2.4 for c in channels]
        return 0.2126 * r + 0.7152 * g + 0.0722 * b
    hi, lo = sorted([luminance(a), luminance(b)], reverse=True)
    return (hi + 0.05) / (lo + 0.05)


def test_the_stylesheet_has_the_charts_dark_colors():
    dark = tokens(':root[data-bs-theme="dark"]')
    steps = {name: value for name, value in dark.items() if name.startswith("--mt-c-")}
    assert steps == {plot_theme.css_variable(light): step for light, step in DARK_STEPS.items()}
    assert (dark["--mt-surface"], dark["--mt-text"], dark["--mt-muted"]) == (DARK["surface"], DARK["text"], DARK["muted"])
    light = tokens(":root")
    assert (light["--mt-surface"], light["--mt-text"], light["--mt-muted"]) == \
        (plot_theme.SURFACE, plot_theme.TEXT, plot_theme.MUTED)


def test_dark_colors_are_readable():
    dark = tokens(':root[data-bs-theme="dark"]')
    for ink in ["--mt-text", "--mt-muted", "--mt-accent", "--mt-good", "--mt-bad", "--mt-warn"]:
        for ground in ["--mt-surface", "--mt-bg"]:
            assert contrast(dark[ink], dark[ground]) >= 4.5, (ink, ground)
    assert contrast(dark["--mt-on-accent"], dark["--mt-accent"]) >= 4.5
    assert contrast(dark["--mt-control-border"], dark["--mt-surface"]) >= 3
    # Every color a category can have, and needs and wants, stand out from the dark panels
    colors = [*db.CATEGORY_PALETTE.values(), db.OTHER_CATEGORY_COLOR, NEEDS_COLOR, WANTS_COLOR]
    for color in colors:
        assert contrast(on_theme(color, True), DARK["surface"]) >= 3, color


def test_paint():
    shopping = db.CATEGORY_PALETTE["Shopping"]
    assert paint(shopping) == "var(--mt-c-d4a017, #D4A017)"
    assert paint(shopping.lower()) == "var(--mt-c-d4a017, #d4a017)"
    groceries = db.CATEGORY_PALETTE["Groceries"]
    assert paint(groceries) == groceries, "the same in both themes"
    assert paint("#123456") == "#123456" and paint(None) is None
    assert on_theme(shopping, True) == "#C49307" and on_theme(shopping, False) == shopping
    assert on_theme(groceries, True) == groceries


def test_a_dark_chart():
    plot_theme.register()
    totals = pd.DataFrame({"Month": pd.to_datetime(["2026-01-01", "2026-01-01"]),
                           "Category": ["Groceries", "Shopping"], "Amount": [100.0, 50.0]})
    colors = {name: db.CATEGORY_PALETTE[name] for name in ["Groceries", "Shopping"]}
    fig = plot_theme.monthly_columns(totals, "Category", ["Groceries", "Shopping"], colors, dark=True)
    assert fig.layout.template.layout.paper_bgcolor == DARK["surface"]
    assert [bar.marker.color for bar in fig.data if bar.type == "bar"] == [colors["Groceries"], "#C49307"]
    assert fig.data[0].marker.line.color == DARK["surface"], "the gap between stacked parts"
    light = plot_theme.monthly_columns(totals, "Category", ["Groceries", "Shopping"], colors)
    assert light.layout.template.layout.paper_bgcolor == plot_theme.SURFACE
    assert plot_theme.empty_figure("Nothing", dark=True).layout.template.layout.paper_bgcolor == DARK["surface"]


def test_the_page_is_set_to_light_or_dark_before_it_draws(client):
    page = client.http.get("/").get_data(as_text=True)
    assert page.index(theme.HEAD_SCRIPT) < page.index('rel="stylesheet"'), "before the stylesheets"
    assert 'localStorage.getItem("mt-theme-choice")' in theme.HEAD_SCRIPT
    layout = client.http.get("/_dash-layout").get_data(as_text=True)
    assert all(f'"{item_id}"' in layout for item_id in theme.ITEMS)


def test_styles_and_icons_come_from_the_app_itself(client):
    """No page asks another site for its look: Bootstrap and its icons are served with the app."""
    page = client.http.get("/").get_data(as_text=True)
    sheets = [href.split("?")[0] for href in re.findall(r'<link[^>]*href="([^"]+\.css[^"]*)"', page)]
    assert sheets[:2] == ["/assets/vendor/bootstrap-5.3.6/bootstrap.min.css",
                          "/assets/vendor/bootstrap-icons-1.11.3/bootstrap-icons.min.css"]
    assert "/assets/theme.css" in sheets[2:], "the theme comes after Bootstrap, so it wins"
    assert not re.search(r'(href|src)="(https?:)?//', page), "nothing from another site"
    for path in sheets[:2] + ["/assets/vendor/bootstrap-icons-1.11.3/fonts/bootstrap-icons.woff2",
                              "/assets/vendor/bootstrap-icons-1.11.3/fonts/bootstrap-icons.woff"]:
        response = client.http.get(path)
        assert response.status_code == 200 and len(response.data) > 10_000, path
        response.close()
    layout = client.http.get("/_dash-layout").get_data(as_text=True)
    assert "fa-solid" not in layout and "fa-brands" not in layout, "no Font Awesome icons left"
    assert '"bi bi-github fs-5"' in layout

