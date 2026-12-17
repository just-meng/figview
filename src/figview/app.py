"""figview: browse a folder of figures by keyboard, in the browser. The figure types are found from
the folder's layout, nested (sub-*/ses-*/<type>/) or flat (one folder per type).

Launch:
    figview                  # the figures in the current folder
    figview path/to/figures  # another folder
    figview path/to/figures --port 5011    # another port (default 5010), e.g. when 5010 is taken

An optional figview.toml in the folder gives the page title, the sections the figure types are
listed in, and a description per type (figview.config); without it every type is under Figures.

A folder can also be flat: one folder per figure type holding {sub}_{ses}.png or
{sub}_{ses}_{plane}.png (e.g. processed/2p/figures); plane then navigates like a cell. Per-cell
pictures beside it ({sub}_{ses}_{plane}_cell-NN.png) get their own Cell category after the session:
"all" (the plane's overview), then each cell.

Keys in the viewer: Left/Right pick the category, Up/Down step within it, Esc/Backspace go back.
The category right after the plot type is the FOV: the whole status bar, Up/Down stepping through
every FOV of the plot type (subject, session and plane at once); Right goes on into its fields.
"""


def main():
    import os
    import sys
    from pathlib import Path
    a = _cli()
    vis_root = Path(a.root).resolve()
    # served from the folder holding both the figures and their annex objects: Tornado refuses
    # symlinks that leave the served folder (403 on every annexed png)
    first = next(vis_root.rglob("*.png"), None)
    serve = os.path.commonpath([vis_root, first.resolve()]) if first else str(vis_root)
    # panel through this interpreter: an installed tool puts only `figview` on PATH, not `panel`
    os.execv(sys.executable, [
        sys.executable, "-m", "panel", "serve", __file__,
        "--port", str(a.port), "--show",
        "--static-dirs", f"vis={serve}",
        "--args", str(vis_root), serve,
    ])


import re
from dataclasses import dataclass
from pathlib import Path

import param
import panel as pn

from figview.config import load_config

pn.extension(sizing_mode="stretch_width")

# ---------------------------------------------------------------------------
# Configuration
# ---------------------------------------------------------------------------

def _cli(argv=None):
    """The command line: `figview [root] [--port N]`; the served app also gets the folder it is
    served from (main's --args)."""
    import argparse
    ap = argparse.ArgumentParser(description="Browse a folder of figures.")
    ap.add_argument("root", nargs="?", default=".", help="the figures' folder (default: the current one)")
    ap.add_argument("serve", nargs="?", help=argparse.SUPPRESS)
    ap.add_argument("--port", type=int, default=5010, help="the server's port (default: 5010)")
    return ap.parse_known_args(argv)[0]


# Evaluated at import, so the fallback keeps the no-argument `figview` working
_ARGS = _cli()
VIS_ROOT = Path(_ARGS.root).resolve()
SERVE_ROOT = Path(_ARGS.serve).resolve() if _ARGS.serve else VIS_ROOT
STATIC_PREFIX = "/".join(["/vis", *VIS_ROOT.relative_to(SERVE_ROOT).parts])


# ---------------------------------------------------------------------------
# Plot type discovery
# ---------------------------------------------------------------------------

@dataclass(frozen=True)
class PlotType:
    name: str
    label: str
    needs_cell: bool = False
    needs_trial: bool = False
    flat: bool = False  # top-level dir; files named {sub}_{drug} without extension
    per_cell: bool = False  # flat, with one picture per cell beside each plane's ({plane}_cell-NN)


def _to_label(name: str) -> str:
    return name.replace("_", " ")


# {sub}_{ses}[_{plane}[_cell-NN]]: a flat folder's overview per FOV, and per-cell pictures beside it
# (processed/2p figures/6_cells), shown in their own cell category after the drug
FLAT_NAME = re.compile(r"^(sub-[^_]+)_(ses-[^_]+)(?:_(plane\d+(?:_cell-\d+)?))?$")


