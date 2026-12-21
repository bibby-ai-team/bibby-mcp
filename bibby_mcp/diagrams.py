"""Deterministic figure rendering: flow diagrams and simple charts.

The point of this module is that a figure comes back as a real rendered image,
not a description of one. Geometry is computed once and emitted twice: as SVG
(always) and as PNG (when Pillow is installed).
"""

from __future__ import annotations

import base64
import io
import math

from .core import ToolError

PALETTE = ["#1D4ED8", "#0F766E", "#B45309", "#7C3AED", "#BE123C", "#0369A1"]
INK = "#111827"
MUTED = "#6B7280"
STROKE = "#1F2937"
FILL = "#EFF6FF"
GRID = "#E5E7EB"

FONT_STACK = "'Helvetica Neue', Helvetica, Arial, sans-serif"


def _text_width(text: str, size: int) -> float:
    return len(str(text)) * size * 0.56


def _svg(draw_ops: list, width: int, height: int, background: str = "#FFFFFF") -> str:
    parts = [
        f'<svg xmlns="http://www.w3.org/2000/svg" width="{width}" height="{height}" '
        f'viewBox="0 0 {width} {height}" font-family="{FONT_STACK}">',
        f'<rect width="{width}" height="{height}" fill="{background}"/>',
        "<defs><marker id=\"arrow\" viewBox=\"0 0 10 10\" refX=\"9\" refY=\"5\" markerWidth=\"7\" "
        "markerHeight=\"7\" orient=\"auto-start-reverse\"><path d=\"M 0 0 L 10 5 L 0 10 z\" "
        f'fill="{STROKE}"/></marker></defs>',
    ]
    for op in draw_ops:
        kind = op[0]
        if kind == "rect":
            _, x, y, w, h, fill, stroke, rx = op
            parts.append(
                f'<rect x="{x:.1f}" y="{y:.1f}" width="{w:.1f}" height="{h:.1f}" rx="{rx}" '
                f'fill="{fill}" stroke="{stroke}" stroke-width="1.4"/>'
            )
        elif kind == "line":
            _, x1, y1, x2, y2, color, wd, arrow, dash = op
            dash_attr = f' stroke-dasharray="{dash}"' if dash else ""
            marker = ' marker-end="url(#arrow)"' if arrow else ""
            parts.append(
                f'<line x1="{x1:.1f}" y1="{y1:.1f}" x2="{x2:.1f}" y2="{y2:.1f}" stroke="{color}" '
                f'stroke-width="{wd}"{dash_attr}{marker}/>'
            )
        elif kind == "text":
            _, x, y, text, size, anchor, color, weight = op
            parts.append(
                f'<text x="{x:.1f}" y="{y:.1f}" font-size="{size}" fill="{color}" text-anchor="{anchor}" '
                f'font-weight="{weight}">{_esc(text)}</text>'
            )
        elif kind == "circle":
            _, cx, cy, r, fill, stroke = op
            parts.append(f'<circle cx="{cx:.1f}" cy="{cy:.1f}" r="{r:.1f}" fill="{fill}" stroke="{stroke}" stroke-width="1.4"/>')
        elif kind == "polygon":
            _, points, fill = op
            pts = " ".join(f"{x:.1f},{y:.1f}" for x, y in points)
            parts.append(f'<polygon points="{pts}" fill="{fill}"/>')
    parts.append("</svg>")
    return "\n".join(parts)


def _esc(text: str) -> str:
    return (
        str(text)
        .replace("&", "&amp;")
        .replace("<", "&lt;")
        .replace(">", "&gt;")
        .replace('"', "&quot;")
    )


