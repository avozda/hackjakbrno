# /// script
# requires-python = ">=3.12"
# dependencies = ["resvg-py>=0.5"]
# ///
"""Porcík, the porce. mascot: the white plate from the FNUSA tray, which is also the dot of the wordmark.

One definition of the shapes, every output generated from it:

    uv run docs/maskot/make_maskot.py

- docs/maskot/porcik-<mood>[-dark].svg, porcik-dot.svg, porcik-icon.svg, nahled.html (preview sheet)
- mobile/src/mascotSvg.ts   (SVG templates for src/Mascot.tsx; generated, do not edit by hand)
- mobile/assets/*.png       (app icon, Android adaptive icon layers, favicon)
- wristband/porcik-dot.svg  (wordmark dot on the wristband page)

The pitch deck (docs/pitch) links the SVG files in docs/maskot directly.

Colours follow the tokens in mobile/global.css (accent, warning, border, background); slate is the
colour of the FNUSA tray. The dark background is a guess: the app is light-only for now.
"""

from __future__ import annotations

import json
import math
from pathlib import Path

import resvg_py

HERE = Path(__file__).parent
MOBILE = HERE.parent.parent / "mobile"

Theme = dict[str, str]

LIGHT: Theme = {
    "bg": "#fbf9f9", "surface": "#ffffff", "border": "#eee4e6", "text": "#2a1c20", "muted": "#7a6a6e",
    "red": "#e00034", "on_red": "#ffffff", "track": "#f6d5dc", "warn": "#e08a2e",
    "ink": "#2a1c20", "slate": "#64768a", "plate": "#ffffff", "rim": "#eee4e6",
}
DARK: Theme = {
    "bg": "#151012", "surface": "#1f181a", "border": "#33282b", "text": "#f4eef0", "muted": "#a8999d",
    "red": "#ff4d6d", "on_red": "#1a0007", "track": "#4a2530", "warn": "#f0a14d",
    "ink": "#2a1c20", "slate": "#a3b3c4", "plate": "#fbf9f9", "rim": "#e6d9dc",
}
# The colours the mascot itself uses (the rest of a theme is only for the preview sheet).
MASCOT_KEYS = ("red", "warn", "track", "ink", "slate", "plate", "rim")
# Placeholders the app fills in at runtime, so the mascot follows the theme.
SLOTS: Theme = {k: "{" + k + "}" for k in MASCOT_KEYS}

CX, CY, R = 140, 126, 88  # the plate; the whole figure sits in a 280 × 280 viewBox
CIRC = 2 * math.pi * R

# mood -> (Czech label, where the app uses it, eaten fraction shown on the rim, rim colour)
MOODS: dict[str, tuple[str, str, float, str]] = {
    "default": ("Základní", "úvod, prázdné stavy", 1.0, "red"),
    "happy": ("Snědeno", "odesláno, porce snědená", 1.0, "red"),
    "worried": ("Málo snědeno", "upozornění na nízký příjem", 0.0, "warn"),
    "photo": ("Fotí", "výzva k focení tácu", 1.0, "red"),
    "thinking": ("Přemýšlí", "čekání na odhad", 0.65, "red"),
}


def plate(t: Theme, frac: float = 1.0, color: str = "red") -> str:
    """White plate; the rim shows how much of the portion was eaten (clockwise from 12 o'clock).

    mascotSvg.ts repeats this in TypeScript (the fraction is a runtime value there); keep both in step.
    """
    out = f'<circle cx="{CX}" cy="{CY}" r="{R}" fill="{t["plate"]}" stroke="{t["track"]}" stroke-width="13"/>'
    if frac >= 1:
        out += f'<circle cx="{CX}" cy="{CY}" r="{R}" fill="none" stroke="{t[color]}" stroke-width="13"/>'
    elif frac > 0:
        out += (
            f'<circle cx="{CX}" cy="{CY}" r="{R}" fill="none" stroke="{t[color]}" stroke-width="13" '
            f'stroke-linecap="round" stroke-dasharray="{frac * CIRC:.1f} {CIRC:.1f}" '
            f'transform="rotate(-90 {CX} {CY})"/>'
        )
    return out + f'<circle cx="{CX}" cy="{CY}" r="60" fill="none" stroke="{t["rim"]}" stroke-width="3"/>'