def _flat_names(root: Path):
    """(subject, session, plane or None, folder) of every image in the flat folders."""
    for d in root.iterdir():
        if d.is_dir() and not d.name.startswith("sub-"):
            for f in d.iterdir():
                if _is_image(f) and (m := FLAT_NAME.match(f.stem)):
                    yield (*m.groups(), d.name)


def _is_image(f: Path) -> bool:
    return (f.is_file() or f.is_symlink()) and f.suffix.lower() == ".png"


def _discover_plot_types(root: Path) -> dict[str, PlotType]:
    """Scan vis root and infer plot types from directory structure and file names."""
    if not root.is_dir():
        return {}
    types: dict[str, PlotType] = {}

    # Per-subject/drug plot types: root/sub-*/ses-*/<plot_type>/
    seen: set[str] = set()
    for pt_dir in sorted(root.glob("sub-*/ses-*/*")):
        if not pt_dir.is_dir() or pt_dir.name in seen:
            continue
        seen.add(pt_dir.name)
        stems = [f.stem for f in pt_dir.glob("*.png")]
        types[pt_dir.name] = PlotType(
            name=pt_dir.name,
            label=_to_label(pt_dir.name),
            needs_cell=any(s.startswith("cell-") for s in stems),
            needs_trial=any("_trial-" in s or s.startswith("trial-") for s in stems),
        )

    # Flat plot types (fov-like): top-level dirs not starting with "sub-"
    for d in sorted(root.iterdir()):
        if d.is_dir() and not d.name.startswith("sub-") and d.name not in types:
            if any(_is_image(f) for f in d.iterdir()):
                names = [p for _, _, p, folder in _flat_names(root) if folder == d.name and p]
                types[d.name] = PlotType(d.name, _to_label(d.name), needs_cell=bool(names), flat=True,
                                         per_cell=any("_cell-" in p for p in names))

    return types


def _discover_subjects(root: Path) -> list[str]:
    return sorted({d.name for d in root.iterdir() if d.is_dir() and d.name.startswith("sub-")}
                  | {sub for sub, *_ in _flat_names(root)})


def _discover_drugs(root: Path, subject: str) -> list[str]:
    sub_dir = root / subject
    dirs = {d.name for d in sub_dir.iterdir() if d.is_dir() and d.name.startswith("ses-")} if sub_dir.is_dir() else set()
    return sorted(dirs | {ses for sub, ses, *_ in _flat_names(root) if sub == subject})


def _discover_trial_types(root: Path) -> list[str]:
    """Trial types from the file names: trial-{slug}.png and cell-{id}_trial-{slug}.png."""
    trials: set[str] = set()
    for f in root.glob("sub-*/ses-*/*/*.png"):
        stem = f.stem
        if stem.startswith("trial-"):
            trials.add(stem[len("trial-"):].replace("-", "_"))
        elif "_trial-" in stem and stem.startswith("cell-"):
            trials.add(stem[stem.index("_trial-") + 7:].replace("-", "_"))
    return sorted(trials)


def _cell_sort_key(name: str) -> tuple[int, int, str]:
    """Sort cell labels numerically (cell-2 < cell-10); ones without a number (cell-all) lead."""
    m = re.search(r"(\d+)", name)
    return (1, int(m.group(1)), name) if m else (0, 0, name)


def _discover_cells(root: Path, pt: PlotType, subject: str, drug: str) -> list[str]:
    if not pt.needs_cell:
        return []
    if pt.flat:                                        # planes (the per-cell pictures: _discover_cell_pictures)
        return sorted(p for s, d, p, folder in _flat_names(root)
                      if (s, d, folder) == (subject, drug, pt.name) and p and "_cell-" not in p)
    pt_dir = root / subject / drug / pt.name
    if not pt_dir.is_dir():
        return []
    if pt.needs_trial:
        cell_ids = {f.stem[:f.stem.index("_trial-")] for f in pt_dir.glob("cell-*_trial-*.png")}
        has_aggregate = any(
            f.stem.startswith("trial-") for f in pt_dir.glob("trial-*.png")
        )
        return (["(all)"] if has_aggregate else []) + sorted(cell_ids, key=_cell_sort_key)
    return sorted((f.stem for f in pt_dir.glob("*.png")), key=_cell_sort_key)


