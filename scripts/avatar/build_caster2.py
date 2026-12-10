"""Build lip-sync sprites for the second caster from three pictures:

  assets/avatar2/source/base.png   one clean portrait (1536x1024) - every sprite starts from it
  assets/avatar2/source/chart.png  あ/い/う/え/お mouths (top row) + 通常/笑顔/驚き/困り顔/目閉じ (bottom row)
  assets/avatar2/source/expr.png   8 expressions (kept for later; not used yet)

The chart faces are drawn smaller and framed a little differently from the portrait, so each
chart cell is aligned to the portrait by template matching (scale + position, comparing the
eyes, nose and face outline but not the mouth). Then only the mouth (or, for blinking, the
eyes) is pasted onto the portrait.

The chart has one opening per vowel. Levels 1-4 are made from it by squashing the mouth
vertically (from the upper lip down), so quiet syllables open the mouth less.

Writes assets/avatar2/<eyes>_<mouth>.png (eyes: open | closed, mouth: closed | a1..o5),
in the same layout as assets/avatar (900 high, head at the top, white background), but wider so her shoulders fit.

  python scripts/avatar/build_caster2.py
"""

import json
from pathlib import Path

import numpy as np
from PIL import Image, ImageDraw, ImageFilter

ROOT = Path(__file__).resolve().parents[2]
DIR = ROOT / "assets" / "avatar2"
SRC = DIR / "source"

# --- positions in base.png (1536x1024) ---
EYE_L, EYE_R = (670, 338), (850, 338)
MOUTH_C = (768, 468)
MOUTH_BOX = (712, 452, 824, 528)          # area replaced by the chart mouth
# The chart face has its mouth closer to the nose than the portrait, so an open mouth placed
# where the faces match sits too high. Move the chart mouths down so the upper lip starts at
# the portrait's own (smiling) mouth line.
MOUTH_SHIFT = 16
EYE_BOXES = [(608, 280, 732, 388), (788, 280, 912, 388)]  # areas replaced when blinking
# what goes into the sprite: head at the top, shoulders at the bottom, same 738x900 as caster 1
CROP = (372, 0, 1164, 692)
OUT_SIZE = (1030, 900)

# --- chart.png cells (x0, y0, x1, y1): the faces under the labels ---
COLS = [(28, 330), (335, 637), (640, 942), (945, 1247), (1250, 1536)]
LABEL_X = (178, 483, 787, 1080, 1378)  # centres of the labels above the cells
TOP, BOTTOM = (70, 500), (575, 1024)
VOWELS = "aiueo"
LEVELS = (0.42, 0.58, 0.74, 0.88, 1.0)


def arr(img: Image.Image) -> np.ndarray:
    return np.asarray(img.convert("RGB"), dtype=np.float32)


def ellipse_mask(size, box, feather) -> Image.Image:
    m = Image.new("L", size, 0)
    ImageDraw.Draw(m).ellipse(box, fill=255)
    return m.filter(ImageFilter.GaussianBlur(feather))


def place(cell: Image.Image, s: float, tx: float, ty: float, size) -> Image.Image:
    """The cell scaled by s with its top-left at (tx, ty), drawn into a canvas of `size`."""
    return cell.transform(size, Image.AFFINE, (1 / s, 0, -tx / s, 0, 1 / s, -ty / s),
                          resample=Image.BICUBIC, fillcolor=(255, 255, 255))