def line(color: str, d: str, width: float) -> str:
    return f'<path d="{d}" fill="none" stroke="{color}" stroke-width="{width}" stroke-linecap="round" stroke-linejoin="round"/>'


def eye_open(t: Theme, x: float, y: float) -> str:
    return (
        f'<ellipse cx="{x}" cy="{y}" rx="7.5" ry="9.5" fill="{t["ink"]}"/>'
        f'<circle cx="{x - 2.5}" cy="{y - 3.5}" r="2.8" fill="{t["plate"]}"/>'
    )


def eye_arc(t: Theme, x: float, y: float) -> str:
    return line(t["ink"], f"M{x - 9} {y + 3} Q{x} {y - 9} {x + 9} {y + 3}", 5.5)


def face(t: Theme, mood: str) -> str:
    ink = t["ink"]
    cheeks = "".join(f'<ellipse cx="{x}" cy="138" rx="10" ry="6.5" fill="{t["red"]}" opacity=".26"/>' for x in (104, 176))
    if mood == "happy":
        eyes = eye_arc(t, 118, 116) + eye_arc(t, 162, 116)
        mouth = f'<path d="M122 138 Q140 166 158 138Z" fill="{ink}" stroke="{ink}" stroke-width="4" stroke-linejoin="round"/>'
        mouth += f'<ellipse cx="140" cy="148" rx="6" ry="3.5" fill="{t["red"]}"/>'
    elif mood == "worried":
        eyes = eye_open(t, 118, 118) + eye_open(t, 162, 118)
        eyes += line(ink, "M106 102 L125 96", 4.5) + line(ink, "M155 96 L174 102", 4.5)
        mouth = line(ink, "M127 149 Q140 139 153 149", 5.5)
    elif mood == "photo":
        eyes = eye_open(t, 118, 116) + eye_arc(t, 162, 116)
        mouth = line(ink, "M124 140 Q140 156 156 140", 5.5)
    elif mood == "thinking":
        eyes = eye_open(t, 122, 112) + eye_open(t, 166, 112)
        mouth = line(ink, "M131 146 Q140 142 150 147", 5.5)
    else:
        eyes = eye_open(t, 118, 116) + eye_open(t, 162, 116)
        mouth = line(ink, "M124 140 Q140 156 156 140", 5.5)
    return cheeks + eyes + mouth


def hand(t: Theme, x: float, y: float) -> str:
    return f'<circle cx="{x}" cy="{y}" r="8.5" fill="{t["slate"]}"/>'


def star(color: str, x: float, y: float, s: float) -> str:
    return f'<path d="M{x} {y - s} Q{x} {y} {x + s} {y} Q{x} {y} {x} {y + s} Q{x} {y} {x - s} {y} Q{x} {y} {x} {y - s}Z" fill="{color}"/>'


def spoon(t: Theme) -> str:
    return (
        line(t["slate"], "M252 128 L252 86", 6)
        + f'<ellipse cx="252" cy="66" rx="12" ry="17" fill="{t["plate"]}" stroke="{t["slate"]}" stroke-width="5"/>'
    )


def tag(t: Theme) -> str:
    """The paper diet tag every tray carries."""
    return (
        '<g transform="translate(197 190) rotate(-14)">'
        f'<rect x="-21" y="-15" width="42" height="30" rx="5" fill="{t["plate"]}" stroke="{t["slate"]}" stroke-width="4"/>'
        + line(t["slate"], "M-11 -4 H3", 3)
        + line(t["slate"], "M-11 5 H11", 3)
        + f'<circle cx="11" cy="-4" r="2.6" fill="{t["red"]}"/></g>'
    )