def _discover_cell_pictures(root: Path, pt: PlotType, subject: str, drug: str, plane: str) -> list[str]:
    """The cell category, after the drug: "all" (the plane's overview, every cell in its own colour),
    then the cell numbers of the plane's per-cell pictures."""
    if not (pt.flat and pt.per_cell and plane):
        return []
    cells = sorted(p.split("_cell-")[1] for s, d, p, folder in _flat_names(root)
                   if (s, d, folder) == (subject, drug, pt.name) and p and p.startswith(f"{plane}_cell-"))
    return ["all", *cells] if cells else []


def _discover_fovs(root: Path, pt: PlotType) -> list[tuple[str, str, str]]:
    """(subject, session, plane or "") of every figure of pt, in file-name order: what the FOV
    category steps through."""
    if pt.flat:
        return sorted((s, d, p or "") for s, d, p, folder in _flat_names(root)
                      if folder == pt.name and "_cell-" not in (p or ""))        # overviews, not cells
    return sorted((d.parent.name, d.name, "") for d in root.glob("sub-*/ses-*") if (d / pt.name).is_dir())


def _tt_slug(trial_type: str) -> str:
    """Trial type → filename slug (spaces and underscores → hyphens)."""
    return trial_type.replace(' ', '-').replace('_', '-')


def _url(root: Path, p: Path) -> str:
    """p's static URL, with its modification time as ?v=: a redrawn png gets a new URL, so the browser
    does not show its cached copy (it may reuse one for hours without asking)."""
    return f"{STATIC_PREFIX}/{p.relative_to(root)}?v={p.stat().st_mtime_ns}"


def _image_url(root: Path, pt: PlotType, subject: str, drug: str,
              cell: str, trial: str, cell_picture: str = "") -> str | None:
    if not subject or not drug:
        return None

    if pt.flat:                                        # cell = the plane; cell_picture = one cell of it
        if cell_picture and cell_picture != "all":
            cell = f"{cell}_cell-{cell_picture}"
        p = root / pt.name / (f"{subject}_{drug}_{cell}.png" if pt.needs_cell else f"{subject}_{drug}.png")
        return _url(root, p) if p.exists() else None

    base = root / subject / drug / pt.name

    if pt.needs_cell and pt.needs_trial:
        if cell and cell != "(all)":
            fname = f"{cell}_trial-{_tt_slug(trial)}.png"
        else:
            fname = f"trial-{_tt_slug(trial)}.png"
    elif pt.needs_cell:
        fname = f"{cell}.png" if cell else None
    elif pt.needs_trial:
        fname = f"trial-{_tt_slug(trial)}.png"
    else:
        # Single file per subject/drug (e.g. running_avg.png)
        fname = f"{pt.name}.png"

    if fname is None:
        return None
    p = base / fname
    return _url(root, p) if p.exists() else None


def _find_thumbnail(root: Path, pt: PlotType) -> str | None:
    """Return URL of the first available image for a plot type (landing gallery)."""
    if pt.flat:
        for f in sorted((root / pt.name).iterdir()):
            if _is_image(f):
                return _url(root, f)
        return None
    for pt_dir in sorted(root.glob(f"sub-*/ses-*/{pt.name}")):
        first = next(iter(sorted(pt_dir.glob("*.png"))), None)
        if first:
            return _url(root, first)
    return None


