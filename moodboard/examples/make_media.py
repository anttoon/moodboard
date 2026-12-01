#!/usr/bin/env python3
"""Generate the demo moodboard's reference plates as SVG (no image dependencies).

These stand in for real photo references in the example board so the example is
self-contained and offline. Run:  python3 moodboard/examples/make_media.py
"""

from pathlib import Path

OUT = Path(__file__).parent / "media"
OUT.mkdir(parents=True, exist_ok=True)

W, H = 1200, 800

HEAD = (
    f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 {W} {H}" width="{W}" height="{H}">'
)


def write(name: str, body: str) -> None:
    (OUT / name).write_text(HEAD + body + "</svg>\n", encoding="utf-8")


# 1. Rim light: near-black room, one warm window edge, soft falloff.
write(
    "rim-light.svg",
    """
<defs>
  <linearGradient id="wall" x1="0" y1="0" x2="1" y2="1">
    <stop offset="0" stop-color="#1b1f22"/>
    <stop offset="0.55" stop-color="#14171a"/>
    <stop offset="1" stop-color="#0b0d0f"/>
  </linearGradient>
  <radialGradient id="glow" cx="0.82" cy="0.18" r="0.55">
    <stop offset="0" stop-color="#f7d7a8" stop-opacity="0.95"/>
    <stop offset="0.35" stop-color="#c4703f" stop-opacity="0.45"/>
    <stop offset="1" stop-color="#c4703f" stop-opacity="0"/>
  </radialGradient>
  <linearGradient id="floor" x1="0" y1="0" x2="0" y2="1">
    <stop offset="0" stop-color="#0b0d0f"/>
    <stop offset="1" stop-color="#22262a"/>
  </linearGradient>
</defs>
<rect width="1200" height="800" fill="url(#wall)"/>
<rect y="600" width="1200" height="200" fill="url(#floor)"/>
<rect width="1200" height="800" fill="url(#glow)"/>
<rect x="905" y="90" width="18" height="470" fill="#f2d3a4" opacity="0.75"/>
<rect x="923" y="90" width="7" height="470" fill="#f8e6c8" opacity="0.4"/>
<rect x="960" y="560" width="220" height="6" fill="#c4703f" opacity="0.5"/>
<ellipse cx="1020" cy="640" rx="190" ry="52" fill="#c4703f" opacity="0.12"/>
<rect x="120" y="470" width="300" height="130" rx="6" fill="#0e1114" stroke="#2a2f33" stroke-width="2"/>
""",
)

# 2. Engraved plan: thin lines, hatching, hand-drawn density.
write(
    "plan-engraving.svg",
    """
<defs>
  <pattern id="hatch" width="7" height="7" patternTransform="rotate(45)" patternUnits="userSpaceOnUse">
    <line x1="0" y1="0" x2="0" y2="7" stroke="#5b5348" stroke-width="1" opacity="0.55"/>
  </pattern>
  <pattern id="hatch2" width="4" height="4" patternTransform="rotate(-30)" patternUnits="userSpaceOnUse">
    <line x1="0" y1="0" x2="0" y2="4" stroke="#5b5348" stroke-width="0.8" opacity="0.35"/>
  </pattern>
</defs>
<rect width="1200" height="800" fill="#f3ede4"/>
<g fill="none" stroke="#2b2621" stroke-width="3">
  <rect x="90" y="90" width="1020" height="620"/>
  <rect x="120" y="120" width="430" height="300"/>
  <rect x="560" y="120" width="300" height="200"/>
  <rect x="870" y="120" width="210" height="330"/>
  <rect x="120" y="440" width="300" height="240"/>
  <rect x="440" y="440" width="420" height="240"/>
  <rect x="870" y="470" width="210" height="210"/>
</g>
<g stroke="#2b2621" stroke-width="2">
  <line x1="560" y1="130" x2="560" y2="418"/>
  <line x1="120" y1="432" x2="1080" y2="432" stroke-dasharray="9 7"/>
  <path d="M560 320 L620 320" />
  <path d="M870 300 A60 60 0 0 1 930 360"/>
</g>
<rect x="560" y="120" width="300" height="200" fill="url(#hatch)"/>
<rect x="120" y="440" width="300" height="240" fill="url(#hatch2)"/>
<g fill="#2b2621" font-family="Georgia, serif" font-size="19" opacity="0.75">
  <text x="150" y="160">hall</text>
  <text x="600" y="160">study</text>
  <text x="900" y="160">bath</text>
  <text x="150" y="480">store</text>
  <text x="470" y="480">living</text>
  <text x="900" y="510">w.c.</text>
</g>
<g fill="#2b2621" opacity="0.5">
  <circle cx="1010" cy="700" r="22" fill="none" stroke="#2b2621" stroke-width="1.5"/>
  <text x="1002" y="707" font-family="Georgia, serif" font-size="14">N</text>
</g>
""",
)