def _png(draw_ops: list, width: int, height: int, scale: int = 2, background: str = "#FFFFFF"):
    try:
        from PIL import Image, ImageDraw, ImageFont
    except Exception:  # noqa: BLE001
        return None
    img = Image.new("RGB", (width * scale, height * scale), background)
    d = ImageDraw.Draw(img)

    def font(size: int, weight: str = "normal"):
        candidates = [
            "/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf" if weight == "bold" else "/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf",
            "/Library/Fonts/Arial Bold.ttf" if weight == "bold" else "/Library/Fonts/Arial.ttf",
        ]
        for path in candidates:
            try:
                return ImageFont.truetype(path, int(size * scale))
            except Exception:  # noqa: BLE001
                continue
        return ImageFont.load_default()

    for op in draw_ops:
        kind = op[0]
        if kind == "rect":
            _, x, y, w, h, fill, stroke, rx = op
            d.rounded_rectangle(
                [x * scale, y * scale, (x + w) * scale, (y + h) * scale],
                radius=rx * scale,
                fill=fill,
                outline=stroke,
                width=max(1, int(1.4 * scale)),
            )
        elif kind == "line":
            _, x1, y1, x2, y2, color, wd, arrow, dash = op
            d.line([x1 * scale, y1 * scale, x2 * scale, y2 * scale], fill=color, width=max(1, int(wd * scale)))
            if arrow:
                angle = math.atan2(y2 - y1, x2 - x1)
                size = 7.0
                p1 = (x2, y2)
                p2 = (x2 - size * math.cos(angle - 0.4), y2 - size * math.sin(angle - 0.4))
                p3 = (x2 - size * math.cos(angle + 0.4), y2 - size * math.sin(angle + 0.4))
                d.polygon([(px * scale, py * scale) for px, py in (p1, p2, p3)], fill=STROKE)
        elif kind == "text":
            _, x, y, text, size, anchor, color, weight = op
            f = font(size, weight)
            anchor_map = {"middle": "mm", "start": "lm", "end": "rm"}
            d.text((x * scale, (y - size * 0.35) * scale), str(text), font=f, fill=color, anchor=anchor_map.get(anchor, "lm"))
        elif kind == "circle":
            _, cx, cy, r, fill, stroke = op
            d.ellipse(
                [(cx - r) * scale, (cy - r) * scale, (cx + r) * scale, (cy + r) * scale],
                fill=fill,
                outline=stroke,
                width=max(1, int(1.4 * scale)),
            )
        elif kind == "polygon":
            _, points, fill = op
            d.polygon([(x * scale, y * scale) for x, y in points], fill=fill)
    buf = io.BytesIO()
    img.save(buf, format="PNG", optimize=True)
    return buf.getvalue()


# --------------------------------------------------------------------------- #
# flow diagrams
# --------------------------------------------------------------------------- #

def _layers(nodes: list[dict], edges: list[dict]) -> dict[str, int]:
    ids = [n["id"] for n in nodes]
    incoming = {i: [] for i in ids}
    for edge in edges:
        if edge.get("from") in incoming and edge.get("to") in incoming:
            incoming[edge["to"]].append(edge["from"])
    level: dict[str, int] = {}

    def visit(node: str, seen: tuple = ()) -> int:
        if node in level:
            return level[node]
        if node in seen:
            return 0
        if not incoming.get(node):
            level[node] = 0
            return 0
        value = 1 + max(visit(parent, seen + (node,)) for parent in incoming[node])
        level[node] = value
        return value

    for node in ids:
        visit(node)
    return level