def figure(mood: str, t: Theme) -> tuple[str, str]:
    """What is drawn behind the plate and what in front of it."""
    s = t["slate"]
    wave_left = line(s, "M58 150 Q34 150 26 122", 10) + hand(t, 26, 120)
    arms_down = line(s, "M58 158 Q40 172 40 194", 10) + hand(t, 40, 196)
    arms_down += line(s, "M222 158 Q240 172 240 194", 10) + hand(t, 240, 196)
    if mood == "happy":
        behind = line(s, "M60 142 Q36 134 30 106", 10) + hand(t, 30, 104)
        behind += line(s, "M220 142 Q244 134 250 106", 10) + hand(t, 250, 104)
        front = star(t["red"], 44, 52, 13) + star(t["red"], 240, 56, 10) + star(t["red"], 258, 34, 6)
    elif mood == "worried":
        behind = arms_down
        front = f'<path d="M232 40 Q243 56 232 61 Q221 56 232 40Z" fill="{s}" opacity=".75"/>'
    elif mood == "photo":
        behind = wave_left + line(s, "M222 150 Q244 150 247 130", 10)
        front = (
            f'<rect x="231" y="82" width="32" height="50" rx="7" fill="{t["plate"]}" stroke="{s}" stroke-width="5"/>'
            f'<circle cx="247" cy="98" r="5" fill="{s}"/>' + hand(t, 247, 130) + star(t["red"], 226, 62, 11)
        )
    elif mood == "thinking":
        behind = arms_down
        front = "".join(f'<circle cx="{x}" cy="{y}" r="{r}" fill="{s}"/>' for x, y, r in ((236, 62, 4), (251, 48, 5.5), (267, 31, 7)))
    else:
        behind = wave_left + line(s, "M222 150 Q246 150 252 128", 10)
        front = spoon(t) + hand(t, 252, 126)
    legs = line(s, "M118 206 L116 246", 10) + line(s, "M162 206 L164 246", 10)
    # the nurses' white clogs
    feet = "".join(f'<ellipse cx="{x}" cy="251" rx="16" ry="9" fill="{t["plate"]}" stroke="{s}" stroke-width="5"/>' for x in (108, 172))
    shadow = f'<ellipse cx="140" cy="266" rx="74" ry="6" fill="{s}" opacity=".16"/>'
    return shadow + legs + feet + behind, face(t, mood) + tag(t) + front


SVG_OPEN = '<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 280 280">'
DOT_OPEN = '<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 64 64">'


def mascot(mood: str, t: Theme) -> str:
    _, _, frac, color = MOODS[mood]
    behind, front = figure(mood, t)
    return SVG_OPEN + behind + plate(t, frac, color) + front + "</svg>"


def dot(t: Theme) -> str:
    """Smallest form (16–32 px): the dot of the wordmark."""
    return (
        DOT_OPEN
        + f'<circle cx="32" cy="32" r="24" fill="{t["plate"]}" stroke="{t["red"]}" stroke-width="8"/>'
        f'<ellipse cx="25" cy="30" rx="2.8" ry="3.6" fill="{t["ink"]}"/><ellipse cx="39" cy="30" rx="2.8" ry="3.6" fill="{t["ink"]}"/>'
        + line(t["ink"], "M25.5 38 Q32 44 38.5 38", 2.8)
        + "</svg>"
    )


def icon_plate(background: str | None, scale: float = 3.3) -> str:
    """The plate with the face on a 1024 canvas. At 3.3 it is 60 % wide: inside Android's safe zone."""
    t = LIGHT
    bg = f'<rect width="1024" height="1024" fill="{background}"/>' if background else ""
    return (
        '<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 1024 1024">'
        + bg
        + f'<g transform="translate({512 - CX * scale:.1f} {512 - CY * scale:.1f}) scale({scale})">'
        f'<circle cx="{CX}" cy="{CY}" r="94" fill="{t["plate"]}"/>'
        f'<circle cx="{CX}" cy="{CY}" r="64" fill="none" stroke="{t["rim"]}" stroke-width="3"/>'
        + face(t, "default")
        + "</g></svg>"
    )