def align(base: Image.Image, cell: Image.Image, guess, use_eyes: bool):
    """Best (scale, tx, ty) for `cell` on `base`, comparing the face around the eyes and nose."""
    b = arr(base)
    x0, y0, x1, y1 = 600, 280, 940, 560
    yy, xx = np.mgrid[y0:y1, x0:x1]
    keep = ((xx - MOUTH_C[0]) / 75) ** 2 + ((yy - MOUTH_C[1] - 6) / 52) ** 2 > 1  # not the mouth
    if not use_eyes:  # blinking face: compare only the nose, cheeks and face outline
        for bx0, by0, bx1, by1 in EYE_BOXES:
            keep &= ~((xx >= bx0 - 10) & (xx <= bx1 + 10) & (yy >= by0 - 20) & (yy <= by1 + 10))
    s0, tx0, ty0 = guess
    best = None
    for s in np.arange(s0 - 0.12, s0 + 0.121, 0.02):
        for dy in range(-16, 17, 4):
            for dx in range(-16, 17, 4):
                tx, ty = tx0 + dx, ty0 + dy
                c = arr(place(cell, s, tx, ty, base.size))
                d = np.abs(b[y0:y1, x0:x1] - c[y0:y1, x0:x1])[keep].mean()
                if best is None or d < best[0]:
                    best = (d, s, tx, ty)
    _, s, tx0, ty0 = best
    for dy in range(-4, 5):  # fine tune
        for dx in range(-4, 5):
            tx, ty = tx0 + dx, ty0 + dy
            c = arr(place(cell, s, tx, ty, base.size))
            d = np.abs(b[y0:y1, x0:x1] - c[y0:y1, x0:x1])[keep].mean()
            if d < best[0]:
                best = (d, s, tx, ty)
    return best


def squash_mouth(layer: Image.Image, f: float) -> Image.Image:
    """Mouth opened less: squash the mouth area vertically from the upper lip, filling below with skin."""
    if f >= 0.999:
        return layer
    x0, y0, x1, y1 = MOUTH_BOX
    top = y0 + 10  # roughly the upper lip
    patch = layer.crop((x0, top, x1, y1 + 14))
    h = patch.height
    small = patch.resize((patch.width, max(1, round(h * f))), Image.LANCZOS)
    out = layer.copy()
    skin = layer.getpixel((x0 - 8, MOUTH_C[1] + 18))  # plain skin just left of the mouth
    out.paste(Image.new("RGB", patch.size, skin), (x0, top))
    out.paste(small, (x0, top))
    return out


def skin_colour(img: Image.Image) -> np.ndarray:
    """Plain skin around the mouth (median of light, warm pixels in a ring around it)."""
    a = arr(img)
    x0, y0, x1, y1 = MOUTH_BOX
    ring = np.concatenate([a[y0 - 20:y1 + 20, x0 - 30:x0 - 8].reshape(-1, 3), a[y0 - 20:y1 + 20, x1 + 8:x1 + 30].reshape(-1, 3)])
    ok = ring[(ring[:, 0] > 225) & (ring[:, 0] - ring[:, 2] > 10)]
    return np.median(ok if len(ok) else ring, axis=0)


def mouth_blob(img: Image.Image, skin: np.ndarray, grow: int = 3) -> Image.Image:
    """Soft mask of the mouth itself: the pixels that are not skin and are connected to the
    middle of the mouth. Faint lines that are not connected to it (chin creases, dimples)
    are left out, so they never flash under the mouth."""
    x0, y0, x1, y1 = MOUTH_BOX
    a = arr(img)
    d = np.sqrt(((a - skin) ** 2).sum(axis=2))
    box = np.zeros(d.shape, bool)
    box[y0 - 6:y1 + 10, x0 - 14:x1 + 14] = True
    m = Image.fromarray(((d > 28) & box).astype(np.uint8) * 255, "L")
    # seed: the non-skin pixel nearest the mouth centre
    ys, xs = np.nonzero(np.asarray(m) == 255)
    if not len(ys):
        return Image.new("L", img.size, 0)
    k = np.argmin((xs - MOUTH_C[0]) ** 2 + (ys - MOUTH_C[1]) ** 2)
    m = m.copy()
    ImageDraw.floodfill(m, (int(xs[k]), int(ys[k])), 128)
    blob = Image.fromarray((np.asarray(m) == 128).astype(np.uint8) * 255, "L")
    return blob.filter(ImageFilter.MaxFilter(2 * grow + 1)).filter(ImageFilter.GaussianBlur(1.5))