# 3. Material study: warm oak grain, matte, no gloss.
write(
    "material-oak.svg",
    """
<defs>
  <linearGradient id="oak" x1="0" y1="0" x2="1" y2="1">
    <stop offset="0" stop-color="#b9825a"/>
    <stop offset="0.45" stop-color="#a3704c"/>
    <stop offset="1" stop-color="#8a5c3d"/>
  </linearGradient>
</defs>
<rect width="1200" height="800" fill="url(#oak)"/>
<g stroke="#7a4f34" stroke-width="2.5" opacity="0.55" fill="none">
  <path d="M0 120 C 260 90, 520 160, 780 120 S 1080 150, 1200 110"/>
  <path d="M0 240 C 300 215, 480 280, 760 235 S 1060 270, 1200 225"/>
  <path d="M0 380 C 240 350, 560 420, 820 375 S 1090 405, 1200 365"/>
  <path d="M0 520 C 280 495, 500 560, 790 515 S 1070 545, 1200 505"/>
  <path d="M0 660 C 250 640, 540 700, 800 655 S 1075 685, 1200 645"/>
</g>
<g stroke="#6b4229" stroke-width="1" opacity="0.45" fill="none">
  <path d="M120 0 C 160 200, 110 420, 150 800"/>
  <path d="M980 0 C 1010 210, 960 430, 1000 800"/>
</g>
<rect width="1200" height="800" fill="#ffffff" opacity="0.05"/>
""",
)

# 4. Type specimen: one grotesk word, tight tracking, warm ink on paper.
write(
    "type-specimen.svg",
    """
<rect width="1200" height="800" fill="#f3ede4"/>
<text x="70" y="300" font-family="Helvetica Neue, Inter, Arial, sans-serif" font-size="150"
      font-weight="700" letter-spacing="-6" fill="#14171a">Floor plan</text>
<text x="74" y="380" font-family="Helvetica Neue, Inter, Arial, sans-serif" font-size="34"
      letter-spacing="6" fill="#c4703f">ROOMS AS PLACE</text>
<g stroke="#14171a" stroke-width="1" opacity="0.18">
  <line x1="70" y1="430" x2="1130" y2="430"/>
</g>
<g font-family="Helvetica Neue, Inter, Arial, sans-serif" fill="#2b2621" font-size="22" opacity="0.8">
  <text x="70" y="490">13 / 15 numeric labels, tabular</text>
  <text x="70" y="530">600 weight titles, 400 body, no 300</text>
  <text x="70" y="570">caps only at 11px with 0.04em tracking</text>
</g>
<rect x="70" y="640" width="120" height="6" fill="#c4703f"/>
<rect x="206" y="640" width="120" height="6" fill="#7a8b7f"/>
<rect x="342" y="640" width="120" height="6" fill="#14171a"/>
""",
)

# 5. Moss / sage soft field: the accent that keeps the dark room alive.
write(
    "moss-field.svg",
    """
<defs>
  <radialGradient id="moss" cx="0.3" cy="0.25" r="0.9">
    <stop offset="0" stop-color="#9aa994"/>
    <stop offset="0.5" stop-color="#7a8b7f"/>
    <stop offset="1" stop-color="#4f5f55"/>
  </radialGradient>
</defs>
<rect width="1200" height="800" fill="url(#moss)"/>
<g fill="#f3ede4" opacity="0.16">
  <circle cx="880" cy="220" r="150"/>
  <circle cx="1010" cy="560" r="90"/>
</g>
<path d="M0 640 C 300 600, 700 700, 1200 620 L1200 800 L0 800Z" fill="#3f4d44" opacity="0.35"/>
""",
)

# 6. The anti-reference: the default dashboard the board exists to avoid.
write(
    "anti-dashboard.svg",
    """
<defs>
  <linearGradient id="blue" x1="0" y1="0" x2="1" y2="1">
    <stop offset="0" stop-color="#3b82f6"/><stop offset="1" stop-color="#8b5cf6"/>
  </linearGradient>
</defs>
<rect width="1200" height="800" fill="#f8fafc"/>
<rect width="1200" height="90" fill="url(#blue)"/>
<text x="40" y="57" font-family="Helvetica Neue, Arial, sans-serif" font-size="30" fill="#ffffff">Smart Home Dashboard</text>
<g fill="#ffffff" stroke="#e2e8f0" stroke-width="2">
  <rect x="40" y="130" width="360" height="200" rx="18"/>
  <rect x="420" y="130" width="360" height="200" rx="18"/>
  <rect x="800" y="130" width="360" height="200" rx="18"/>
  <rect x="40" y="360" width="540" height="380" rx="18"/>
  <rect x="600" y="360" width="560" height="380" rx="18"/>
</g>
<g fill="#94a3b8" font-family="Helvetica Neue, Arial, sans-serif" font-size="22">
  <text x="70" y="180">Living room</text><text x="450" y="180">Kitchen</text><text x="830" y="180">Bedroom</text>
  <text x="70" y="410">Energy today</text><text x="630" y="410">Devices</text>
</g>
<g fill="#3b82f6" opacity="0.85">
  <rect x="70" y="210" width="200" height="14" rx="7"/>
  <rect x="450" y="210" width="120" height="14" rx="7"/>
  <rect x="830" y="210" width="260" height="14" rx="7"/>
</g>
<g fill="#8b5cf6" opacity="0.5">
  <circle cx="300" cy="600" r="120"/>
  <circle cx="1000" cy="560" r="80"/>
</g>
""",
)

print(f"wrote {len(list(OUT.glob('*.svg')))} plates to {OUT}")
