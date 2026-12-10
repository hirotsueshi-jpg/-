"""Test version of the Shorts video with a talking newscaster character.

Layout (1080x1920): slide card on top, subtitles in the middle, and the
character at the bottom. Her mouth follows the narration: VOICEVOX's
audio_query gives every mora's vowel and length, so the mouth shape
(a/i/u/e/o/closed) is switched in sync with the voice. She blinks now and then.

Used by make_video.py for the daily Shorts when config video.format is "avatar".
Run on its own, it is a trial: it writes build/video/test-avatar-<date>.mp4 only.

  python scripts/avatar_video.py --post 2026-12-02          # needs ANTHROPIC_API_KEY + VOICEVOX
  python scripts/avatar_video.py --post 2026-12-02 --mock   # no API / no TTS (silent, guessed mouth)
  python scripts/avatar_video.py --post 2026-12-02 --saved  # reuse that day's saved script (data/videos/)
"""

import json
import os
import random
import subprocess
import sys
import urllib.parse
import urllib.request
import wave
from pathlib import Path

from PIL import Image, ImageDraw, ImageFilter

sys.path.insert(0, os.path.dirname(__file__))
import make_video as mv  # noqa: E402

W, H = 1080, 1920
FPS = 30
AV = mv.avatar_cfg()
SPRITES = mv.ROOT / AV.get("sprites", "assets/avatar")  # each caster has her own folder of sprites
# The caster sits in a white frame with the same margin on every side, centred in the space
# between the subtitles (they end at y=1038 at most) and the bottom of the screen.
CAPTION_BOTTOM = 1038
BG, CARD = mv.BG, mv.CARD
LEVELS = 5
SCALE = 0.75  # on-screen size of the caster (1.0 = the 3x sprites as built)
BAND_TOP = 1100  # the studio set starts here and runs to the bottom of the screen, edge to edge
DESK_H = 120     # the news desk in front of the caster
CASTER_TOP = 24  # her head starts this far below the top of the set (the desk covers her chest)


# ---------- voice with timing ----------

def speaker_id(name: str, style: str) -> int:
    with urllib.request.urlopen(f"{mv.VOICEVOX}/speakers", timeout=30) as r:
        speakers = json.load(r)
    for sp in speakers:
        if sp["name"] == name:
            for st in sp["styles"]:
                if st["name"] == style:
                    return st["id"]
            return sp["styles"][0]["id"]
    print(f"warn: speaker {name!r} not found; using {speakers[0]['name']}", file=sys.stderr)
    return speakers[0]["styles"][0]["id"]


def tts_with_mouth(text: str, speaker: int) -> tuple[bytes, list[tuple[float, float, str]]]:
    """Synthesize `text` and return (pcm, [(start, end, mouth)]) with times in seconds."""
    q = urllib.parse.urlencode({"text": mv.spoken(text), "speaker": speaker})
    req = urllib.request.Request(f"{mv.VOICEVOX}/audio_query?{q}", method="POST")
    with urllib.request.urlopen(req, timeout=120) as r:
        query = json.load(r)
    query["speedScale"] = AV.get("speed", mv.VCFG.get("speed", 1.1))
    query["outputSamplingRate"] = mv.RATE
    query["outputStereo"] = False
    req = urllib.request.Request(
        f"{mv.VOICEVOX}/synthesis?speaker={speaker}", data=json.dumps(query).encode(),
        headers={"Content-Type": "application/json"}, method="POST",
    )
    with urllib.request.urlopen(req, timeout=300) as r:
        audio = mv.pcm(r.read())
    return audio, mouth_timeline(query)