def mouthless(base: Image.Image, skin: np.ndarray) -> Image.Image:
    """The portrait with its own (smiling) mouth painted over with skin."""
    blob = mouth_blob(base, skin, grow=4).filter(ImageFilter.GaussianBlur(2))
    out = base.copy()
    out.paste(Image.new("RGB", base.size, tuple(int(v) for v in skin)), (0, 0), blob)
    return out


def main() -> None:
    base = Image.open(SRC / "base.png").convert("RGB")
    chart = Image.open(SRC / "chart.png").convert("RGB")

    # first guess from the eye positions measured on the あ cell (eyes at 125,232 / 216,232)
    s_guess = (EYE_R[0] - EYE_L[0]) / (216 - 125)
    mouths = {"closed": base}
    fits = {}
    skin = skin_colour(base)
    blank = mouthless(base, skin)
    cache = SRC / "fits.json"  # alignment takes minutes: keep the result
    saved = json.loads(cache.read_text()) if cache.exists() else {}
    for i, v in enumerate(VOWELS):
        cx0, cx1 = COLS[i]
        cell = chart.crop((cx0, TOP[0], cx1, TOP[1]))
        ex = 125 + (LABEL_X[i] - LABEL_X[0]) - cx0  # left eye x inside the cell
        guess = (s_guess, EYE_L[0] - s_guess * ex, EYE_L[1] - s_guess * (232 - TOP[0]))
        d, s, tx, ty = saved[v] if v in saved else align(base, cell, guess, use_eyes=True)
        fits[v] = (s, tx, ty)
        saved[v] = (d, s, tx, ty)
        print(f"mouth {v}: scale {s:.2f} at {tx:.0f},{ty:.0f} (diff {d:.1f})", flush=True)
        layer = place(cell, s, tx, ty + MOUTH_SHIFT, base.size)
        full = blank.copy()
        full.paste(layer, (0, 0), ellipse_mask(base.size, MOUTH_BOX, 7))
        for k, f in enumerate(LEVELS, 1):
            sq = squash_mouth(full, f)
            img = blank.copy()
            img.paste(sq, (0, 0), mouth_blob(sq, skin))  # only the mouth, not stray lines around it
            mouths[f"{v}{k}"] = img

    # blinking: the 目閉じ cell, aligned with the average scale of the vowel cells
    cx0, cx1 = COLS[4]
    cell = chart.crop((cx0, BOTTOM[0], cx1, BOTTOM[1]))
    s_avg = float(np.mean([f[0] for f in fits.values()]))
    s_o, tx_o, ty_o = fits["o"]
    # the cells sit at the same place under their labels, so start from the お cell's fit
    guess = (s_avg, tx_o, ty_o)
    d, s, tx, ty = saved["blink"] if "blink" in saved else align(base, cell, guess, use_eyes=False)
    saved["blink"] = (d, s, tx, ty)
    cache.write_text(json.dumps(saved))
    print(f"blink: scale {s:.2f} at {tx:.0f},{ty:.0f} (diff {d:.1f})", flush=True)
    blink = place(cell, s, tx, ty, base.size)
    eyes_mask = Image.new("L", base.size, 0)
    for box in EYE_BOXES:
        eyes_mask.paste(ellipse_mask(base.size, box, 6), (0, 0), ellipse_mask(base.size, box, 6))

    for f in DIR.glob("*_*.png"):
        f.unlink()
    for name, img in mouths.items():
        for eyes in ("open", "closed"):
            im = img.copy()
            if eyes == "closed":
                im.paste(blink, (0, 0), eyes_mask)
            im.crop(CROP).resize(OUT_SIZE, Image.LANCZOS).save(DIR / f"{eyes}_{name}.png")
    print(f"wrote {2 * len(mouths)} sprites -> {DIR.relative_to(ROOT)}")


if __name__ == "__main__":
    main()
