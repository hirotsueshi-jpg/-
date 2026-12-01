"""Draw the newscaster character as SVG and render the sprites used for lip sync.

Writes assets/avatar/<eyes>_<mouth>.png (transparent, 600x760):
  eyes:  open, closed
  mouth: n (closed), a, i, u, e, o

Rendering uses Chromium through Node Playwright, which is only needed when the
drawing changes; the PNGs are committed so the video workflow does not need it.

  python scripts/avatar/draw_avatar.py
"""

from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
OUT = ROOT / "assets" / "avatar"
W, H = 600, 760

SKIN = "#ffe6d8"
SKIN_SHADE = "#f6cdbb"
HAIR = "#4a3230"
HAIR_HI = "#6b4744"
HAIR_DARK = "#33211f"
JACKET = "#22345a"
JACKET_HI = "#2e4473"
BLOUSE = "#ffffff"
RIBBON = "#d63a2f"
IRIS_TOP = "#3b2a5c"
IRIS_BOTTOM = "#8a5fb8"
LINE = "#3a2422"

MOUTHS = {
    # closed: a small soft smile
    "n": f'<path d="M282 452 Q300 462 318 452" fill="none" stroke="{LINE}" stroke-width="4" stroke-linecap="round"/>',
    "a": f'''<path d="M278 448 Q300 444 322 448 Q320 486 300 488 Q280 486 278 448 Z" fill="#9b2f3a" stroke="{LINE}" stroke-width="3.5" stroke-linejoin="round"/>
            <path d="M286 474 Q300 466 314 474 Q310 486 300 486 Q290 486 286 474 Z" fill="#e8737f"/>''',
    "i": f'''<path d="M276 450 Q300 446 324 450 Q322 462 300 464 Q278 462 276 450 Z" fill="#9b2f3a" stroke="{LINE}" stroke-width="3.5" stroke-linejoin="round"/>
            <path d="M282 451 Q300 448 318 451 L316 455 Q300 453 284 455 Z" fill="#ffffff"/>''',
    "u": f'''<ellipse cx="300" cy="458" rx="10" ry="11" fill="#9b2f3a" stroke="{LINE}" stroke-width="3.5"/>''',
    "e": f'''<path d="M280 448 Q300 444 320 448 Q318 472 300 474 Q282 472 280 448 Z" fill="#9b2f3a" stroke="{LINE}" stroke-width="3.5" stroke-linejoin="round"/>
            <path d="M287 464 Q300 459 313 464 Q308 472 300 472 Q292 472 287 464 Z" fill="#e8737f"/>''',
    "o": f'''<ellipse cx="300" cy="462" rx="15" ry="19" fill="#9b2f3a" stroke="{LINE}" stroke-width="3.5"/>
            <ellipse cx="300" cy="472" rx="9" ry="7" fill="#e8737f"/>''',
}


def eye(cx: int, flip: bool, closed: bool) -> str:
    s = -1 if flip else 1
    if closed:
        # a gentle closed-eye curve with lashes
        return f'''<path d="M{cx - 40 * s} 356 Q{cx} 374 {cx + 40 * s} 356" fill="none" stroke="{LINE}" stroke-width="6" stroke-linecap="round"/>
                   <path d="M{cx + 38 * s} 357 l{10 * s} -6" stroke="{LINE}" stroke-width="5" stroke-linecap="round"/>'''
    return f'''
    <g>
      <ellipse cx="{cx}" cy="360" rx="36" ry="44" fill="#ffffff"/>
      <ellipse cx="{cx}" cy="366" rx="29" ry="37" fill="url(#iris)"/>
      <ellipse cx="{cx}" cy="370" rx="14" ry="19" fill="#1d1230"/>
      <ellipse cx="{cx - 9 * s}" cy="352" rx="10" ry="12" fill="#ffffff"/>
      <circle cx="{cx + 11 * s}" cy="384" r="5" fill="#ffffff" opacity="0.9"/>
      <path d="M{cx + 38 * s} 332 Q{cx + 4 * s} 308 {cx - 38 * s} 326 L{cx - 50 * s} 314"
            fill="none" stroke="{LINE}" stroke-width="9" stroke-linecap="round" stroke-linejoin="round"/>
      <path d="M{cx - 36 * s} 400 Q{cx} 408 {cx + 30 * s} 398" fill="none" stroke="{LINE}" stroke-width="2.5" stroke-linecap="round" opacity="0.6"/>
    </g>'''


