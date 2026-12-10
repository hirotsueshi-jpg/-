"""Make the channel's "site guide" video (horizontal, about 1 minute) with the caster.

Shorts cannot carry clickable links, so every Short links (as its "related video") to this
long-form video, whose description starts with a clickable link to the site.
It must be horizontal: a vertical video under 3 minutes would be treated as a Short.

Layout (1920x1080): the studio set fills the screen; a slide card on the left (with the
subtitles at its bottom), the caster on the right behind the news desk.

Outputs (the same places as the other videos, so upload / release / notification work as usual):
  build/video/guide.mp4 / .srt / -youtube.md / -thumb.png
  data/videos/guide.json (format "long"; the YouTube URL is added after upload)
  build/video/made.txt   ("guide" appended)

  python scripts/make_guide_video.py           # needs VOICEVOX (no Claude API: the script is fixed)
  python scripts/make_guide_video.py --mock    # no TTS
"""

import json
import os
import random
import subprocess
import sys
import wave

from PIL import Image, ImageDraw

sys.path.insert(0, os.path.dirname(__file__))
import avatar_video as av  # noqa: E402
import make_video as mv  # noqa: E402
import make_weekly_video as wk  # noqa: E402

W, H = 1920, 1080
SLUG = "guide"
CASTER_SCALE = 0.8
SITE = mv.CONFIG["base_url"].rstrip("/") + "/"

SLIDES = [
    {"heading": "労働組合ニュースまとめへようこそ", "points": [],
     "narration": "こんにちは。労働組合ニュースまとめです。このチャンネルと、ニュースサイトのご案内をします。"},
    {"heading": "毎朝、働く人に大事なニュースを",
     "points": ["賃金・労働時間・雇用・職場の安全", "連合や産業別労働組合の動き", "厚生労働省などの公式発表も確認"],
     "narration": "毎朝、働き方や労働組合に関するニュースの中から、現場で働く人に影響の大きいものを選んで、"
                  "わかりやすくまとめています。連合や産業別労働組合、厚生労働省の発表も確認しています。"},
    {"heading": "サイトで読めること",
     "points": ["その日のニュースのまとめ", "給料や働き方に何が起きるかの解説", "元の記事や公式発表へのリンク"],
     "narration": "サイトでは、その日のニュースのまとめと、給料や働き方に何が起きるかの解説を読めます。"
                  "元の記事や公式発表へのリンクも付けています。"},
    {"heading": "サイトへの行き方",
     "points": ["この動画の説明欄のリンクから", "「労働組合ニュースまとめ」で検索"],
     "narration": "サイトへは、この動画の説明欄のリンクから行けます。労働組合ニュースまとめ、で検索しても見つかります。"},
    {"heading": "チャンネル登録を", "points": [], "kind": "ending",
     "narration": (mv.VCFG.get("ending") or {}).get("weekly_narration", "チャンネル登録、お願いします。")},
]


def caster_sprites() -> dict[tuple[str, str], Image.Image]:
    """The caster cut out of her white background (RGBA), sized for the right side of the screen."""
    files = sorted(av.SPRITES.glob("*_*.png"))
    first = Image.open(next(f for f in files if f.stem == "open_closed")).convert("RGB")
    alpha, filler = av.cutout_alpha(first, av.AV.get("cutout_white", 218))
    size = (round(first.width * CASTER_SCALE), round(first.height * CASTER_SCALE))
    alpha, filler = alpha.resize(size, Image.LANCZOS), filler.resize(size, Image.LANCZOS)
    out = {}
    for f in files:
        eyes, mouth = f.stem.split("_", 1)
        im = Image.open(f).convert("RGB").resize(size, Image.LANCZOS)
        im.paste(filler, (0, 0), filler)
        im = im.convert("RGBA")
        im.putalpha(alpha)
        out[(eyes, mouth)] = im
    return out


