"""The optional figview.toml in the figures' folder: the page title, the sections the figure types
are listed in, and a description per figure type. Without it every type is listed under Figures."""
import tomllib
from pathlib import Path

CONFIG = "figview.toml"


def load_config(root):
    """(title, sections [(name, [figure types])], descriptions {figure type: text}) of root."""
    path = Path(root) / CONFIG
    cfg = tomllib.loads(path.read_text()) if path.is_file() else {}
    title = cfg.get("title") or Path(root).resolve().name
    sections = [(s["name"], list(s.get("figures", []))) for s in cfg.get("section", [])]
    return title, sections, dict(cfg.get("descriptions", {}))
