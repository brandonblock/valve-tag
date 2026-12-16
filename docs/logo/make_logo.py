"""Generate the valve-tag logos.

Usage: python make_logo.py OUTPUT_DIR

The mark is Valve Oil's spool-with-a-valve (their favicon geometry) with
the wired reader's USB-A plug hanging off a short cable, so the hybrid
reads as "the filament tag reader for the Valve Oil printer". The
wordmark is SVG text in Poppins/sans-serif bold; outlining it like the
old LaneTag lockup needs the font file, which this generator does not
ship. No LaneTag artwork is embedded: the previous lockup was derived
from LaneTag's logo and went with the rename. Needs nothing beyond the
standard library (writes three SVGs: valvetag-logo.svg,
valvetag-logo-dark.svg, valvetag-mark.svg).
"""
import os
import sys

OUT = sys.argv[1] if len(sys.argv) > 1 else "."

INK = "#1b2632"
SLATE_D = "#243241"
SLATE_L = "#3b4b5c"
GREY = "#c8d0d8"
WHITE = "#ffffff"
DARK_TEXT = "#eef2f6"
# Valve Oil's palette: amber spool flange and drips, red valve handle.
AMBER = "#F2B05A"
AMBER_D = "#E39A3E"
RED = "#C84A5A"
RED_D = "#A93C4B"
BADGE = "#0D1117"


def f(v):
    s = "%.2f" % v
    s = s.rstrip("0").rstrip(".")
    return "0" if s == "-0" else s


def valve_spool(stroke, body_fill):
    """The Valve Oil spool with its valve handle; stroke is the outline
    color against the background, body_fill the spool barrel."""
    x, y, w, h = 50, 150, 200, 190
    o = ['<g id="spool">']
    o.append('<rect x="%s" y="%s" width="%s" height="%s" fill="%s" stroke="%s" stroke-width="5"/>'
             % (f(x), f(y), f(w), f(h), body_fill, stroke))
    o.append('<ellipse cx="150" cy="340" rx="100" ry="32" fill="%s" stroke="%s" stroke-width="5"/>'
             % (body_fill, stroke))
    # flange grooves
    o.append('<path d="M50,190 Q150,220 250,190" stroke="%s" stroke-width="7" fill="none" opacity="0.9"/>'
             % AMBER)
    o.append('<path d="M50,300 Q150,330 250,300" stroke="%s" stroke-width="7" fill="none" opacity="0.9"/>'
             % AMBER)
    o.append('<ellipse cx="150" cy="150" rx="100" ry="32" fill="%s" stroke="%s" stroke-width="6"/>'
             % (AMBER, stroke))
    o.append('<ellipse cx="150" cy="150" rx="34" ry="11" fill="%s"/>' % AMBER_D)
    # valve stem and handle (Valve Oil's mark)
    o.append('<rect x="136" y="70" width="28" height="82" fill="%s" stroke="%s" stroke-width="5"/>'
             % (body_fill, stroke))
    o.append('<rect x="88" y="34" width="124" height="38" fill="%s"/>' % RED_D)
    o.append('<ellipse cx="150" cy="72" rx="62" ry="19" fill="%s"/>' % RED_D)
    o.append('<ellipse cx="150" cy="34" rx="62" ry="19" fill="%s" stroke="%s" stroke-width="5"/>'
             % (RED, stroke))
    # the drip that marks the oil
    o.append('<path d="M150,392 C164,412 180,428 180,444 A30,28 0 0 1 120,444 C120,428 136,412 150,392 Z" '
             'fill="%s" stroke="%s" stroke-width="5"/>' % (AMBER, stroke))
    o.append("</g>")
    return "\n".join(o)