def icon_monochrome() -> str:
    """Android themed icon: one colour, the system tints it. The dot form, inside the safe zone."""
    c = "#ffffff"
    return (
        '<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 1024 1024"><g transform="translate(192 192) scale(10)">'
        f'<circle cx="32" cy="32" r="24" fill="none" stroke="{c}" stroke-width="7"/>'
        f'<ellipse cx="25" cy="30" rx="2.8" ry="3.6" fill="{c}"/><ellipse cx="39" cy="30" rx="2.8" ry="3.6" fill="{c}"/>'
        + line(c, "M25.5 38 Q32 44 38.5 38", 2.8)
        + "</g></svg>"
    )


# ---- app: templates for mobile/src/Mascot.tsx -------------------------------------------------


def mascot_ts() -> str:
    parts = {mood: figure(mood, SLOTS) for mood in MOODS}
    rings = {mood: {"fraction": frac, "color": color} for mood, (_, _, frac, color) in MOODS.items()}
    moods_type = " | ".join(f"'{m}'" for m in MOODS)
    colors_type = "; ".join(f"{k}: string" for k in MASCOT_KEYS)

    def js(value: object) -> str:
        return json.dumps(value, ensure_ascii=False, indent=2)

    def pick(t: Theme) -> Theme:
        return {k: t[k] for k in MASCOT_KEYS}

    return f"""// Generated by docs/maskot/make_maskot.py - do not edit by hand, change the script and re-run it.
// Porcík, the porce. mascot, as SVG markup for react-native-svg's SvgXml (see Mascot.tsx).

export type MascotMood = {moods_type};
export type MascotColors = {{ {colors_type} }};

export const MASCOT_LIGHT: MascotColors = {js(pick(LIGHT))};
export const MASCOT_DARK: MascotColors = {js(pick(DARK))};

// What the rim shows when no real fraction is given.
const RINGS: Record<MascotMood, {{ fraction: number; color: 'red' | 'warn' }}> = {js(rings)};

// [behind the plate, in front of it]; {{name}} is a colour from MascotColors.
const PARTS: Record<MascotMood, [string, string]> = {js(parts)};

const DOT = {js(dot(SLOTS).removeprefix(DOT_OPEN).removesuffix("</svg>"))};

const CX = {CX};
const CY = {CY};
const R = {R};
const CIRC = 2 * Math.PI * R;

const fill = (template: string, c: MascotColors) => template.replace(/\\{{(\\w+)\\}}/g, (_, key: keyof MascotColors) => c[key]);

// The plate; its rim shows the eaten fraction (0-1), clockwise from 12 o'clock.
function plate(c: MascotColors, fraction: number, color: string): string {{
  let out = `<circle cx="${{CX}}" cy="${{CY}}" r="${{R}}" fill="${{c.plate}}" stroke="${{c.track}}" stroke-width="13"/>`;
  if (fraction >= 1) {{
    out += `<circle cx="${{CX}}" cy="${{CY}}" r="${{R}}" fill="none" stroke="${{color}}" stroke-width="13"/>`;
  }} else if (fraction > 0) {{
    out +=
      `<circle cx="${{CX}}" cy="${{CY}}" r="${{R}}" fill="none" stroke="${{color}}" stroke-width="13" ` +
      `stroke-linecap="round" stroke-dasharray="${{(fraction * CIRC).toFixed(1)}} ${{CIRC.toFixed(1)}}" ` +
      `transform="rotate(-90 ${{CX}} ${{CY}})"/>`;
  }}
  return out + `<circle cx="${{CX}}" cy="${{CY}}" r="60" fill="none" stroke="${{c.rim}}" stroke-width="3"/>`;
}}

// Whole figure, viewBox 280 x 280. `fraction` (eaten, 0-1) replaces the mood's own rim.
export function mascotSvg(mood: MascotMood, c: MascotColors, fraction?: number): string {{
  const ring = RINGS[mood];
  const [behind, front] = PARTS[mood];
  return `{SVG_OPEN}${{fill(behind, c)}}${{plate(c, fraction ?? ring.fraction, c[ring.color])}}${{fill(front, c)}}</svg>`;
}}

// The same figure split for animating the rim natively (Mascot.tsx): `back` is everything up to
// the plate with its empty track, `front` the face and hands on top; the coloured arc goes between
// them, drawn from PLATE. `ring` is what the rim shows without a real fraction.
export const PLATE = {{ cx: CX, cy: CY, r: R, width: 13, circ: CIRC }};

export function mascotLayers(mood: MascotMood, c: MascotColors): {{ back: string; front: string; ring: {{ fraction: number; color: string }} }} {{
  const ring = RINGS[mood];
  const [behind, front] = PARTS[mood];
  return {{
    back: `{SVG_OPEN}${{fill(behind, c)}}${{plate(c, 0, '')}}</svg>`,
    front: `{SVG_OPEN}${{fill(front, c)}}</svg>`,
    ring: {{ fraction: ring.fraction, color: c[ring.color] }},
  }};
}}

// Smallest form (16-32 px): the dot of the wordmark, viewBox 64 x 64.
export function dotSvg(c: MascotColors): string {{
  return `{DOT_OPEN}${{fill(DOT, c)}}</svg>`;
}}
"""


