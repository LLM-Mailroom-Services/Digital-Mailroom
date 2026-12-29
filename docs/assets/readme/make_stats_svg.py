"""Render docs/assets/readme/stats.svg for the root README.

    python3 docs/assets/readme/make_stats_svg.py docs/assets/readme/stats.svg
"""
import sys
stats = [
    ("5", "core packages", "#38bdf8"),
    ("14", "pipeline nodes", "#22c55e"),
    ("5", "document classes", "#a3e635"),
    ("3,302", "corpus rows (v9)", "#facc15"),
    ("15", "agent roster", "#c084fc"),
    ("1", "lockfile for them all", "#f472b6"),
]
W, H, PAD = 1200, 170, 20
cw = (W - PAD * 2) / len(stats)
o = [f'''<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 {W} {H}" width="{W}" height="{H}" role="img" aria-labelledby="t d"
     font-family="ui-sans-serif,-apple-system,'Segoe UI',Roboto,Helvetica,Arial,sans-serif">
  <title id="t">Digital Mailroom by the numbers</title>
  <desc id="d">{"; ".join(f"{v} {l}" for v, l, _ in stats)}.</desc>
  <defs>
    <linearGradient id="bg" x1="0" y1="0" x2="1" y2="1">
      <stop offset="0" stop-color="#0b1220"/>
      <stop offset="0.55" stop-color="#151036"/>
      <stop offset="1" stop-color="#22103a"/>
    </linearGradient>
  </defs>
  <rect width="{W}" height="{H}" rx="24" fill="url(#bg)"/>''']
for i, (v, label, c) in enumerate(stats):
    x = PAD + i * cw
    cx = x + cw / 2
    d = 0.15 * i
    o.append(f'''  <g>
    <animateTransform attributeName="transform" type="translate" values="0 0;0 -4;0 0" dur="3s" begin="{d:.2f}s" repeatCount="indefinite"/>
    <rect x="{x+8:.0f}" y="20" width="{cw-16:.0f}" height="130" rx="16" fill="#111a2e" stroke="#2b3a58"/>
    <text x="{cx:.0f}" y="84" text-anchor="middle" font-size="50" font-weight="800" fill="{c}">{v}</text>
    <text x="{cx:.0f}" y="114" text-anchor="middle" font-size="16" fill="#cbd5e1">{label}</text>
    <rect x="{cx-22:.0f}" y="130" width="44" height="4" rx="2" fill="{c}">
      <animate attributeName="width" values="44;84;44" dur="3s" begin="{d:.2f}s" repeatCount="indefinite"/>
      <animate attributeName="x" values="{cx-22:.0f};{cx-42:.0f};{cx-22:.0f}" dur="3s" begin="{d:.2f}s" repeatCount="indefinite"/>
    </rect>
  </g>''')
o.append("</svg>")
open(sys.argv[1], "w").write("\n".join(o) + "\n")