def usb_plug(ax, ay, deg=8):
    """USB-A plug hanging from the cable end (ax, ay)."""
    bw, bh = 50, 62
    sw, sh = 40, 46
    x, y = ax - bw / 2, ay - 4
    cx, ty = ax, y + 12
    o = ['<g id="usb-plug" transform="rotate(%s %s %s)">' % (deg, f(ax), f(ay))]
    o.append('<rect x="%s" y="%s" width="18" height="16" rx="5" fill="%s" stroke="%s" stroke-width="3"/>'
             % (f(ax - 9), f(y - 10), SLATE_D, INK))
    o.append('<rect x="%s" y="%s" width="%d" height="%d" rx="10" fill="%s" stroke="%s" stroke-width="3"/>'
             % (f(x), f(y), bw, bh, SLATE_D, INK))
    o.append('<g id="usb-symbol" fill="none" stroke="%s" stroke-width="3.2" stroke-linecap="round" '
             'stroke-linejoin="round">' % GREY)
    o.append('<path d="M%s %sV%s"/>' % (f(cx), f(ty + 34), f(ty + 4)))
    o.append('<path d="M%s %sL%s %sV%s"/>' % (f(cx), f(ty + 27), f(cx - 11), f(ty + 18), f(ty + 12)))
    o.append('<path d="M%s %sL%s %sV%s"/>' % (f(cx), f(ty + 22), f(cx + 11), f(ty + 14), f(ty + 9)))
    o.append("</g>")
    o.append('<path d="M%s %sL%s %sL%s %sZ" fill="%s"/>'
             % (f(cx - 5), f(ty + 6), f(cx), f(ty - 2), f(cx + 5), f(ty + 6), GREY))
    o.append('<circle cx="%s" cy="%s" r="3.4" fill="%s"/>' % (f(cx - 11), f(ty + 11), GREY))
    o.append('<rect x="%s" y="%s" width="6.8" height="6.8" fill="%s"/>' % (f(cx + 7.6), f(ty + 5.6), GREY))
    o.append('<circle cx="%s" cy="%s" r="3.6" fill="%s"/>' % (f(cx), f(ty + 36), GREY))
    sx, sy = ax - sw / 2, y + bh - 3
    o.append('<rect x="%s" y="%s" width="%d" height="%d" rx="3" fill="%s" stroke="%s" stroke-width="3"/>'
             % (f(sx), f(sy), sw, sh, GREY, INK))
    o.append('<rect x="%s" y="%s" width="9" height="7" rx="1" fill="%s"/>' % (f(sx + 7), f(sy + 8), INK))
    o.append('<rect x="%s" y="%s" width="9" height="7" rx="1" fill="%s"/>' % (f(sx + sw - 16), f(sy + 8), INK))
    o.append('<rect x="%s" y="%s" width="%d" height="16" rx="2" fill="%s" stroke="%s" stroke-width="2"/>'
             % (f(sx + 5), f(sy + 22), sw - 10, WHITE, INK))
    o.append("</g>")
    return "\n".join(o)


def cable(stroke):
    """A short cable from the spool's barrel to the plug anchor."""
    return ('<path id="cable" d="M240,300 C292,318 306,344 322,374" fill="none" '
            'stroke="%s" stroke-width="10" stroke-linecap="round"/>' % stroke)


def mark_badge():
    """The square badge: Valve Oil's rounded dark tile, spool with valve,
    and the reader's USB plug."""
    return "\n".join(
        [
            '<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 470 520">',
            "<title>valve-tag</title>",
            '<rect x="0" y="0" width="470" height="470" rx="96" fill="%s"/>' % BADGE,
            cable(GREY),
            usb_plug(322, 374),
            valve_spool("#eef2f6", "#F0F0F0"),
            "</svg>",
        ]
    )


def lockup(text_fill, stroke, body_fill, badge=None):
    """Wide lockup: the spool mark and the wordmark."""
    parts = [
        '<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 1180 470" width="1180" height="470">',
        "<title>valve-tag</title>",
    ]
    if badge:
        parts.append(badge)
    parts.append(cable(stroke))
    parts.append(usb_plug(322, 374))
    parts.append(valve_spool(stroke, body_fill))
    parts.append(
        '<text id="wordmark" x="420" y="290" font-family="Poppins, \'Segoe UI\', \'DejaVu Sans\', sans-serif" '
        'font-size="150" font-weight="700" letter-spacing="-3" fill="%s">valve-tag</text>' % text_fill
    )
    parts.append("</svg>")
    return "\n".join(parts)


os.makedirs(OUT, exist_ok=True)
open(os.path.join(OUT, "valvetag-logo.svg"), "w", encoding="utf-8").write(
    lockup(SLATE_D, INK, "#F0F0F0")
)
open(os.path.join(OUT, "valvetag-logo-dark.svg"), "w", encoding="utf-8").write(
    lockup(DARK_TEXT, DARK_TEXT, SLATE_D)
)
open(os.path.join(OUT, "valvetag-mark.svg"), "w", encoding="utf-8").write(mark_badge())
print("wrote valvetag-logo.svg, valvetag-logo-dark.svg, valvetag-mark.svg to " + OUT)
