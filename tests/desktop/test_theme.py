"""Colours stay readable in both themes (WCAG AA), and the style sheet's pictures exist."""

import re
from pathlib import Path

import pytest

from claudia_desktop import theme

TEXT = [("text", b) for b in ("bg", "rail", "surface", "surface2", "field", "select")] + \
       [("muted", b) for b in ("bg", "rail", "surface", "surface2", "field")] + \
       [(t, b) for t in ("good", "warn", "bad", "accent") for b in ("surface", "bg", "surface2", "field")] + \
       [("on_fill", "fill"), ("on_fill", "fill_hover"), ("on_fill", "fill_press")]
SHAPES = [(t, b) for t in ("control", "focus") for b in ("bg", "surface", "field")] + \
         [(t, "surface") for t in ("good", "warn", "bad", "accent", "fill")]


@pytest.mark.parametrize("name", list(theme.THEMES))
def test_text_reads_at_4_5_to_1_and_shapes_at_3_to_1(name):
    c = theme.THEMES[name]
    low = [f"{f} on {b}: {theme.contrast(c[f], c[b]):.2f}" for f, b in TEXT if theme.contrast(c[f], c[b]) < 4.5]
    low += [f"{f} beside {b}: {theme.contrast(c[f], c[b]):.2f}" for f, b in SHAPES if theme.contrast(c[f], c[b]) < 3]
    if theme.contrast("#ffffff", c["danger_fill"]) < 4.5:
        low.append("white on danger_fill")
    assert not low, low


@pytest.mark.parametrize("name", list(theme.THEMES))
def test_every_picture_in_the_style_sheet_exists(qapp, name):
    theme.apply(qapp, name, 100, motion=False)
    files = re.findall(r'url\("(.+?)"\)', theme.sheet())
    assert files and all(Path(f).is_file() for f in files)


@pytest.mark.parametrize("name", ["contrast_dark", "contrast_light"])
def test_high_contrast_is_7_to_1_and_its_edges_are_easy_to_see(name):
    c = theme.THEMES[name]
    low = [f"{f} on {b}: {theme.contrast(c[f], c[b]):.2f}" for f, b in TEXT if theme.contrast(c[f], c[b]) < 7]
    low += [f"{f} beside {b}: {theme.contrast(c[f], c[b]):.2f}" for f, b in [*SHAPES, ("border", "bg"), ("border", "surface")] if theme.contrast(c[f], c[b]) < 4.5]
    if theme.contrast("#ffffff", c["danger_fill"]) < 7:
        low.append("white on danger_fill")
    assert not low, low


def test_the_computers_own_contrast_setting_is_followed(qapp, monkeypatch):
    plain = theme.system_theme(qapp)
    assert plain in ("dark", "light")
    monkeypatch.setattr(theme, "wants_contrast", lambda app: True)
    assert theme.system_theme(qapp) == f"contrast_{plain}"
    try:
        theme.apply(qapp, "system", 100, motion=False)
        assert theme.T.name.startswith("contrast") and "underline" in theme.sheet()
    finally:
        theme.apply(qapp, "dark", 100, motion=False)
    assert "underline" not in theme.sheet()


def test_choosing_it_in_settings_and_by_name(window):
    from .conftest import settle
    window.set_look(theme="contrast_light")
    settle()
    assert theme.T.name == "contrast_light" and window.pages["settings"].look.currentText() == "Light, high contrast"
    window.set_look(theme="dark")
    settle()
    assert theme.T.name == "dark"