# ---------------------------------------------------------------------------
# Plot ordering and descriptions: the folder's figview.toml (figview.config)
# ---------------------------------------------------------------------------

TITLE, PLOT_SECTIONS, PLOT_DESCRIPTIONS = load_config(VIS_ROOT)
PLOT_ORDER = [name for _, names in PLOT_SECTIONS for name in names]


def _plot_order_key(name: str) -> int:
    try:
        return PLOT_ORDER.index(name)
    except ValueError:
        return len(PLOT_ORDER)


# ---------------------------------------------------------------------------
# Global discovery (run once at startup)
# ---------------------------------------------------------------------------

PLOT_TYPES = _discover_plot_types(VIS_ROOT)
PLOT_TYPE_NAMES = sorted(PLOT_TYPES, key=_plot_order_key)
if unlisted := [n for n in PLOT_TYPE_NAMES if n not in PLOT_ORDER]:    # e.g. a flat root's folders
    PLOT_SECTIONS = [*PLOT_SECTIONS, ("Figures", unlisted)]
TRIAL_TYPES = _discover_trial_types(VIS_ROOT)
ALL_SUBJECTS = _discover_subjects(VIS_ROOT)


# ---------------------------------------------------------------------------
# Keyboard listener
# ---------------------------------------------------------------------------

class KeyboardListener(pn.reactive.ReactiveHTML):
    key = param.String(default="")

    _template = '<div id="kb" style="width:0;height:0;overflow:hidden"></div>'
    _scripts = {
        "render": """
            document.addEventListener('keydown', function(e) {
                var k = e.key;
                if (['ArrowLeft','ArrowRight','ArrowUp','ArrowDown',
                     'Escape','Backspace'].indexOf(k) !== -1) {
                    e.preventDefault();
                    data.key = k + '|' + Date.now();
                }
            });
        """,
    }


kb_listener = KeyboardListener()


# ---------------------------------------------------------------------------
# Browser state
# ---------------------------------------------------------------------------