def mouth_timeline(query: dict) -> list[tuple[float, float, str]]:
    """Mouth shape per mora from VOICEVOX's audio_query (lengths are before speedScale)."""
    speed = query.get("speedScale", 1.0) or 1.0
    t = query.get("prePhonemeLength", 0.1) / speed
    marks = []
    for phrase in query["accent_phrases"]:
        for mora in phrase["moras"]:
            c = (mora.get("consonant_length") or 0) / speed
            v = (mora.get("vowel_length") or 0) / speed
            vowel = (mora.get("vowel") or "").lower()  # voiceless vowels come in upper case
            shape = vowel if vowel in ("a", "i", "u", "e", "o") else "n"  # N (ん), cl (っ) -> closed
            if mora.get("consonant") in ("m", "b", "p"):  # the lips close for m/b/p
                marks.append((t, t + c, "n"))
                marks.append((t + c, t + c + v, shape))
            else:
                marks.append((t, t + c + v, shape))
            t += c + v
        pause = phrase.get("pause_mora")
        if pause:
            t += (pause.get("vowel_length") or 0) / speed
    return marks


def guessed_mouth(text: str, dur: float) -> list[tuple[float, float, str]]:
    """For --mock: no timing info, so open and close the mouth at a natural pace."""
    rnd = random.Random(text)
    n = max(1, len(text))
    step = dur / n
    return [(i * step, (i + 1) * step, "n" if ch in "、。！？" else rnd.choice("aiueo")) for i, ch in enumerate(text)]


# ---------- drawing ----------

def cutout_alpha(im: Image.Image, white: int = 218) -> tuple[Image.Image, Image.Image]:
    """Cut the caster out of the picture's white background.

    Returns (alpha, filler):
      alpha  - 0 where the white background is: white touching the top/left/right edge, and
               large white gaps enclosed by hair at the far left/right
      filler - small white areas enclosed at the sides (e.g. inside the ear), painted with the
               skin colour next to them, so no studio blue shows through
    The blouse, the whites of the eyes and the earrings are in the middle or tiny and stay as they are.
    `white`: how light a pixel must be to count as background. A caster in a light jacket needs a
    higher value (video.avatar.casters.<name>.cutout_white), or her shoulders are cut out too."""
    import numpy as np

    rgb = np.asarray(im.convert("RGB"))
    a = rgb.astype(np.int16)
    near = (a.min(axis=2) > white) & ((a.max(axis=2) - a.min(axis=2)) < 16)
    m = Image.fromarray((near * 255).astype(np.uint8), "L").copy()  # copy: fromarray memory is read-only
    w, h = m.size
    for p in [(x, 0) for x in range(0, w, 4)] + [(0, y) for y in range(0, h, 4)] + [(w - 1, y) for y in range(0, h, 4)]:
        if m.getpixel(p) == 255:
            ImageDraw.floodfill(m, p, 128)
    filler = np.zeros((h, w, 4), dtype=np.uint8)
    ys, xs = np.nonzero(np.asarray(m) == 255)
    for y, x in zip(ys[::5], xs[::5]):
        if m.getpixel((int(x), int(y))) != 255:
            continue
        ImageDraw.floodfill(m, (int(x), int(y)), 64)
        comp = np.asarray(m) == 64
        cols = np.nonzero(comp)[1]
        side = cols.mean() < 0.2 * w or cols.mean() > 0.8 * w
        if side and cols.size > 600:  # a big gap at the edge of the picture: background
            ImageDraw.floodfill(m, (int(x), int(y)), 128)
        elif side and cols.size > 25:  # a small white area (e.g. part of the ear): paint it skin-coloured
            grown = np.asarray(Image.fromarray(comp.astype(np.uint8) * 255).filter(ImageFilter.MaxFilter(15))) > 0
            ring = rgb[grown & ~comp & ~near].astype(np.int16)
            skin = ring[(ring[:, 0] > 215) & (ring[:, 1] > 165) & (ring[:, 2] > 140) & (ring[:, 0] - ring[:, 2] > 15)]
            colour = np.median(skin, axis=0) if len(skin) else np.array([250, 222, 205])
            filler[comp] = (*colour.astype(np.uint8), 255)
            ImageDraw.floodfill(m, (int(x), int(y)), 200)
        else:
            ImageDraw.floodfill(m, (int(x), int(y)), 200)
    alpha = Image.fromarray(np.where(np.asarray(m) == 128, 0, 255).astype(np.uint8)).copy()
    alpha = alpha.filter(ImageFilter.MinFilter(3)).filter(ImageFilter.GaussianBlur(1.2))
    fill = Image.fromarray(filler, "RGBA").filter(ImageFilter.GaussianBlur(0.8))
    return alpha, fill