def render_flow(spec: dict) -> tuple[list, int, int]:
    nodes = spec.get("nodes") or []
    edges = spec.get("edges") or []
    if not nodes:
        raise ToolError("A flow diagram needs nodes: [{\"id\": \"a\", \"label\": \"Input\"}].")
    direction = (spec.get("direction") or "TB").upper()
    title = spec.get("title") or ""

    by_id = {}
    for idx, node in enumerate(nodes):
        nid = str(node.get("id") or f"n{idx + 1}")
        by_id[nid] = {
            "id": nid,
            "label": str(node.get("label") or nid),
            "shape": str(node.get("shape") or "box").lower(),
            "group": str(node.get("group") or ""),
        }
    clean_edges = []
    for edge in edges:
        src, dst = str(edge.get("from") or ""), str(edge.get("to") or "")
        if src in by_id and dst in by_id:
            clean_edges.append({"from": src, "to": dst, "label": str(edge.get("label") or ""), "dashed": bool(edge.get("dashed"))})

    level = _layers(list(by_id.values()), clean_edges)
    order: dict[int, list[str]] = {}
    for nid in by_id:
        order.setdefault(level.get(nid, 0), []).append(nid)

    max_label = max(len(n["label"]) for n in by_id.values())
    node_w = max(140, min(320, 9 * max_label + 28))
    node_h = 52
    gap_main = 78
    gap_cross = 34
    margin = 28
    title_h = 44 if title else 0

    pos: dict[str, tuple[float, float]] = {}
    for lvl, ids in order.items():
        for idx, nid in enumerate(ids):
            if direction == "LR":
                x = margin + lvl * (node_w + gap_main)
                y = margin + title_h + idx * (node_h + gap_cross)
            else:
                x = margin + idx * (node_w + gap_cross)
                y = margin + title_h + lvl * (node_h + gap_main)
            pos[nid] = (x, y)

    width = int(max(x for x, _ in pos.values()) + node_w + margin)
    height = int(max(y for _, y in pos.values()) + node_h + margin)
    width = max(width, 320)
    height = max(height, 200)

    ops: list = []
    if title:
        ops.append(("text", width / 2, 24, title, 17, "middle", INK, "bold"))

    for nid, node in by_id.items():
        x, y = pos[nid]
        shape = node["shape"]
        if shape in ("diamond", "decision"):
            cx, cy = x + node_w / 2, y + node_h / 2
            ops.append(("polygon", [(cx, y - 6), (x + node_w + 12, cy), (cx, y + node_h + 6), (x - 12, cy)], FILL))
            ops.append(("line", cx, y - 6, x + node_w + 12, cy, STROKE, 1.4, False, None))
            ops.append(("line", x + node_w + 12, cy, cx, y + node_h + 6, STROKE, 1.4, False, None))
            ops.append(("line", cx, y + node_h + 6, x - 12, cy, STROKE, 1.4, False, None))
            ops.append(("line", x - 12, cy, cx, y - 6, STROKE, 1.4, False, None))
        elif shape in ("circle", "start", "end"):
            ops.append(("circle", x + node_w / 2, y + node_h / 2, node_h / 2 + 4, FILL, STROKE))
        else:
            ops.append(("rect", x, y, node_w, node_h, FILL, STROKE, 10))
        label = node["label"]
        size = 13
        if _text_width(label, size) > node_w - 16:
            while size > 9 and _text_width(label, size) > node_w - 16:
                size -= 1
        ops.append(("text", x + node_w / 2, y + node_h / 2, label, size, "middle", INK, "normal"))

    for edge in clean_edges:
        sx, sy = pos[edge["from"]]
        tx, ty = pos[edge["to"]]
        if direction == "LR":
            x1, y1 = sx + node_w, sy + node_h / 2
            x2, y2 = tx, ty + node_h / 2
        else:
            x1, y1 = sx + node_w / 2, sy + node_h
            x2, y2 = tx + node_w / 2, ty
        ops.append(("line", x1, y1, x2, y2, STROKE, 1.5, True, "6 4" if edge["dashed"] else None))
        if edge["label"]:
            ops.append(("text", (x1 + x2) / 2 + 8, (y1 + y2) / 2, edge["label"], 11, "start", MUTED, "normal"))
    return ops, width, height


# --------------------------------------------------------------------------- #
# charts
# --------------------------------------------------------------------------- #

