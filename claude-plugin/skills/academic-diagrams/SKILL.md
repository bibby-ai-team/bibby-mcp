---
name: academic-diagrams
description: Draw a real figure with Bibby instead of describing one, as a flow or architecture diagram or a bar or line chart. Use when the user asks for a diagram, a schematic, a pipeline figure, a system architecture figure, a chart of their results, or a figure for a paper or slide.
---

# Figures that exist

A description of a figure is not a figure. `render_diagram` returns an image you can hand over.

## Pick the shape

- Pipeline, method, architecture, workflow, decision flow: `type: "flow"`.
- Numbers by category, one or more series: `type: "bar"`.
- Change over an ordered axis: `type: "line"`.

## Build the spec from what the user said

Flow:

```json
{"type": "flow", "title": "Method overview", "direction": "TB",
 "nodes": [{"id": "in", "label": "Input paper", "shape": "rounded"},
           {"id": "p", "label": "Parse LaTeX", "shape": "box"},
           {"id": "q", "label": "Quality ok?", "shape": "diamond"},
           {"id": "out", "label": "Report", "shape": "rounded"}],
 "edges": [{"from": "in", "to": "p"},
           {"from": "p", "to": "q"},
           {"from": "q", "to": "out", "label": "yes"}]}
```

Chart:

```json
{"type": "bar", "title": "Compile failures by cause", "y_label": "papers",
 "labels": ["engine", "source", "font"],
 "series": [{"name": "papers", "values": [58, 38, 5]}]}
```

Keep labels short enough to fit a box; the renderer shrinks text but does not wrap it. Use `direction: "LR"` for wide pipelines and `"TB"` for tall ones.

## After rendering

1. Give the user the image. Do not re-describe it in words.
2. Offer the LaTeX snippet the tool returned, and say to export the SVG to PDF for `\includegraphics`.
3. If the user wants a caption, write one from the spec, not from imagination: name the parts that are actually in the figure.

## Hard rules

- Never invent nodes, values or labels the user did not give. If something is missing, ask or leave it out.
- Never claim the figure is publication-ready; it is a clean schematic, and the journal's figure rules still apply. `venue_requirements` has the real widths and DPI when a token is set.
- If the tool returns SVG only, say Pillow is missing on the server rather than pretending a PNG exists.