def studio_set(width: int, height: int) -> tuple[Image.Image, Image.Image]:
    """(backdrop, desk) for a news-studio look: deep blue wall with a soft spotlight behind the
    caster, glowing bokeh lights and screen panels; a desk with a light edge and a red stripe."""
    import numpy as np

    y = np.linspace(0, 1, height)[:, None]
    x = np.linspace(-1, 1, width)[None, :]
    top, mid, bot = np.array([10, 22, 54]), np.array([24, 52, 110]), np.array([8, 16, 40])
    t = np.clip(y * 1.6, 0, 1)[..., None]
    base = np.where(y[..., None] < 0.6, top + (mid - top) * t, mid + (bot - mid) * np.clip((y[..., None] - 0.6) / 0.4, 0, 1))
    glow = np.exp(-((x / 0.55) ** 2 + ((y - 0.45) / 0.45) ** 2))[..., None]  # spotlight behind her
    img = np.clip(base + glow * np.array([40, 70, 110]), 0, 255).astype(np.uint8)
    back = Image.fromarray(np.broadcast_to(img, (height, width, 3)).copy())

    # screen panels on the wall (left and right)
    d = ImageDraw.Draw(back, "RGBA")
    for x0 in (40, width - 260):
        d.rounded_rectangle((x0, 60, x0 + 220, 330), radius=14, fill=(70, 130, 220, 40), outline=(140, 190, 255, 90), width=2)
        for k in range(4):
            d.rectangle((x0 + 24, 100 + k * 52, x0 + 196 - k * 30, 118 + k * 52), fill=(160, 205, 255, 45))
    # bokeh lights
    rnd = random.Random(7)
    bokeh = Image.new("RGBA", (width, height), (0, 0, 0, 0))
    bd = ImageDraw.Draw(bokeh)
    for _ in range(26):
        r = rnd.randint(10, 34)
        cx, cy = rnd.randint(0, width), rnd.randint(0, int(height * 0.7))
        bd.ellipse((cx - r, cy - r, cx + r, cy + r), fill=(170, 210, 255, rnd.randint(25, 60)))
    back.paste(bokeh.filter(ImageFilter.GaussianBlur(3)), (0, 0), bokeh.filter(ImageFilter.GaussianBlur(3)))

    # news desk (drawn in front of the caster)
    desk = Image.new("RGBA", (width, DESK_H), (0, 0, 0, 0))
    dd = ImageDraw.Draw(desk)
    for i in range(DESK_H):  # vertical gradient, darker toward the bottom
        c = int(60 - 40 * i / DESK_H)
        dd.line((0, i, width, i), fill=(c, c + 8, c + 30, 255))
    dd.rectangle((0, 0, width, 6), fill=(210, 225, 245, 255))       # light on the desk edge
    dd.rectangle((0, 22, width, 30), fill=mv.ACCENT + (255,))         # red stripe
    dd.text((width // 2, 74), mv.CONFIG["site_title"], font=mv.font(38), fill=(235, 240, 250), anchor="mm")
    return back, desk


def load_sprites() -> dict[tuple[str, str], Image.Image]:
    """{(eyes, mouth): the studio set with the caster in it}; mouth is "closed" or vowel+level."""
    files = sorted(SPRITES.glob("*_*.png"))
    first = Image.open(next(f for f in files if f.stem == "open_closed")).convert("RGB")
    alpha, filler = cutout_alpha(first, AV.get("cutout_white", 218))  # same for all sprites: only the mouth and eyes differ
    size = (round(first.width * SCALE), round(first.height * SCALE))
    alpha = alpha.resize(size, Image.LANCZOS)
    filler = filler.resize(size, Image.LANCZOS)
    back, desk = studio_set(W, H - BAND_TOP)
    out = {}
    for f in files:
        eyes, mouth = f.stem.split("_", 1)
        im = Image.open(f).convert("RGB").resize(size, Image.LANCZOS)
        im.paste(filler, (0, 0), filler)  # skin colour in small white areas such as inside the ear
        band = back.copy()
        band.paste(im, ((W - im.width) // 2, CASTER_TOP), alpha)  # she sits behind the desk
        band.paste(desk, (0, band.height - DESK_H), desk)
        out[(eyes, mouth)] = band.convert("RGBA")
    return out


def frame_mouths(timeline, audio: bytes, total: float, use_mock: bool) -> list[str]:
    """Mouth sprite for every frame. Calm on purpose (not "paku-paku"):
    - the vowel picks the shape, but a shape is held for at least HOLD frames
    - the loudness picks how wide (1-MAX_LEVEL), changing by 1 level per frame
    - short gaps inside a sentence do not close the mouth"""
    import numpy as np

    HOLD = 4       # frames a mouth shape stays before it may change (~0.13 s)
    MAX_LEVEL = 4  # leave out the widest drawing
    GAP = 4        # silence shorter than this many frames keeps the mouth slightly open

    pcm = np.frombuffer(audio, dtype=np.int16).astype(np.float32)
    per = mv.RATE // FPS
    n = int(total * FPS) + 1
    rms = np.array([np.sqrt(np.mean(pcm[i * per:(i + 1) * per] ** 2)) if (i + 1) * per <= len(pcm) else 0.0
                    for i in range(n)])
    loud = np.percentile(rms[rms > 0], 90) if (rms > 0).any() else 1.0

    # raw vowel per frame ("" = silence / ん)
    raw, seg = [], 0
    for fi in range(n):
        now = fi / FPS
        while seg < len(timeline) - 1 and now >= timeline[seg]["end"]:
            seg += 1
        v = next((m for a, e, m in timeline[seg]["marks"] if a <= now < e), "n")
        raw.append(v if v in ("a", "i", "u", "e", "o") else "")
    # fill short gaps so the mouth does not snap shut between syllables
    i = 0
    while i < n:
        if raw[i] == "":
            j = i
            while j < n and raw[j] == "":
                j += 1
            if 0 < i and j < n and j - i < GAP:
                for k in range(i, j):
                    raw[k] = raw[i - 1]
            i = j
        else:
            i += 1

    out, level, vowel, held = [], 0, "a", HOLD
    for fi in range(n):
        v = raw[fi]
        if v and v != vowel and held >= HOLD:
            vowel, held = v, 0
        held += 1
        if v:
            target = 2 if use_mock else int(np.clip(np.ceil(rms[fi] / loud * MAX_LEVEL), 1, MAX_LEVEL))
        else:
            target = 0
        level += int(np.clip(target - level, -1, 1))
        out.append("closed" if level <= 0 else f"{vowel}{level}")
    return out


def base_frame(slide: dict, date: str, index: int, total: int, caption: str) -> Image.Image:
    img = Image.new("RGB", (W, H), BG)
    d = ImageDraw.Draw(img)
    f = mv.font
    d.rectangle([0, 0, W, 16], fill=mv.ACCENT)
    d.text((mv.M, 60), mv.CONFIG["site_title"], font=f(34), fill=mv.MUTED)
    d.text((W - 140, 60), date.replace("-", "."), font=f(32), fill=mv.MUTED, anchor="ra")

    # slide card
    top, bottom = 140, 850
    d.rounded_rectangle([50, top, W - 50, bottom], radius=36, fill=CARD)
    kind = slide["kind"]
    if kind == "opening":
        d.text((W // 2, top + 50), "今日の労働ニュース", font=f(50), fill=mv.ACCENT, anchor="mt")
        hook = slide["heading"] if slide["heading"] != "今日のトピック" else ""
        y = top + 140
        if hook:
            y = mv.centered(d, mv.wrap(d, hook, f(104), W - 180)[:2], f(104), y, 130, mv.FG) + 30
        for n, t in enumerate(slide["points"][:3], 1):
            d.text((110, y), f"{n}", font=f(54), fill=mv.ACCENT)
            d.text((180, y), mv.wrap(d, t, f(54), W - 280)[0], font=f(54), fill=mv.FG)
            y += 82
    elif kind == "ending":
        end = mv.VCFG.get("ending") or {}
        d.text((W // 2, top + 110), slide["heading"], font=f(88), fill=mv.FG, anchor="mt")
        d.text((W // 2, top + 240), end.get("sub", ""), font=f(46), fill=mv.ACCENT, anchor="mt")
        # how to get to the site: links in a Short are not clickable, so point to the channel profile
        guide = end.get("site_guide", "")
        if guide:
            gy = top + 380
            gf = f(44)
            gw = d.textlength(guide, font=gf)
            d.rounded_rectangle([W // 2 - gw / 2 - 36, gy - 16, W // 2 + gw / 2 + 36, gy + 72], radius=44, fill=(255, 255, 255))
            d.text((W // 2, gy + 28), guide, font=gf, fill=mv.BG, anchor="mm")
        search = end.get("search_guide", "")
        if search:
            d.text((W // 2, top + 500), search, font=f(44), fill=mv.FG, anchor="mt")
        credit = AV.get("credit", "")
        if credit:
            d.text((W // 2, bottom - 70), credit, font=f(32), fill=mv.MUTED, anchor="mt")
    else:
        label = slide["label"] or "ニュース"
        lf = f(42)
        lw = d.textlength(label, font=lf)
        d.rounded_rectangle([100, top + 50, 100 + lw + 60, top + 126], radius=38, fill=mv.ACCENT)
        d.text((130, top + 88), label, font=lf, fill=(255, 255, 255), anchor="lm")
        d.text((W - 110, top + 88), f"{index}/{total}", font=f(40), fill=mv.MUTED, anchor="rm")
        y = top + 170
        for line in mv.wrap(d, slide["heading"], f(76), W - 220)[:3]:
            d.text((100, y), line, font=f(76), fill=mv.FG)
            y += 100
        y += 20
        for p in slide["points"][:2]:
            d.ellipse([104, y + 22, 126, y + 44], fill=mv.ACCENT)
            for line in mv.wrap(d, p, f(52), W - 290)[:2]:
                d.text((150, y), line, font=f(52), fill=mv.FG)
                y += 70
            y += 16

    # subtitles
    if caption:
        cf = f(50)
        lines = mv.wrap(d, caption, cf, W - 200)[:2]
        ct = 870
        d.rounded_rectangle([60, ct, W - 60, ct + 36 + len(lines) * 66], radius=24, fill=(0, 0, 0))
        mv.centered(d, lines, cf, ct + 18, 66, (255, 235, 120))
    return img


# ---------- main ----------

def render(script: dict, date: str, mp4: Path, use_mock: bool) -> tuple[float, list[tuple[float, float, str]]]:
    """Make the caster video for `script` into `mp4`. Returns (seconds, captions)."""
    speaker = None if use_mock else speaker_id(AV.get("speaker", "四国めたん"), AV.get("style", "ノーマル"))

    # 1) audio + timeline of (start, end, slide index, sentence, mouth marks)
    audio, timeline, captions, t = b"", [], [], 0.0
    news_total = sum(1 for s in script["slides"] if s["kind"] == "news")
    n = 0
    for si, slide in enumerate(script["slides"]):
        if slide["kind"] == "news":
            n += 1
        sents = mv.sentences(slide["narration"]) or [""]
        for j, sent in enumerate(sents):
            if use_mock:
                clip = mv.silence(len(sent) / 6.5)
                marks = guessed_mouth(sent, len(clip) / 2 / mv.RATE)
            else:
                clip, marks = tts_with_mouth(sent, speaker) if sent else (b"", [])
            lead = 0.3 if j == 0 else 0.0
            tail = 0.5 if j == len(sents) - 1 else 0.25
            dur = len(clip) / 2 / mv.RATE
            start = t + lead
            if sent:
                captions.append((start, start + dur, sent))
            timeline.append({"start": t, "end": t + lead + dur + tail, "slide": si, "n": n, "sent": sent,
                             "marks": [(start + a, start + b, m) for a, b, m in marks]})
            audio += mv.silence(lead) + clip + mv.silence(tail)
            t += lead + dur + tail

    mp4.parent.mkdir(parents=True, exist_ok=True)
    wav = mp4.with_suffix(".wav")
    with wave.open(str(wav), "wb") as w:
        w.setnchannels(1)
        w.setsampwidth(2)
        w.setframerate(mv.RATE)
        w.writeframes(audio)

    # 2) frames, piped straight into ffmpeg
    sprites = load_sprites()
    sw = next(iter(sprites.values())).width
    sx = (W - sw) // 2
    sh = next(iter(sprites.values())).height
    sy = BAND_TOP
    mouths = frame_mouths(timeline, audio, t, use_mock)
    rnd = random.Random(1)
    blinks, b = [], 1.5
    while b < t:  # blink every 2.5-5 s for 0.12 s
        blinks.append((b, b + 0.12))
        b += rnd.uniform(2.5, 5.0)

    ff = subprocess.Popen(
        ["ffmpeg", "-y", "-loglevel", "error", "-f", "rawvideo", "-pix_fmt", "rgb24", "-s", f"{W}x{H}", "-r", str(FPS),
         "-i", "-", "-i", str(wav), "-c:v", "libx264", "-preset", "veryfast", "-crf", "22", "-pix_fmt", "yuv420p",
         "-c:a", "aac", "-b:a", "160k", "-ar", "48000", "-shortest", "-movflags", "+faststart", str(mp4)],
        stdin=subprocess.PIPE,
    )
    cache: dict[int, Image.Image] = {}
    seg = 0
    for fi in range(int(t * FPS) + 1):
        now = fi / FPS
        while seg < len(timeline) - 1 and now >= timeline[seg]["end"]:
            seg += 1
        cur = timeline[seg]
        if seg not in cache:
            cache.clear()
            cache[seg] = base_frame(script["slides"][cur["slide"]], date, cur["n"], news_total, cur["sent"])
        eyes = "closed" if any(a <= now < e for a, e in blinks) else "open"
        frame = cache[seg].copy()
        sp = sprites[(eyes, mouths[fi])]
        frame.paste(sp, (sx, sy), sp)
        ff.stdin.write(frame.tobytes())
    ff.stdin.close()
    if ff.wait() != 0:
        raise SystemExit("ffmpeg failed")
    wav.unlink()
    return t, captions


def main() -> None:
    """Trial run: make build/video/test-avatar-<date>.mp4 for one post (nothing else is written)."""
    use_mock = "--mock" in sys.argv
    date = sys.argv[sys.argv.index("--post") + 1]
    post = mv.read_post(mv.POSTS / f"{date}.md")
    post["slug"] = date
    saved = mv.ROOT / "data" / "videos" / f"{date}.json"
    if "--saved" in sys.argv and saved.exists():  # the script already used for that day's Short
        script = json.loads(saved.read_text(encoding="utf-8"))
        # the saved file keeps only heading + narration: rebuild the rest (slide bullets are left out)
        sl = script["slides"]
        for i, x in enumerate(sl):
            x["kind"] = "opening" if i == 0 else "ending" if i == len(sl) - 1 else "news"
            x.setdefault("label", "労働ニュース" if i == 0 else "")
            x.setdefault("points", [y["heading"] for y in sl[1:-1]] if i == 0 else [])
    else:
        script = mv.with_fixed_ending(mv.mock_script(post) if use_mock else mv.write_script(post), "shorts_narration")
    mp4 = mv.OUT / f"test-avatar-{date}.mp4"
    t, captions = render(script, post["date"], mp4, use_mock)
    print(f"made {mp4.relative_to(mv.ROOT)}: {t:.0f} sec, {len(captions)} sentences")


if __name__ == "__main__":
    main()