class BrowserState(param.Parameterized):
    screen = param.Selector(default="landing", objects=["landing", "viewer"])
    plot_type_name = param.String(default=PLOT_TYPE_NAMES[0] if PLOT_TYPE_NAMES else "")
    subject_idx = param.Integer(default=0)
    drug_idx = param.Integer(default=0)
    cell_idx = param.Integer(default=0)
    cell_picture_idx = param.Integer(default=0)
    trial_idx = param.Integer(default=0)
    active_nav = param.Integer(default=0)

    def __init__(self, **kw):
        super().__init__(**kw)
        self._subjects = ALL_SUBJECTS
        self._drugs: list[str] = []
        self._cells: list[str] = []
        # Last cell the user actually selected.  Kept separately from
        # ``_cells[cell_idx]`` so that stepping through a cell-less plot type
        # (heatmaps, fov, ...) does not erase which cell to return to.
        self._last_cell = ""
        self._cell_pictures: list[str] = []
        self._last_cell_picture = "all"
        self._rescan_drugs()

    @property
    def plot_type(self) -> PlotType | None:
        return PLOT_TYPES.get(self.plot_type_name)

    @property
    def subject(self) -> str:
        return self._subjects[self.subject_idx % len(self._subjects)] if self._subjects else ""

    @property
    def drug(self) -> str:
        return self._drugs[self.drug_idx % len(self._drugs)] if self._drugs else ""

    @property
    def cell(self) -> str:
        return self._cells[self.cell_idx % len(self._cells)] if self._cells else ""

    @property
    def cell_picture(self) -> str:
        return self._cell_pictures[self.cell_picture_idx % len(self._cell_pictures)] if self._cell_pictures else ""

    @property
    def trial_type(self) -> str:
        return TRIAL_TYPES[self.trial_idx % len(TRIAL_TYPES)] if TRIAL_TYPES else ""

    @property
    def nav_categories(self) -> list[str]:
        pt = self.plot_type
        # Order mirrors the status bar: subject → cell → drug → trial, i.e. from
        # the slowest-changing context (which mouse) to the comparison flipped
        # through most often (which drug for this cell).
        cats = ["plot_type", "fov", "subject"]
        if pt and pt.needs_cell:
            cats.append("cell")
        cats.append("drug")
        if pt and pt.per_cell:
            cats.append("cell_picture")
        if pt and pt.needs_trial:
            cats.append("trial")
        return cats

    @property
    def active_category(self) -> str:
        cats = self.nav_categories
        return cats[self.active_nav % len(cats)]

    def _rescan_drugs(self):
        prev = self.drug
        self._drugs = _discover_drugs(VIS_ROOT, self.subject)
        self.drug_idx = self._drugs.index(prev) if prev in self._drugs else 0
        self._rescan_cells()

    def _rescan_cells(self):
        # Keep looking at the same cell across drug / subject / plot-type changes
        # (that comparison is the whole point of flipping); fall back to the
        # first cell only when the current one has no figure in the new context.
        # ``_last_cell`` (the cell the user actually picked) wins over the
        # currently displayed one, which may itself be a fallback: after
        # visiting a subject that lacks cell-4 we still want cell-4 back on
        # return, not the substitute we were parked on.
        prev = self.cell  # must be read before ``_cells`` is replaced
        pt = self.plot_type
        self._cells = _discover_cells(VIS_ROOT, pt, self.subject, self.drug) if pt else []
        self.cell_idx = next(
            (self._cells.index(c) for c in (self._last_cell, prev) if c in self._cells),
            0,
        )
        self._rescan_cell_pictures()

    def _rescan_cell_pictures(self):
        # cell numbers are per session (process2p stage 04), so the same number on another drug
        # is not the same neuron: keep it if it exists, else the overview ("all")
        pt = self.plot_type
        self._cell_pictures = (_discover_cell_pictures(VIS_ROOT, pt, self.subject, self.drug, self.cell)
                               if pt else [])
        self.cell_picture_idx = (self._cell_pictures.index(self._last_cell_picture)
                                 if self._last_cell_picture in self._cell_pictures else 0)

    def _image_url(self) -> str | None:
        pt = self.plot_type
        if pt is None:
            return None
        return _image_url(VIS_ROOT, pt, self.subject, self.drug, self.cell, self.trial_type,
                          self.cell_picture)

    def nav_plot_type(self, delta: int):
        idx = (PLOT_TYPE_NAMES.index(self.plot_type_name) + delta) % len(PLOT_TYPE_NAMES)
        self.set_plot_type(PLOT_TYPE_NAMES[idx])
        self.param.trigger("plot_type_name")

    def set_plot_type(self, pt_name: str):
        # Switching plot type keeps the context fixed — same subject, drug, cell
        # and trial type — so the sidebar acts as "show me *this* plot of what
        # I'm currently looking at".  Only rescan the dependent lists (drugs
        # exist per subject, cells per plot type), which preserve their current
        # value by name and fall back to the first entry when it is absent here.
        self.plot_type_name = pt_name
        self._rescan_drugs()

    def nav_drug(self, delta: int):
        if self._drugs:
            self.drug_idx = (self.drug_idx + delta) % len(self._drugs)
            self._rescan_cells()
            self.param.trigger("drug_idx")

    def nav_subject(self, delta: int):
        if self._subjects:
            self.subject_idx = (self.subject_idx + delta) % len(self._subjects)
            self._rescan_drugs()
            self.param.trigger("subject_idx")

    def nav_cell(self, delta: int):
        if self._cells:
            self.cell_idx = (self.cell_idx + delta) % len(self._cells)
            self._last_cell = self.cell
            self._rescan_cell_pictures()
            self.param.trigger("cell_idx")

    def nav_cell_picture(self, delta: int):
        if self._cell_pictures:
            self.cell_picture_idx = (self.cell_picture_idx + delta) % len(self._cell_pictures)
            self._last_cell_picture = self.cell_picture
            self.param.trigger("cell_picture_idx")

    def nav_fov(self, delta: int):
        """The previous/next FOV of this plot type (subject, session and plane at once)."""
        pt = self.plot_type
        fovs = _discover_fovs(VIS_ROOT, pt) if pt else []
        if not fovs:
            return
        here = (self.subject, self.drug, self.cell if pt.flat and pt.needs_cell else "")
        i = fovs.index(here) + delta if here in fovs else 0
        sub, drug, plane = fovs[i % len(fovs)]
        self.subject_idx = self._subjects.index(sub)
        self._drugs = _discover_drugs(VIS_ROOT, sub)
        self.drug_idx = self._drugs.index(drug)
        if plane:
            self._last_cell = plane
        self._last_cell_picture = "all"                # a FOV is shown whole first
        self._rescan_cells()
        self.param.trigger("subject_idx")

    def nav_trial(self, delta: int):
        if TRIAL_TYPES:
            self.trial_idx = (self.trial_idx + delta) % len(TRIAL_TYPES)
            self.param.trigger("trial_idx")

    def enter_viewer(self, pt_name: str):
        self.plot_type_name = pt_name
        self.subject_idx = self.drug_idx = self.trial_idx = 0
        self.active_nav = 0
        self._rescan_drugs()
        self.screen = "viewer"

    def go_landing(self):
        self.screen = "landing"


