"""QC figures for the cleaning skill: missing-rate per field + action distribution.

Produces real rendered PNGs (Pillow). If Pillow is unavailable, falls back to
stdlib SVG so a preview still exists. Deterministic: no timestamps, no randomness.
"""
import os


def _palette(i):
    # Okabe-Ito colour-blind-safe
    colors = ["#E69F00", "#56B4E9", "#009E73", "#F0E442", "#0072B2", "#D55E00", "#CC79A7"]
    return colors[i % len(colors)]


def _bars(items, title, value_fmt="%.2f", max_val=None, color_by_index=True):
    """Render a horizontal bar chart. items = [(label, value), ...] -> (svg, png ok)."""
    n = max(len(items), 1)
    W, H = 760, 90 + 42 * n
    left, right, top = 210, 80, 64
    plot_w = W - left - right
    mx = max_val if max_val is not None else max([v for _, v in items] + [1e-9])
    mx = mx if mx > 0 else 1.0
    svg = ['<svg xmlns="http://www.w3.org/2000/svg" width="%d" height="%d" viewBox="0 0 %d %d">'
           % (W, H, W, H),
           '<rect width="100%%" height="100%%" fill="#FFFFFF"/>',
           '<text x="%d" y="34" font-family="Arial,Helvetica,sans-serif" font-size="15" '
           'font-weight="bold" fill="#111111" text-anchor="middle">%s</text>' % (W // 2, _esc(title))]
    try:
        from PIL import Image, ImageDraw, ImageFont
        img = Image.new("RGB", (W * 2, H * 2), "white")
        d = ImageDraw.Draw(img)
        def font(sz):
            try:
                return ImageFont.truetype("DejaVuSans.ttf", sz)
            except Exception:  # noqa: BLE001
                try:
                    return ImageFont.load_default(size=sz)
                except Exception:  # noqa: BLE001
                    return ImageFont.load_default()
        f_title, f_lab, f_val = font(30), font(20), font(19)
        d.text((W, 44), title, fill="#111111", font=f_title, anchor="ma")
    except Exception:  # noqa: BLE001
        img = None
        d = None

    for i, (label, val) in enumerate(items):
        y = top + i * 42
        color = _palette(i) if color_by_index else "#0072B2"
        bw = (float(val) / mx) * plot_w if mx else 0
        bw = max(bw, 0.0)
        svg.append('<text x="%d" y="%d" font-family="Arial,Helvetica,sans-serif" font-size="13" '
                   'fill="#222222" text-anchor="end">%s</text>'
                   % (left - 12, y + 16, _esc(str(label))))
        svg.append('<rect x="%d" y="%d" width="%.2f" height="22" fill="%s"/>' % (left, y, bw, color))
        svg.append('<text x="%.2f" y="%d" font-family="Arial,Helvetica,sans-serif" font-size="12" '
                   'fill="#333333">%s</text>' % (left + bw + 8, y + 16, value_fmt % val))
        svg.append('<line x1="%d" y1="%d" x2="%d" y2="%d" stroke="#EEEEEE" stroke-width="1"/>'
                   % (left, y + 24, W - right + 40, y + 24))
        if d:
            d.text((left * 2 - 24, (y + 16) * 2), str(label), fill="#222222", font=f_lab, anchor="ra")
            d.rectangle([left * 2, y * 2, (left + bw) * 2, (y + 22) * 2], fill=color)
            d.text(((left + bw) * 2 + 16, (y + 16) * 2), value_fmt % val, fill="#333333", font=f_val)
            d.line([left * 2, (y + 24) * 2, (W - right + 40) * 2, (y + 24) * 2], fill="#EEEEEE", width=1)
    svg.append("</svg>")
    return "".join(svg), (img, d)


def _esc(s):
    return str(s).replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;")


def emit_qc_figures(out_dir, records, data_quality):
    """Write fig_missing_rate.png/.svg and fig_actions.png/.svg. Returns figure descriptors."""
    fig_dir = os.path.join(out_dir, "figures")
    os.makedirs(fig_dir, exist_ok=True)
    made = []

    fields = data_quality.get("fields", {})
    items = [(name, float(f.get("missing_rate") or 0.0) * 100.0) for name, f in sorted(fields.items())]
    if items:
        svg, pil = _bars(items, "Missing rate by field (%)", value_fmt="%.2f%%", max_val=100.0)
        made.append(_write(fig_dir, "fig_missing_rate", svg, pil))

    totals = data_quality.get("totals", {})
    action_items = [
        ("retained (keep)", float(totals.get("kept") or 0)),
        ("missing (excluded)", float(totals.get("missing") or 0)),
        ("conversions", float(totals.get("conversions") or 0)),
        ("ratio conflicts", float(totals.get("ratio_conflicts") or 0)),
        ("cells total", float(totals.get("cells") or 0)),
    ]
    if any(v for _, v in action_items):
        svg, pil = _bars(action_items, "QC action / state counts (cells)", value_fmt="%d", color_by_index=True)
        made.append(_write(fig_dir, "fig_actions", svg, pil))
    return made


def _write(fig_dir, name, svg, pil):
    svg_path = os.path.join(fig_dir, name + ".svg")
    with open(svg_path, "w", encoding="utf-8") as fh:
        fh.write(svg)
    png_path = os.path.join(fig_dir, name + ".png")
    png_ok = False
    img, _d = pil
    if img is not None:
        try:
            img.save(png_path, format="PNG")
            png_ok = True
        except Exception:  # noqa: BLE001
            png_ok = False
    return {"file": os.path.relpath(svg_path, os.path.dirname(fig_dir)).replace("\\", "/"),
            "png": (os.path.relpath(png_path, os.path.dirname(fig_dir)).replace("\\", "/") if png_ok else None),
            "kind": "qc_bar", "name": name}