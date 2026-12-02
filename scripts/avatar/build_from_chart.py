"""Build lip-sync sprites from the character chart (assets/avatar/source/chart.png).

The chart has:
  - a top row of 8 portraits (1: smiling, mouth closed ... 8: eyes closed)
  - a mouth chart: あ/い/う/え/お x 5 levels of opening, plus other mouths
    (閉じ口 = closed, 微笑み, 笑顔, 困り気味, 焦り・不安)

The mouth cells are drawn at a larger scale than the portraits and are framed a
little differently each time, so each cell is aligned to portrait 1 by template
matching (scale + position, ignoring the mouth itself), then only the mouth is
pasted onto portrait 1. Everything is done at 3x so the result is sharp enough
for a 1080-wide video.

Writes assets/avatar/<eyes>_<mouth>.png, where
  eyes:  open | closed
  mouth: closed | a1..a5 | i1..i5 | u1..u5 | e1..e5 | o1..o5
and assets/avatar/sprites.json (size, levels).

  python scripts/avatar/build_from_chart.py
"""

import json
from pathlib import Path

import numpy as np
from PIL import Image, ImageDraw, ImageFilter

ROOT = Path(__file__).resolve().parents[2]
SRC = ROOT / "assets" / "avatar" / "source" / "chart.png"
OUT = ROOT / "assets" / "avatar"
UP = 3  # work at 3x

r = json.loads((SRC.parent / "chart_regions.json").read_text(encoding="utf-8"))


def arr(img: Image.Image) -> np.ndarray:
    return np.asarray(img.convert("RGB"), dtype=np.float32)


def ellipse_mask(size, box, feather, solid=True) -> Image.Image:
    m = Image.new("L", size, 0)
    x0, y0, x1, y1 = box
    inset = 0 if solid else feather
    ImageDraw.Draw(m).ellipse((x0 + inset, y0 + inset, x1 - inset, y1 - inset), fill=255)
    return m.filter(ImageFilter.GaussianBlur(feather))


def closed_eyes(img: Image.Image, boxes, blinks) -> Image.Image:
    """Close the eyes: fill each eye with the surrounding skin (keeping hair that falls over
    its rim), then draw the closed-eye lash line taken from the closed-eyes portrait."""
    out = arr(img)
    for box, blink in zip(boxes, blinks):
        x0, y0, x1, y1 = box
        w, h = x1 - x0, y1 - y0
        full = np.asarray(ellipse_mask(img.size, box, 6), dtype=np.float32) / 255
        core = np.asarray(ellipse_mask(img.size, (x0 + w * .2, y0 + h * .1, x1 - w * .2, y1 - h * .1), 4),
                          dtype=np.float32) / 255
        R, G, B = out[..., 0], out[..., 1], out[..., 2]
        lum = 0.3 * R + 0.59 * G + 0.11 * B
        # mid-brown hair (lashes are much darker, so they are not protected)
        hair = (lum > 85) & (lum < 175) & (R - B > 45)
        hair = np.asarray(Image.fromarray((hair * 255).astype(np.uint8)).filter(ImageFilter.GaussianBlur(2)),
                          dtype=np.float32) / 255
        fill = full * (1 - hair * (1 - core))
        # skin colour: median of light skin pixels just around the eye
        ys, xs = slice(int(y0 - h * .3), int(y1 + h * .3)), slice(int(x0 - w * .1), int(x1 + w * .1))
        ring = out[ys, xs].reshape(-1, 3)
        skin = np.median(ring[(ring[:, 0] > 235) & (ring[:, 1] > 205) & (ring[:, 2] > 185)], axis=0)
        out = out * (1 - fill[..., None]) + skin * fill[..., None]
        # lash line: the dark pixels of the closed-eyes portrait inside the eye area
        bl = arr(blink)
        blum = 0.3 * bl[..., 0] + 0.59 * bl[..., 1] + 0.11 * bl[..., 2]
        dark = np.clip((150 - blum) / 70, 0, 1) * full
        out = out * (1 - dark[..., None]) + bl * dark[..., None]
    return Image.fromarray(out.clip(0, 255).astype(np.uint8))


def complete_right_shoulder(img: Image.Image, center_x: int, blend: int = 36) -> Image.Image:
    """Portrait 1 overlaps portrait 2 on the sheet, so its right shoulder is cut by a straight line.
    Widen the picture to be symmetric about her centre line and fill the missing strip with
    the mirror image of her left side, cross-fading over `blend` pixels so no seam shows."""
    a = arr(img)
    h, w = a.shape[:2]
    new_w = 2 * center_x
    if new_w <= w:
        return img
    out = np.zeros((h, new_w, 3), dtype=np.float32)
    out[:, :w] = a
    for x in range(w - blend, new_w):
        mirror = a[:, new_w - 1 - x]
        if x < w:
            t = (x - (w - blend)) / blend
            out[:, x] = (1 - t) * a[:, x] + t * mirror
        else:
            out[:, x] = mirror
    return Image.fromarray(out.clip(0, 255).astype(np.uint8))