state = BrowserState()


# ---------------------------------------------------------------------------
# Landing screen
# ---------------------------------------------------------------------------

class ClickableCard(pn.reactive.ReactiveHTML):
    plot_type_name = param.String()
    thumb_url = param.String(default="")
    label = param.String()
    description = param.String(default="")
    clicked = param.Integer(default=0)

    _template = """
    <div id="card" style="width:400px;border:1px solid #ddd;border-radius:8px;
         overflow:hidden;background:#fff;cursor:pointer;
         transition:box-shadow .15s;display:flex;flex-direction:column;">
      <div id="thumb" style="width:100%;height:260px;background:#eee;flex-shrink:0;
           display:flex;align-items:center;justify-content:center;color:#aaa;"></div>
      <div style="font-weight:600;font-size:18px;padding:12px 14px 6px;text-align:center;">${label}</div>
      <div style="font-size:13px;color:#555;padding:0 14px 14px;line-height:1.55;flex-grow:1;">${description}</div>
    </div>
    """
    _scripts = {
        "render": """
            if (data.thumb_url) {
                var img = document.createElement('img');
                img.src = data.thumb_url;
                img.style.cssText = 'width:100%;height:260px;object-fit:cover;';
                thumb.innerHTML = '';
                thumb.style.background = 'none';
                thumb.appendChild(img);
            } else {
                thumb.textContent = 'No preview';
            }
            card.addEventListener('click', () => { data.clicked += 1; });
        """,
    }


# ---------------------------------------------------------------------------
# Viewer screen widgets
# ---------------------------------------------------------------------------

_HIGHLIGHT = "background:#dbeafe;border-radius:4px;padding:2px 6px;"

back_btn = pn.widgets.Button(name="\u25c0 Back", width=80, button_type="light")
lbl_drug = pn.pane.HTML("", width=120)
lbl_subject = pn.pane.HTML("", width=140)
lbl_cell = pn.pane.HTML("", width=120)
lbl_cell_picture = pn.pane.HTML("", width=120)
lbl_trial = pn.pane.HTML("", width=120)
image_pane = pn.pane.HTML("", sizing_mode="stretch_both")

_btn_width = max((len(pt.label) for pt in PLOT_TYPES.values()), default=8) * 10 + 16
_pt_buttons: dict[str, pn.widgets.Button] = {
    name: pn.widgets.Button(name=PLOT_TYPES[name].label, width=_btn_width, button_type="light")
    for name in PLOT_TYPE_NAMES  # PLOT_TYPE_NAMES is already sorted by the sections' order
}