# ---- preview sheet ----------------------------------------------------------------------------


def screen(t: Theme, mood: str, title: str, text: str, button: str) -> str:
    return f"""<div class="phone" style="background:{t['bg']};border-color:{t['border']};color:{t['text']}">
  <div class="bar" style="background:{t['surface']};border-color:{t['border']};color:{t['red']}">porce<span class="dot">{dot(t)}</span></div>
  <div class="body"><div class="fig">{mascot(mood, t)}</div>
  <h4>{title}</h4><p style="color:{t['muted']}">{text}</p>
  <div class="btn" style="background:{t['red']};color:{t['on_red']}">{button}</div></div></div>"""


def panel(t: Theme, inner: str) -> str:
    return f'<div class="panel" style="background:{t["bg"]};color:{t["text"]};border-color:{t["border"]}">{inner}</div>'


def preview() -> str:
    hero = "".join(panel(t, f'<div class="hero">{mascot("default", t)}</div>') for t in (LIGHT, DARK))
    moods = ""
    for t in (LIGHT, DARK):
        cells = "".join(
            f'<figure>{mascot(m, t)}<figcaption><b>{MOODS[m][0]}</b><span style="color:{t["muted"]}">{MOODS[m][1]}</span></figcaption></figure>'
            for m in MOODS
        )
        moods += panel(t, f'<div class="moods">{cells}</div>')
    screens = "".join(
        screen(LIGHT, m, a, b, c)
        for m, a, b, c in (
            ("photo", "Vyfoťte tác před jídlem", "Celý tác shora, i s cedulkou.", "Vyfotit tác"),
            ("thinking", "Počítám, kolik zbylo", "Odhad bude za pár vteřin.", "Zpět na přehled"),
            ("happy", "Odesláno, díky!", "Sestra uvidí, kolik jste snědli.", "Hotovo"),
            ("worried", "Snědeno jen 30 % porce", "Třetí jídlo po sobě pod polovinou.", "Zobrazit příjem"),
        )
    )
    sizes = "".join(f'<span style="width:{s}px;height:{s}px">{dot(LIGHT)}</span>' for s in (16, 24, 32, 48, 96))
    icons = "".join(
        f'<span class="icon" style="width:{s}px;height:{s}px;border-radius:{s * 0.22:.0f}px">{icon_plate(LIGHT["red"])}</span>' for s in (48, 72, 120)
    )
    marks = "".join(panel(t, f'<div class="mark" style="color:{t["red"]}">porce<span class="dot">{dot(t)}</span></div>') for t in (LIGHT, DARK))
    return f"""<!doctype html>
<html lang="cs"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">
<title>Porcík – maskot porce.</title>
<style>
*{{box-sizing:border-box}}
body{{margin:0;padding:16px;background:#fbf9f9;color:#2a1c20;font:16px/1.45 system-ui,-apple-system,"Segoe UI",Roboto,sans-serif}}
main{{max-width:1100px;margin:0 auto;display:grid;gap:28px}}
h1{{margin:0;font-size:28px}} h2{{margin:0 0 10px;font-size:18px}} p{{margin:0}} .lead{{color:#7a6a6e;max-width:62ch}}
svg{{display:block;width:100%;height:auto}}
.row{{display:grid;grid-template-columns:repeat(auto-fit,minmax(260px,1fr));gap:12px}}
.panel{{border:1px solid;border-radius:20px;padding:16px;min-width:0}}
.hero{{max-width:300px;margin:0 auto}}
.moods{{display:grid;grid-template-columns:repeat(auto-fit,minmax(120px,1fr));gap:12px}}
figure{{margin:0;text-align:center}} figcaption{{display:grid;font-size:13px;line-height:1.3}}
.phones{{display:grid;grid-template-columns:repeat(auto-fit,minmax(230px,1fr));gap:12px}}
.phone{{border:1px solid;border-radius:26px;overflow:hidden;min-width:0}}
.bar{{display:flex;align-items:center;padding:12px 16px;border-bottom:1px solid;font-weight:700;font-size:20px}}
.dot{{display:inline-block;width:.62em;height:.62em;margin-left:.06em;align-self:flex-end;margin-bottom:.2em}}
.body{{display:grid;gap:8px;padding:16px;text-align:center}} .fig{{width:150px;margin:0 auto}}
h4{{margin:0;font-size:17px}} .body p{{font-size:14px}}
.btn{{margin-top:6px;padding:12px;border-radius:14px;font-weight:600}}
.strip{{display:flex;flex-wrap:wrap;align-items:flex-end;gap:16px}} .strip span{{display:block}} .icon{{overflow:hidden}}
.mark{{display:flex;align-items:center;justify-content:center;font-weight:800;font-size:64px;letter-spacing:-.02em}}
.mark .dot{{align-self:auto;margin-top:.42em;margin-bottom:0}}
</style></head><body><main>
<header><h1>Porcík</h1><p class="lead">Bílý talíř z FNUSA tácu a zároveň tečka z „porce.“. Červený okraj ukazuje, kolik z porce je snědeno. V ruce lžíce, na břiše cedulka s dietou, na nohou sesterské pantofle.</p></header>
<section><h2>Postava</h2><div class="row">{hero}</div></section>
<section><h2>Nálady</h2><div style="display:grid;gap:12px">{moods}</div></section>
<section><h2>V appce</h2><div class="phones">{screens}</div></section>
<section><h2>Wordmark s tečkou</h2><div class="row">{marks}</div></section>
<section><h2>Tečka a ikona appky</h2><div class="strip">{sizes}{icons}</div></section>
</main></body></html>"""


