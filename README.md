# figview

Browse a folder of figures by keyboard, in the browser. figview finds the figure types from the folder's layout, so a pipeline only has to write its pictures with BIDS-like names:

- **nested:** `sub-*/ses-*/<type>/*.png`, e.g. `sub-01/ses-LSD/heatmaps/trial-all.png`, with optional `cell-NN` and `trial-<name>` in the file name
- **flat:** one folder per type, `<type>/{sub}_{ses}.png` or `<type>/{sub}_{ses}_{plane}.png`, and per-cell pictures beside a plane's as `{sub}_{ses}_{plane}_cell-NN.png`

A landing page shows one card per figure type; in the viewer, Left/Right pick a category (figure type, FOV, subject, cell, session, trial type), Up/Down step within it, Esc/Backspace go back. A figure redrawn on disk shows up without a reload.

## Install and run

```
uv tool install figview
figview                         # the figures in the current folder
figview path/to/figures         # another folder
figview path/to/figures --port 5011
```

## figview.toml

Optional, in the figures' folder: the page title, the sections the figure types are listed in, and a description per type. Types not listed come last, under Figures; without the file all of them do, and the title is the folder's name.

```toml
title = "L5b analysis"

[[section]]
name = "Overview"
figures = ["fov", "rois"]

[descriptions]
fov = "Enhanced mean fluorescence image of the field of view."
```

## Development

```
uv run pytest
```
