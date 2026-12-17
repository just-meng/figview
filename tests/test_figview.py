"""figview: the folder's figview.toml, and what the app finds in a folder with and without it."""
import json
import subprocess
import sys

import pytest

from figview.config import load_config

pytestmark = pytest.mark.requires_review   # AI-written; awaiting review

TOML = '''title = "My figures"
[[section]]
name = "Overview"
figures = ["fov"]
[descriptions]
fov = "The mean image."
'''


@pytest.mark.parametrize("text, expected", [
    (None, ("{root}", [], {})),                                                  # no file: folder name, no sections
    (TOML, ("My figures", [("Overview", ["fov"])], {"fov": "The mean image."})),
    ('[[section]]\nname = "A"\n', ("{root}", [("A", [])], {})),                  # no title: the folder's name
])
def test_load_config(tmp_path, text, expected):
    root = tmp_path / "figs"
    root.mkdir()
    if text is not None:
        (root / "figview.toml").write_text(text)
    title, sections, descriptions = expected
    assert load_config(root) == (title.replace("{root}", "figs"), sections, descriptions)


@pytest.mark.parametrize("toml, sections", [
    (None, [["Figures", ["fov", "heatmaps"]]]),                                  # every type under Figures
    (TOML, [["Overview", ["fov"]], ["Figures", ["heatmaps"]]]),                  # listed first, the rest after
])
def test_the_app_finds_flat_and_nested_figure_types(tmp_path, toml, sections):
    """A flat type (fov/{sub}_{ses}.png) and a nested one (sub-*/ses-*/heatmaps/), in the sections of
    figview.toml, the unlisted ones under Figures; the app imports without a server."""
    (tmp_path / "fov").mkdir()
    (tmp_path / "fov" / "sub-X_ses-Y.png").write_bytes(b"png")
    (tmp_path / "sub-X" / "ses-Y" / "heatmaps").mkdir(parents=True)
    (tmp_path / "sub-X" / "ses-Y" / "heatmaps" / "trial-all.png").write_bytes(b"png")
    if toml:
        (tmp_path / "figview.toml").write_text(toml)
    code = ("import json, sys; sys.argv = ['figview', sys.argv[1]]; import figview.app as a; "
            "print(json.dumps([a.PLOT_TYPE_NAMES, a.PLOT_SECTIONS, a.ALL_SUBJECTS]))")
    out = subprocess.run([sys.executable, "-c", code, str(tmp_path)], capture_output=True, text=True, check=True)
    names, got, subjects = json.loads(out.stdout.strip().splitlines()[-1])
    assert sorted(names) == ["fov", "heatmaps"] and subjects == ["sub-X"]
    assert [[n, sorted(f)] for n, f in got] == sections                       # the order inside a section is not pinned
