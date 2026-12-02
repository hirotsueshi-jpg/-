"""Build the lip-sync sprites from a 4-panel character sheet (side by side):

  1. mouth closed, smiling   -> base picture (mouth "n")
  2. mouth wide open         -> mouth for a / i / e
  3. mouth small and round   -> mouth for u / o
  4. eyes closed             -> blink

The four pictures are not perfectly aligned, so only the mouth and the eyes are
cut out of pictures 2-4, aligned to picture 1, and blended in with soft edges.
The body and hair always come from picture 1, so nothing jitters while talking.

Writes assets/avatar/<eyes>_<mouth>.png (eyes: open/closed, mouth: n/a/i/u/e/o)
and assets/avatar/bg.json (the sheet's background colour, used for the video).

  python scripts/avatar/build_from_sheet.py assets/avatar/source/sheet.png
"""

import json
import sys
from pathlib import Path

from PIL import Image, ImageChops, ImageDraw, ImageFilter, ImageStat

ROOT = Path(__file__).resolve().parents[2]
OUT = ROOT / "assets" / "avatar"

# Regions in picture 1 (panel coordinates), read from regions.json next to the sheet:
#   face (to find each picture's overall offset), mouth, eyes (both, for alignment),
#   eye_left / eye_right (each eye, for pasting; keeps the bangs untouched)
MOUTH = EYES = EYE_L = EYE_R = FACE = None


def diff(a: Image.Image, b: Image.Image, box) -> float:
    return ImageStat.Stat(ImageChops.difference(a.crop(box), b.crop(box)).convert("L")).mean[0]


def shift(img: Image.Image, dx: int, dy: int) -> Image.Image:
    return img.transform(img.size, Image.AFFINE, (1, 0, dx, 0, 1, dy), resample=Image.BICUBIC)


def best_offset(base, other, box, around=(0, 0), radius=24, step=1):
    cx, cy = around
    return min(
        ((diff(base, shift(other, cx + dx, cy + dy), box), cx + dx, cy + dy)
         for dx in range(-radius, radius + 1, step) for dy in range(-radius, radius + 1, step)),
    )[1:]


def ring(box, pad=28):
    """The area around a region (cheeks/chin), used to align that region."""
    x0, y0, x1, y1 = box
    return (x0 - pad, y0 - pad, x1 + pad, y1 + pad)


def soft_mask(size, box, feather=14, solid=False):
    """An oval mask over `box`. With solid=True the whole box is opaque and only the rim is softened."""
    m = Image.new("L", size, 0)
    x0, y0, x1, y1 = box
    inset = 0 if solid else feather
    ImageDraw.Draw(m).ellipse((x0 + inset, y0 + inset, x1 - inset, y1 - inset), fill=255)
    return m.filter(ImageFilter.GaussianBlur(feather))


def main() -> None:
    global MOUTH, EYES, EYE_L, EYE_R, FACE
    sheet_path = Path(sys.argv[1])
    r = json.loads((sheet_path.parent / "regions.json").read_text(encoding="utf-8"))
    FACE, MOUTH, EYES, EYE_L, EYE_R = (tuple(r[k]) for k in ("face", "mouth", "eyes", "eye_left", "eye_right"))
    sheet = Image.open(sheet_path).convert("RGB")
    pw = sheet.width // 4
    P = [sheet.crop((i * pw, 0, (i + 1) * pw, sheet.height)) for i in range(4)]
    base = P[0]

    patches = {}
    for i, name, box in ((1, "wide", MOUTH), (2, "round", MOUTH), (3, "blink", EYES)):
        coarse = best_offset(base, P[i], FACE, radius=24, step=3)
        fine = best_offset(base, P[i], ring(box), around=coarse, radius=4)
        patches[name] = (shift(P[i], *fine), box)
        print(f"picture {i + 1} ({name}): offset {fine}")

    def compose(eyes: str, mouth: str) -> Image.Image:
        img = base.copy()
        if eyes == "closed":
            src, _ = patches["blink"]
            for box in (EYE_L, EYE_R):
                img.paste(src, (0, 0), soft_mask(img.size, box, feather=4, solid=True))
        if mouth in ("a", "i", "e"):
            src, box = patches["wide"]
            img.paste(src, (0, 0), soft_mask(img.size, box, feather=5, solid=True))
        elif mouth in ("u", "o"):
            src, box = patches["round"]
            img.paste(src, (0, 0), soft_mask(img.size, box, feather=5, solid=True))
        # fade the picture's edges so it blends into the video background
        edge = Image.new("L", img.size, 0)
        ImageDraw.Draw(edge).rectangle((60, 40, img.width - 60, img.height + 100), fill=255)
        out = img.convert("RGBA")
        out.putalpha(edge.filter(ImageFilter.GaussianBlur(30)))
        return out

    OUT.mkdir(parents=True, exist_ok=True)
    for f in OUT.glob("*.png"):
        f.unlink()
    for eyes in ("open", "closed"):
        for mouth in ("n", "a", "i", "u", "e", "o"):
            compose(eyes, mouth).save(OUT / f"{eyes}_{mouth}.png")
    corners = [base.getpixel(p) for p in ((4, 4), (base.width - 5, 4), (4, base.height // 2), (base.width - 5, base.height // 2))]
    bg = [round(sum(c[k] for c in corners) / len(corners)) for k in range(3)]
    (OUT / "bg.json").write_text(json.dumps({"bg": bg}), encoding="utf-8")
    print(f"wrote 12 sprites and bg {bg} -> {OUT.relative_to(ROOT)}")


if __name__ == "__main__":
    main()