def base_frame(back: Image.Image, slide: dict, caption: str) -> Image.Image:
    img = back.copy()
    d = ImageDraw.Draw(img, "RGBA")
    f = mv.font
    x0, y0, x1, y1 = 60, 50, 1180, 900
    d.rounded_rectangle((x0, y0, x1, y1), radius=36, fill=(14, 22, 44, 225))
    d.text((x0 + 50, y0 + 40), mv.CONFIG["site_title"], font=f(34), fill=mv.ACCENT)
    y = y0 + 110
    for line in mv.wrap(d, slide["heading"], f(66), x1 - x0 - 100)[:2]:
        d.text((x0 + 50, y), line, font=f(66), fill=mv.FG)
        y += 88
    y += 20
    for p in slide["points"][:3]:
        d.ellipse((x0 + 54, y + 20, x0 + 74, y + 40), fill=mv.ACCENT)
        for line in mv.wrap(d, p, f(44), x1 - x0 - 160)[:2]:
            d.text((x0 + 96, y), line, font=f(44), fill=mv.FG)
            y += 60
        y += 18
    if slide.get("kind") == "ending":
        end = mv.VCFG.get("ending") or {}
        d.text((x0 + 50, y + 10), end.get("sub", ""), font=f(44), fill=mv.ACCENT)
        d.text((x0 + 50, y + 90), SITE, font=f(40), fill=mv.FG)
        credit = av.AV.get("credit", "")
        if credit:
            d.text((x0 + 50, y + 160), credit, font=f(28), fill=mv.MUTED)
    if caption:  # subtitles at the bottom of the card
        cf = f(40)
        lines = mv.wrap(d, caption, cf, x1 - x0 - 120)[:2]
        top = y1 - 40 - len(lines) * 54 - 24
        d.rounded_rectangle((x0 + 30, top, x1 - 30, y1 - 30), radius=20, fill=(0, 0, 0, 235))
        yy = top + 14
        for line in lines:
            d.text(((x0 + x1) // 2, yy), line, font=cf, fill=(255, 235, 120), anchor="mt")
            yy += 54
    return img


def main() -> None:
    use_mock = "--mock" in sys.argv
    speaker = None if use_mock else av.speaker_id(av.AV.get("speaker", "四国めたん"), av.AV.get("style", "ノーマル"))

    # 1) voice + timeline (same as the Shorts)
    audio, timeline, captions, t = b"", [], [], 0.0
    for si, slide in enumerate(SLIDES):
        sents = mv.sentences(slide["narration"]) or [""]
        for j, sent in enumerate(sents):
            if use_mock:
                clip = mv.silence(len(sent) / 6.5)
                marks = av.guessed_mouth(sent, len(clip) / 2 / mv.RATE)
            else:
                clip, marks = av.tts_with_mouth(sent, speaker) if sent else (b"", [])
            lead = 0.4 if j == 0 else 0.0
            tail = 0.7 if j == len(sents) - 1 else 0.3
            dur = len(clip) / 2 / mv.RATE
            start = t + lead
            if sent:
                captions.append((start, start + dur, sent))
            timeline.append({"start": t, "end": t + lead + dur + tail, "slide": si, "sent": sent,
                             "marks": [(start + a, start + b, m) for a, b, m in marks]})
            audio += mv.silence(lead) + clip + mv.silence(tail)
            t += lead + dur + tail

    mv.OUT.mkdir(parents=True, exist_ok=True)
    mp4 = mv.OUT / f"{SLUG}.mp4"
    wav = mp4.with_suffix(".wav")
    with wave.open(str(wav), "wb") as w:
        w.setnchannels(1)
        w.setsampwidth(2)
        w.setframerate(mv.RATE)
        w.writeframes(audio)

    # 2) frames: studio set, slide card, caster, desk
    back, _ = av.studio_set(W, H)
    _, desk = av.studio_set(W, av.DESK_H + 10)
    sprites = caster_sprites()
    sw, sh = next(iter(sprites.values())).size
    sx, sy = W - sw - 40, H - desk.height - sh + 12  # shoulders rest on the desk (the sprite ends at the shoulders)
    mouths = av.frame_mouths(timeline, audio, t, use_mock)
    rnd = random.Random(3)
    blinks, b = [], 1.5
    while b < t:
        blinks.append((b, b + 0.12))
        b += rnd.uniform(2.5, 5.0)

    ff = subprocess.Popen(
        ["ffmpeg", "-y", "-loglevel", "error", "-f", "rawvideo", "-pix_fmt", "rgb24", "-s", f"{W}x{H}", "-r", str(av.FPS),
         "-i", "-", "-i", str(wav), "-c:v", "libx264", "-preset", "veryfast", "-crf", "21", "-pix_fmt", "yuv420p",
         "-c:a", "aac", "-b:a", "160k", "-ar", "48000", "-shortest", "-movflags", "+faststart", str(mp4)],
        stdin=subprocess.PIPE,
    )
    cache: dict[int, Image.Image] = {}
    seg = 0
    for fi in range(int(t * av.FPS) + 1):
        now = fi / av.FPS
        while seg < len(timeline) - 1 and now >= timeline[seg]["end"]:
            seg += 1
        if seg not in cache:
            cache.clear()
            cache[seg] = base_frame(back, SLIDES[timeline[seg]["slide"]], timeline[seg]["sent"])
        eyes = "closed" if any(a <= now < e for a, e in blinks) else "open"
        frame = cache[seg].copy()
        sp = sprites[(eyes, mouths[fi])]
        frame.paste(sp, (sx, sy), sp)
        frame.paste(desk, (0, H - desk.height), desk)
        ff.stdin.write(frame.convert("RGB").tobytes())
    ff.stdin.close()
    if ff.wait() != 0:
        raise SystemExit("ffmpeg failed")
    wav.unlink()

    # 3) captions, YouTube text, thumbnail, metadata
    (mv.OUT / f"{SLUG}.srt").write_text(
        "\n".join(f"{i}\n{mv.srt_time(a)} --> {mv.srt_time(b)}\n{s}\n" for i, (a, b, s) in enumerate(captions, 1)),
        encoding="utf-8",
    )
    title = "【ご案内】労働組合ニュースまとめ｜毎朝、働き方と労働組合のニュースを"
    credit = av.AV.get("credit", "")
    description = (
        f"▼ニュースサイトはこちら\n{SITE}\n\n"
        "毎朝、働き方や労働組合に関するニュースの中から、現場で働く人に影響の大きいものを選んで、"
        "わかりやすくまとめています。連合や産業別労働組合、厚生労働省の発表も確認しています。\n\n"
        "ショート動画は毎朝、まとめ動画は毎週日曜に公開しています。\n"
        + (f"\n音声: {credit}\n" if credit else "")
    )
    tags = ["労働組合", "連合", "春闘", "労働ニュース", "働き方", "賃上げ", "最低賃金"]
    (mv.OUT / f"{SLUG}-youtube.md").write_text(
        f"## タイトル\n```\n{title}\n```\n\n## 説明\n```\n{description}```\n\n## タグ\n```\n{', '.join(tags)}\n```\n",
        encoding="utf-8",
    )
    wk.thumbnail("サイトのご案内", "毎朝の労働ニュース").save(mv.OUT / f"{SLUG}-thumb.png")
    mv.VIDEO_DATA.mkdir(parents=True, exist_ok=True)
    (mv.VIDEO_DATA / f"{SLUG}.json").write_text(json.dumps({
        "format": "long", "youtube_title": title, "youtube_description": description, "youtube_tags": tags,
        "duration_sec": round(t), "slides": [{"heading": s["heading"], "narration": s["narration"]} for s in SLIDES],
    }, ensure_ascii=False, indent=2), encoding="utf-8")
    with open(mv.OUT / "made.txt", "a") as f:
        f.write(SLUG + "\n")
    print(f"made {mp4.relative_to(mv.ROOT)}: {t:.0f} sec")


if __name__ == "__main__":
    main()