_SECTION_HEADER_STYLE = (
    "font-size:11px;font-weight:700;color:#666;text-transform:uppercase;"
    "letter-spacing:0.5px;padding:8px 6px 2px;"
)

def _build_sidebar_items():
    items = []
    for section_label, section_plots in PLOT_SECTIONS:
        section_buttons = [_pt_buttons[n] for n in section_plots if n in _pt_buttons]
        if not section_buttons:
            continue
        items.append(pn.pane.HTML(
            f'<div style="{_SECTION_HEADER_STYLE}">{section_label}</div>',
            width=_btn_width,
        ))
        items.extend(section_buttons)
    return items

_sidebar_col = pn.Column(
    *_build_sidebar_items(), width=_btn_width + 20, styles={"padding": "4px"}, margin=0
)
plot_sidebar = pn.Column(
    pn.Spacer(height=50),
    _sidebar_col,
    width=_btn_width + 20, margin=0,
    styles={"background": "white"},
)

_STATUS_STYLE = {"padding": "6px 12px", "background": "#f5f5f5", "border-bottom": "1px solid #ddd"}
status_bar = pn.Row(
    lbl_subject, lbl_cell, lbl_drug, lbl_cell_picture, lbl_trial,
    styles=_STATUS_STYLE,
    sizing_mode="stretch_width",
)
viewer_screen = pn.Row(
    plot_sidebar,
    pn.Column(
        status_bar,
        image_pane,
        pn.Row(pn.HSpacer(), back_btn, sizing_mode="stretch_width"),
        sizing_mode="stretch_both",
    ),
    sizing_mode="stretch_both",
)


# ---------------------------------------------------------------------------
# Callbacks
# ---------------------------------------------------------------------------

def _lbl(text: str, category: str, active: str) -> str:
    style = _HIGHLIGHT if active == category else ""
    return f'<b style="font-size:14px;{style}">{text}</b>'


def _update_viewer():
    pt = state.plot_type
    active = state.active_category

    for name, btn in _pt_buttons.items():
        btn.button_type = "primary" if name == state.plot_type_name else "light"
    _sidebar_col.styles = (
        {"background": "#dbeafe", "border-radius": "4px", "padding": "4px"}
        if active == "plot_type"
        else {"background": "white", "padding": "4px"}
    )

    status_bar.styles = {**_STATUS_STYLE, "background": "#dbeafe" if active == "fov" else "#f5f5f5"}

    lbl_drug.object = _lbl(f"Session: {state.drug.removeprefix('ses-') or '?'}", "drug", active)
    lbl_subject.object = _lbl(f"Subject: {state.subject.removeprefix('sub-') or '?'}", "subject", active)

    lbl_cell.visible = bool(pt and pt.needs_cell)
    if lbl_cell.visible:
        cell = "(all)" if state.cell == "(all)" else state.cell.removeprefix("cell-") or "—"
        lbl_cell.object = _lbl(f"{'Plane' if pt.flat else 'Cell'}: {cell}", "cell", active)

    lbl_cell_picture.visible = bool(pt and pt.per_cell)
    if lbl_cell_picture.visible:
        lbl_cell_picture.object = _lbl(f"Cell: {state.cell_picture or '—'}", "cell_picture", active)

    lbl_trial.visible = bool(pt and pt.needs_trial)
    if lbl_trial.visible:
        lbl_trial.object = _lbl(f"Trial: {state.trial_type}", "trial", active)

    url = state._image_url()
    image_pane.object = (
        f'<div style="overflow:auto;height:calc(100vh - 80px);">'
        f'<img src="{url}" style="display:block;"></div>'
        if url else
        '<div style="text-align:center;color:#888;margin-top:80px;font-size:18px;">'
        'No image found for this combination.</div>'
    )