def render_chart(spec: dict) -> tuple[list, int, int]:
    labels = [str(x) for x in (spec.get("labels") or [])]
    series = spec.get("series") or []
    if not labels or not series:
        raise ToolError("A chart needs labels and series: {\"labels\": [...], \"series\": [{\"name\": \"Ours\", \"values\": [...]}]}.")
    chart = str(spec.get("type") or "bar").lower()
    title = spec.get("title") or ""
    y_label = spec.get("y_label") or ""

    values = [float(v) for s in series for v in (s.get("values") or []) if isinstance(v, (int, float)) or str(v).replace(".", "", 1).replace("-", "", 1).isdigit()]
    if not values:
        raise ToolError("Series values must be numbers.")
    vmax = max(values)
    vmin = min(0.0, min(values))
    span = (vmax - vmin) or 1.0

    plot_w, plot_h = 620, 340
    left, right, top, bottom = 64, 28, 40 if title else 24, 64
    width = left + plot_w + right
    height = top + plot_h + bottom
    base_y = top + plot_h

    def ypos(value: float) -> float:
        return base_y - (value - vmin) / span * plot_h

    ops: list = []
    if title:
        ops.append(("text", width / 2, 24, title, 17, "middle", INK, "bold"))

    steps = 4
    for i in range(steps + 1):
        value = vmin + span * i / steps
        y = ypos(value)
        ops.append(("line", left, y, left + plot_w, y, GRID, 1, False, None))
        ops.append(("text", left - 10, y, f"{value:.3g}", 11, "end", MUTED, "normal"))
    ops.append(("line", left, base_y, left + plot_w, base_y, STROKE, 1.4, False, None))
    ops.append(("line", left, top, left, base_y, STROKE, 1.4, False, None))
    if y_label:
        ops.append(("text", left, top - 28, y_label, 11, "start", MUTED, "normal"))

    n = len(labels)
    slot = plot_w / max(1, n)
    if chart == "line":
        for si, s in enumerate(series):
            color = PALETTE[si % len(PALETTE)]
            points = []
            for i, raw in enumerate(s.get("values") or []):
                if i >= n:
                    break
                x = left + slot * (i + 0.5)
                points.append((x, ypos(float(raw))))
            for (x1, y1), (x2, y2) in zip(points, points[1:]):
                ops.append(("line", x1, y1, x2, y2, color, 2.4, False, None))
            for x, y in points:
                ops.append(("circle", x, y, 4.5, color, color))
    else:
        group_w = slot * 0.72
        bar_w = group_w / max(1, len(series))
        for si, s in enumerate(series):
            color = PALETTE[si % len(PALETTE)]
            for i, raw in enumerate(s.get("values") or []):
                if i >= n:
                    break
                value = float(raw)
                x = left + slot * i + (slot - group_w) / 2 + si * bar_w
                y = ypos(value)
                ops.append(("rect", x, min(y, base_y), bar_w - 4, abs(base_y - y), color, color, 2))
                ops.append(("text", x + (bar_w - 4) / 2, y - 12, f"{value:g}", 10, "middle", INK, "normal"))

    for i, label in enumerate(labels):
        x = left + slot * (i + 0.5)
        ops.append(("text", x, base_y + 20, label, 11, "middle", INK, "normal"))

    legend_y = height - 24
    lx = left
    for si, s in enumerate(series):
        color = PALETTE[si % len(PALETTE)]
        ops.append(("rect", lx, legend_y - 8, 12, 12, color, color, 2))
        ops.append(("text", lx + 18, legend_y - 2, str(s.get("name") or f"series {si + 1}"), 11, "start", INK, "normal"))
        lx += 26 + _text_width(str(s.get("name") or ""), 11) + 18
    return ops, width, height


def render(spec: dict) -> dict:
    if not isinstance(spec, dict):
        raise ToolError("Give a diagram spec object.")
    kind = str(spec.get("type") or "flow").lower()
    if kind in ("flow", "flowchart", "architecture", "diagram"):
        ops, width, height = render_flow(spec)
    elif kind in ("bar", "line", "chart"):
        ops, width, height = render_chart(spec)
    else:
        raise ToolError("type must be 'flow', 'bar' or 'line'.")

    svg = _svg(ops, width, height)
    png = _png(ops, width, height)
    out = {
        "type": kind,
        "width": width,
        "height": height,
        "svg": svg,
        "png_base64": base64.b64encode(png).decode("ascii") if png else None,
        "latex_snippet": (
            "\\begin{figure}[htbp]\n\\centering\n"
            "\\includegraphics[width=\\linewidth]{figure.pdf}\n"
            "\\caption{...}\n\\label{fig:...}\n\\end{figure}"
        ),
        "labels": {"figure": {"kind": "computed", "detail": "geometry built from your spec and rasterised now"}},
        "caveats": [
            "The figure is drawn from the spec you supplied; it does not invent data or labels.",
            "Export the SVG to PDF for LaTeX, or use the PNG as-is.",
        ]
        + ([] if png else ["Pillow is not installed on this server, so only SVG came back; pip install pillow for PNG."]),
    }
    return out