def align_cell(base: Image.Image, cell: Image.Image, mouth_center, scales, search=14):
    """Find (scale, x, y): where `cell` resized by `scale` sits on `base` (top-left), ignoring the mouth."""
    b = arr(base)
    best = None
    for s in scales:
        c = cell.resize((round(cell.width * s), round(cell.height * s)), Image.LANCZOS)
        ca = arr(c)
        h, w = ca.shape[:2]
        # ignore the middle (the mouth) when comparing
        yy, xx = np.mgrid[0:h, 0:w]
        keep = ((xx - w / 2) / (w * 0.22)) ** 2 + ((yy - h * 0.45) / (h * 0.42)) ** 2 > 1
        # first guess: put the cell's middle on the base's mouth
        gx, gy = round(mouth_center[0] - w / 2), round(mouth_center[1] - h * 0.42)
        for dy in range(-search, search + 1):
            for dx in range(-search, search + 1):
                x, y = gx + dx, gy + dy
                if x < 0 or y < 0 or x + w > b.shape[1] or y + h > b.shape[0]:
                    continue
                d = np.abs(b[y:y + h, x:x + w] - ca)[keep].mean()
                if best is None or d < best[0]:
                    best = (d, s, x, y)
    return best


def main() -> None:
    src = Image.open(SRC).convert("RGB")
    # the last portrait runs past the right edge: pad with the chart's white background
    chart = Image.new("RGB", (src.width + 200, src.height), (255, 255, 255))
    chart.paste(src, (0, 0))
    base1 = chart.crop(tuple(r["portrait_open"]))
    blink1 = chart.crop(tuple(r["portrait_blink"]))

    # 1) the closed-eyes portrait is tilted a little differently, so align each eye on its own
    #    (position and size), using the skin around that eye
    b = arr(base1)
    eye_fits = []
    for x0, y0, x1, y1 in (r["eye_left"], r["eye_right"]):
        cx, cy = (x0 + x1) / 2, (y0 + y1) / 2
        ring = (slice(int(y0) - 14, int(y1) + 14), slice(int(x0) - 14, int(x1) + 14))
        yy, xx = np.mgrid[ring[0], ring[1]]
        keep = ~((xx >= x0) & (xx <= x1) & (yy >= y0) & (yy <= y1))
        best = None
        for sc in (1.0, 1.04, 1.08, 1.12, 1.16, 1.2):
            for dy in range(-15, 16):
                for dx in range(-15, 16):
                    # map base coords -> blink coords: scale about the eye centre, then shift
                    t = (1 / sc, 0, cx - cx / sc - dx, 0, 1 / sc, cy - cy / sc - dy)
                    sh = arr(blink1.transform(blink1.size, Image.AFFINE, t, resample=Image.BICUBIC, fillcolor=(255, 255, 255)))
                    d = np.abs(b[ring] - sh[ring])[keep].mean()
                    if best is None or d < best[0]:
                        best = (d, sc, dx, dy)
        eye_fits.append(best)
        print(f"blink eye at {cx:.0f},{cy:.0f}: scale {best[1]} shift {best[2]},{best[3]} (diff {best[0]:.1f})")

    # 2) work at 3x
    big = lambda im: im.resize((im.width * UP, im.height * UP), Image.LANCZOS)  # noqa: E731
    base = big(base1)
    blinks = []
    for (x0, y0, x1, y1), (_, sc, dx, dy) in zip((r["eye_left"], r["eye_right"]), eye_fits):
        cx, cy = (x0 + x1) / 2, (y0 + y1) / 2
        t = (1 / sc, 0, cx - cx / sc - dx, 0, 1 / sc, cy - cy / sc - dy)
        blinks.append(big(blink1.transform(blink1.size, Image.AFFINE, t, resample=Image.BICUBIC, fillcolor=(255, 255, 255))))
    mouth_c = [v * UP for v in r["mouth_center"]]
    mouth_box = [v * UP for v in r["mouth_paste"]]
    eye_boxes = [[v * UP for v in r["eye_left"]], [v * UP for v in r["eye_right"]]]

    # 3) mouths from the chart: align at 1x (fast), then place at 3x
    mouths = {}
    cells = dict(r["cells"])  # name -> [x0, y0, x1, y1]
    scales = [x / 100 for x in range(60, 80, 1)]  # cells are drawn ~1.4x larger than the portraits
    for name, box in cells.items():
        cell = chart.crop(tuple(box))
        d, s, x, y = align_cell(base1, cell, r["mouth_center"], scales, search=10)
        S = s * UP
        c = cell.resize((round(cell.width * S), round(cell.height * S)), Image.LANCZOS)
        layer = base.copy()
        layer.paste(c, (x * UP, y * UP))
        mouths[name] = layer
        print(f"mouth {name}: scale {s:.2f} at {x},{y} (diff {d:.1f})", flush=True)

    OUT.mkdir(parents=True, exist_ok=True)
    for f in OUT.glob("*.png"):
        f.unlink()
    crop = tuple(v * UP for v in r["crop"])
    for eyes in ("open", "closed"):
        for name, layer in mouths.items():
            img = base.copy()
            if eyes == "closed":
                img = closed_eyes(img, eye_boxes, blinks)
            img.paste(layer, (0, 0), ellipse_mask(img.size, mouth_box, 8))
            complete_right_shoulder(img.crop(crop), center_x=r["mouth_center"][0] * UP).save(OUT / f"{eyes}_{name}.png")
    (OUT / "sprites.json").write_text(json.dumps({"levels": 5, "background": "white"}), encoding="utf-8")
    print(f"wrote {2 * len(mouths)} sprites -> {OUT.relative_to(ROOT)}")


if __name__ == "__main__":
    main()