def png(svg: str, size: int, background: str | None = None) -> bytes:
    return bytes(resvg_py.svg_to_bytes(svg_string=svg, width=size, height=size, background=background))


def main() -> None:
    red = LIGHT["red"]
    text: dict[Path, str] = {
        HERE / "porcik-dot.svg": dot(LIGHT),
        HERE / "porcik-icon.svg": icon_plate(red),
        HERE / "nahled.html": preview(),
        MOBILE / "src" / "mascotSvg.ts": mascot_ts(),
        # `make wristband` serves only wristband/, so the page needs its own copy of the dot
        HERE.parent.parent / "wristband" / "porcik-dot.svg": dot(LIGHT),
    }
    for mood in MOODS:
        text[HERE / f"porcik-{mood}.svg"] = mascot(mood, LIGHT)
        text[HERE / f"porcik-{mood}-dark.svg"] = mascot(mood, DARK)
    for path, content in text.items():
        path.write_text(content, encoding="utf-8", newline="\n")

    assets = MOBILE / "assets"
    solid = f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 8 8"><rect width="8" height="8" fill="{red}"/></svg>'
    images: dict[Path, bytes] = {
        assets / "icon.png": png(icon_plate(red), 1024, red),
        assets / "android-icon-foreground.png": png(icon_plate(None), 1024),
        assets / "android-icon-background.png": png(solid, 1024, red),
        assets / "android-icon-monochrome.png": png(icon_monochrome(), 432),
        assets / "favicon.png": png(dot(LIGHT), 48),
    }
    for path, data in images.items():
        path.write_bytes(data)
    print(f"{len(text)} text files, {len(images)} PNG")


if __name__ == "__main__":
    main()