def svg(eyes: str, mouth: str) -> str:
    closed = eyes == "closed"
    return f'''<svg xmlns="http://www.w3.org/2000/svg" width="{W}" height="{H}" viewBox="0 0 {W} {H}">
  <defs>
    <linearGradient id="iris" x1="0" y1="0" x2="0" y2="1">
      <stop offset="0" stop-color="{IRIS_TOP}"/><stop offset="1" stop-color="{IRIS_BOTTOM}"/>
    </linearGradient>
    <linearGradient id="hair" x1="0" y1="0" x2="0" y2="1">
      <stop offset="0" stop-color="{HAIR_HI}"/><stop offset="1" stop-color="{HAIR}"/>
    </linearGradient>
  </defs>

  <!-- back hair (shoulder-length bob) -->
  <path d="M120 300 Q110 140 300 110 Q490 140 480 300 L498 560 Q470 600 420 590 L180 590 Q130 600 102 560 Z" fill="{HAIR_DARK}"/>

  <!-- body: blazer, blouse, ribbon -->
  <path d="M70 760 Q80 620 200 590 L400 590 Q520 620 530 760 Z" fill="{JACKET}"/>
  <path d="M200 590 L300 700 L400 590 L372 584 L300 664 L228 584 Z" fill="{BLOUSE}"/>
  <path d="M200 590 L250 760 L170 760 Q150 660 200 590 Z" fill="{JACKET_HI}" opacity="0.5"/>
  <path d="M400 590 L350 760 L430 760 Q450 660 400 590 Z" fill="{JACKET_HI}" opacity="0.5"/>
  <path d="M300 640 L262 616 Q256 640 262 664 Z M300 640 L338 616 Q344 640 338 664 Z" fill="{RIBBON}"/>
  <circle cx="300" cy="640" r="10" fill="#b52d24"/>
  <path d="M292 648 L280 700 L298 690 Z M308 648 L320 700 L302 690 Z" fill="{RIBBON}"/>

  <!-- neck -->
  <path d="M266 500 L266 590 Q300 612 334 590 L334 500 Z" fill="{SKIN}"/>
  <path d="M266 520 Q300 548 334 520 L334 540 Q300 566 266 540 Z" fill="{SKIN_SHADE}"/>

  <!-- ears -->
  <ellipse cx="160" cy="370" rx="18" ry="30" fill="{SKIN}"/>
  <ellipse cx="440" cy="370" rx="18" ry="30" fill="{SKIN}"/>

  <!-- face -->
  <path d="M164 300 Q160 440 230 490 Q270 518 300 520 Q330 518 370 490 Q440 440 436 300 Q436 200 300 190 Q164 200 164 300 Z" fill="{SKIN}"/>

  <!-- blush -->
  <ellipse cx="222" cy="420" rx="30" ry="14" fill="#ff8fa3" opacity="0.38"/>
  <ellipse cx="378" cy="420" rx="30" ry="14" fill="#ff8fa3" opacity="0.38"/>

  <!-- eyebrows -->
  <path d="M204 292 Q234 280 264 290" fill="none" stroke="{HAIR}" stroke-width="6" stroke-linecap="round"/>
  <path d="M396 292 Q366 280 336 290" fill="none" stroke="{HAIR}" stroke-width="6" stroke-linecap="round"/>

  <!-- eyes -->
  {eye(236, False, closed)}
  {eye(364, True, closed)}

  <!-- nose -->
  <path d="M300 408 l-4 10 l6 0" fill="none" stroke="{SKIN_SHADE}" stroke-width="3" stroke-linecap="round"/>

  <!-- mouth -->
  {MOUTHS[mouth]}

  <!-- front hair: bangs and side locks -->
  <path d="M150 330 Q140 170 300 140 Q460 170 450 330 Q440 250 400 220 Q392 270 360 286 Q368 240 352 214 Q330 262 290 276 Q304 238 296 212 Q262 262 214 280 Q236 244 236 220 Q190 250 176 300 Q160 312 150 330 Z" fill="url(#hair)"/>
  <path d="M152 316 Q136 420 150 520 Q170 540 186 520 Q176 430 184 330 Z" fill="url(#hair)"/>
  <path d="M448 316 Q464 420 450 520 Q430 540 414 520 Q424 430 416 330 Z" fill="url(#hair)"/>
  <path d="M220 170 Q300 140 380 170" fill="none" stroke="#8c6460" stroke-width="6" stroke-linecap="round" opacity="0.6"/>

  <!-- hair clip -->
  <rect x="384" y="226" width="40" height="12" rx="6" fill="{RIBBON}" transform="rotate(-24 404 232)"/>
</svg>'''


NODE_RENDER = """
const { chromium } = require('playwright');
const fs = require('fs');
(async () => {
  const [dir] = process.argv.slice(2);
  const b = await chromium.launch();
  const p = await b.newPage({ viewport: { width: %d, height: %d }, deviceScaleFactor: 1 });
  for (const f of fs.readdirSync(dir).filter(f => f.endsWith('.svg'))) {
    await p.setContent('<html><body style="margin:0;background:transparent">' + fs.readFileSync(dir + '/' + f, 'utf8') + '</body></html>');
    await p.locator('svg').screenshot({ path: dir + '/' + f.replace('.svg', '.png'), omitBackground: true });
  }
  await b.close();
})();
""" % (W, H)


def main() -> None:
    """Write one SVG per sprite, then render them to PNG with Chromium (Node Playwright)."""
    import subprocess
    import tempfile

    OUT.mkdir(parents=True, exist_ok=True)
    for eyes in ("open", "closed"):
        for mouth in MOUTHS:
            (OUT / f"{eyes}_{mouth}.svg").write_text(svg(eyes, mouth), encoding="utf-8")
    with tempfile.NamedTemporaryFile("w", suffix=".js", delete=False) as js:
        js.write(NODE_RENDER)
    subprocess.run(["node", js.name, str(OUT)], check=True)
    for f in OUT.glob("*.svg"):
        f.unlink()
    print(f"rendered {2 * len(MOUTHS)} sprites -> {OUT.relative_to(ROOT)}")


if __name__ == "__main__":
    main()