def _refresh_screen(*_):
    if state.screen == "landing":
        landing_screen.visible = True
        viewer_screen.visible = False
    else:
        _update_viewer()
        landing_screen.visible = False
        viewer_screen.visible = True


def _enter_plot(pt_name: str):
    state.enter_viewer(pt_name)
    _refresh_screen()


def _on_pt_button(pt_name: str):
    if pt_name != state.plot_type_name:
        state.set_plot_type(pt_name)
    state.active_nav = 0
    _refresh_screen()


_NAV_DISPATCH = {
    "plot_type": "nav_plot_type",
    "fov": "nav_fov",
    "drug": "nav_drug",
    "subject": "nav_subject",
    "cell": "nav_cell",
    "cell_picture": "nav_cell_picture",
    "trial": "nav_trial",
}


def _on_key(event):
    if state.screen != "viewer" or not event.new:
        return
    key = event.new.split("|")[0]
    if key == "ArrowLeft":
        state.active_nav -= 1
        state.param.trigger("active_nav")
    elif key == "ArrowRight":
        state.active_nav += 1
        state.param.trigger("active_nav")
    elif key in ("ArrowUp", "ArrowDown"):
        delta = -1 if key == "ArrowUp" else 1
        method = _NAV_DISPATCH.get(state.active_category)
        if method:
            getattr(state, method)(delta)
    elif key in ("Escape", "Backspace"):
        state.go_landing()
    else:
        return
    _refresh_screen()


# Attach callbacks
for _name, _btn in _pt_buttons.items():
    _btn.on_click(lambda e, n=_name: _on_pt_button(n))
back_btn.on_click(lambda e: (state.go_landing(), _refresh_screen()))
kb_listener.param.watch(_on_key, "key")


# ---------------------------------------------------------------------------
# Build landing (after callbacks are defined)
# ---------------------------------------------------------------------------

def _build_landing() -> pn.Column:
    sections = []
    for section_label, section_plots in PLOT_SECTIONS:
        cards = []
        for pt_name in section_plots:
            pt = PLOT_TYPES.get(pt_name)
            if pt is None:
                continue
            card = ClickableCard(
                plot_type_name=pt_name,
                thumb_url=_find_thumbnail(VIS_ROOT, pt) or "",
                label=pt.label,
                description=PLOT_DESCRIPTIONS.get(pt_name, ""),
                width=400, sizing_mode="fixed", margin=(0, 0, 0, 0),
            )
            card.param.watch(lambda e, n=pt_name: _enter_plot(n), "clicked")
            cards.append(card)
        if not cards:
            continue
        sections.append(pn.pane.HTML(
            f'<h2 style="margin:0 0 8px;font-size:20px;color:#333;">{section_label}</h2>',
            sizing_mode="stretch_width",
        ))
        sections.append(pn.FlexBox(
            *cards, flex_wrap="wrap", gap="20px",
            align_content="flex-start", sizing_mode="stretch_width",
        ))
    return pn.Column(*sections, styles={"padding": "30px"})


landing_screen = _build_landing()
viewer_screen.visible = False


def _poll():
    """Redraw the viewer when the shown figure was redrawn (its URL carries the mtime), appeared or
    went away: a rerun shows without a key press."""
    if state.screen == "viewer" and (state._image_url() or "No image found") not in image_pane.object:
        _update_viewer()


if pn.state.served:   # not when `figview` (main) imports this module to start the server: no event loop yet
    pn.state.add_periodic_callback(_poll, period=2000)   # one stat per 2 s per open tab

# ---------------------------------------------------------------------------
# Serve
# ---------------------------------------------------------------------------

pn.template.FastListTemplate(
    title=TITLE,
    main=[pn.Column(landing_screen, viewer_screen, sizing_mode="stretch_both"), kb_listener],
    sidebar_width=0,
).servable()
