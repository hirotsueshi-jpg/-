"""Make the weekly long-form video (horizontal, ~6 minutes) from this week's posts.

Collects posts published in the last 7 days, has Claude write a weekly
round-up script, renders 1920x1080 slides with burned-in captions, reads the
narration with VOICEVOX and joins everything with ffmpeg.

Outputs (same places as the daily Shorts, so the same upload / release /
notification steps handle it):
  build/video/week-YYYY-Www.mp4 / .srt / -youtube.md / -thumb.png
  data/videos/week-YYYY-Www.json   (script, chapters, the week's posts)
  build/video/made.txt              (slug appended)

Usage:
  python scripts/make_weekly_video.py           # needs ANTHROPIC_API_KEY and VOICEVOX
  python scripts/make_weekly_video.py --mock    # no API / no TTS
  python scripts/make_weekly_video.py --force   # remake even if this week's video exists
"""

import json
import os
import subprocess
import sys
import wave
from datetime import datetime, timedelta

from PIL import Image, ImageDraw

sys.path.insert(0, os.path.dirname(__file__))
import make_video as mv  # noqa: E402  (shared helpers: fonts, wrap, VOICEVOX, captions)

W, H = 1920, 1080
MIN_POSTS = 2

SYSTEM = """あなたは労働ニュース番組の構成作家です。この1週間に公開したニュースまとめ記事をもとに、
YouTube用の横型スライド動画「今週の労働ニュースまとめ」（約6分）の構成と読み上げ原稿を作ります。

編集方針:
- 現場で働く人の仕事と暮らし（賃金、労働時間、雇用の安定、職場の安全、社会保険や休業制度など）に大きく影響するニュースを中心にします。
- 連合と加盟産別の動きは、働く人への影響があるもの（賃上げ・交渉結果・政策要請など）を優先し、組織内の行事は扱いません。
- 1週間の中から影響の大きい順に6〜8本を選び、関連するものはまとめます。全国に影響するニュースを先に、特定の地域だけのニュースは後にし、各地の最低賃金のような地域の話題は1本にまとめます。各ニュースで「働く人にとって何が変わるか」を伝えます。
- 最後に「今週のポイント」として、来週以降に職場で確認しておきたいことを短く整理します。

ルール:
- 内容は渡された記事に書かれていることだけを使います。新しい事実・数字を足さないでください。
- 「要確認」と書かれた点は触れないか、断定せずに伝えます。
- 記事の言い回しの強さを変えません。「決定」「確認」「方針案」「方針を固めたと報じられた」「報じられた」などは記事のとおりに使い、
  記事で「確認」とあるものを「決めました」、「報じられた」とあるものを言い切りに、のように強めてはいけません。
- 読み上げ原稿は合計で1800〜2100字（約6分）。話し言葉で、一文は40字前後まで。記号や括弧、英字略語の多用は避けます。
- 数字は読み間違えにくい書き方にします（例: 5.01% → 5.01パーセント）。
- スライド構成: opening 1枚（あいさつと今週の一番の話題）→ agenda 1枚（今週のラインナップ、points に3〜6項目）
  → news 6〜8枚 → summary 1枚（今週のポイント）→ ending 1枚（文言は固定の決まり文句に差し替えるので、narration は空でかまいません）。
- 各スライドの heading は28字以内、points は画面に出す要点で0〜3個、各24字以内。
- chapter はYouTubeの目次に使う短い名前（12字以内）。
- 主語（誰が）を必ずはっきりさせます。要求・決定・発表・確認などをしたのが誰か（連合、金属労協、JAM、厚生労働省など）を、
  タイトル・つかみ・見出し・説明文・読み上げのどこでも省きません。複数の団体の数字を並べるときは、どの数字がどの団体のものか
  必ず対応づけます（例:「連合は賃上げ6%中心、金属労協はベア月1万5000円以上」）。主語のない「賃上げ6%要求へ」のような書き方はしません。
- 影響を受ける人の範囲を正しく言います。産別（産業別労働組合）の方針や要求は、その産別に加盟する組合の組合員に関わるもので、
  すべての組合員に関わるわけではありません。「組合員の目安」「組合員には〜」のように範囲をぼかさず、
  「基幹労連に加盟する組合の組合員にとって」「鉄鋼や造船で働く人にとって」のように、関係する人たちを具体的に言います。
- 中立な語り口で、特定の政党・団体への支持や批判はしません。"""

SCHEMA = {
    "type": "object",
    "properties": {
        "youtube_title": {"type": "string", "description": (
            "動画タイトル（全角45字以内）。【今週の労働ニュース】で始め、続けて働く人の給料・働き方・お金に何が起きるかを"
            "自分ごとの言葉で書く（制度名から始めない。数字があれば入れる）。要求・決定などは誰がしたか（団体名）を入れる。例:「【今週の労働ニュース】連合は賃上げ6%中心、金属労協はベア1.5万円 ほか」")},
        "youtube_summary": {"type": "string", "description": "概要欄の冒頭に置く要約（3〜4文）。ニュースごとに、誰が何をしたかを団体名つきで書く"},
        "youtube_tags": {"type": "array", "items": {"type": "string"}, "description": "タグ（8〜12個）"},
        "thumbnail_text": {"type": "string", "description": "サムネイルに大きく出す文字（12字以内）。一番大きな話題を、制度名でなく働く人への影響で言う。団体の要求なら団体名を入れる（例:「連合 賃上げ6%要求」「残業代が変わる？」）"},
        "slides": {
            "type": "array",
            "items": {
                "type": "object",
                "properties": {
                    "kind": {"type": "string", "enum": ["opening", "agenda", "news", "summary", "ending"]},
                    "label": {"type": "string", "description": "画面左上の小見出し（例: 春闘・賃金）。10字以内"},
                    "chapter": {"type": "string"},
                    "heading": {"type": "string"},
                    "points": {"type": "array", "items": {"type": "string"}},
                    "narration": {"type": "string"},
                },
                "required": ["kind", "label", "chapter", "heading", "points", "narration"],
                "additionalProperties": False,
            },
        },
    },
    "required": ["youtube_title", "youtube_summary", "youtube_tags", "thumbnail_text", "slides"],
    "additionalProperties": False,
}


def week_slug(now: datetime) -> str:
    y, w, _ = now.isocalendar()
    return f"week-{y}-W{w:02d}"


def this_weeks_posts(now: datetime) -> list[dict]:
    cutoff = (now - timedelta(days=7)).strftime("%Y-%m-%d")
    posts = []
    for f in sorted(mv.POSTS.glob("*.md")):
        p = mv.read_post(f)
        if p and cutoff < p["date"] <= now.strftime("%Y-%m-%d"):
            p["slug"] = f.stem
            posts.append(p)
    return posts


def write_script(posts: list[dict], span: str) -> dict:
    import anthropic

    if not os.environ.get("ANTHROPIC_API_KEY"):
        raise SystemExit("APIキーが見つかりません（ANTHROPIC_API_KEY）。")
    articles = "\n\n".join(f"## {p['date']} {p['title']}\n\n{p['body']}" for p in posts)
    prompt = f"番組名: {mv.CONFIG['site_title']}\n対象期間: {span}\n\n{articles}"
    note = os.environ.get("VIDEO_NOTE", "").strip()
    if note:
        prompt += f"\n\n編集者からの指示（必ず従う）: {note}"
    client = anthropic.Anthropic()
    with client.beta.messages.stream(
        model=mv.MODEL,
        max_tokens=32000,
        system=SYSTEM,
        messages=[{"role": "user", "content": prompt}],
        output_config={"effort": "medium", "format": {"type": "json_schema", "schema": SCHEMA}},
        betas=["server-side-fallback-2026-07-01"],
        fallbacks="default",
    ) as stream:
        response = stream.get_final_message()
    if response.stop_reason == "refusal":
        raise SystemExit(f"Claude declined the request: {response.stop_details}")
    if response.stop_reason == "max_tokens":
        raise SystemExit("Response was cut off (max_tokens).")
    print(f"usage: in={response.usage.input_tokens} out={response.usage.output_tokens}")
    return json.loads("".join(b.text for b in response.content if b.type == "text"))


def mock_script(posts: list[dict], span: str) -> dict:
    news = [{"kind": "news", "label": "春闘・賃金", "chapter": f"ニュース{i + 1}", "heading": p["title"],
             "points": ["テスト用の要点その1", "テスト用の要点その2"], "narration": f"{p['title']}。テスト用の原稿です。"}
            for i, p in enumerate(posts)]
    return {
        "youtube_title": f"【今週の労働ニュース】{span}（テスト）",
        "youtube_summary": "テスト用の動画です。",
        "youtube_tags": ["連合", "春闘", "労働組合"],
        "thumbnail_text": "春闘 賃上げ5%台",
        "slides": [
            {"kind": "opening", "label": "", "chapter": "オープニング", "heading": "今週の労働ニュースまとめ",
             "points": [], "narration": "こんにちは。今週の労働ニュースをまとめてお伝えします。"},
            {"kind": "agenda", "label": "", "chapter": "今週のラインナップ", "heading": "今週のラインナップ",
             "points": [p["title"][:24] for p in posts][:6], "narration": "今週のラインナップはこちらです。"},
            *news,
            {"kind": "summary", "label": "まとめ", "chapter": "今週のポイント", "heading": "今週のポイント",
             "points": ["賃上げの波及", "最低賃金の改定"], "narration": "今週のポイントを整理します。"},
            {"kind": "ending", "label": "", "chapter": "エンディング", "heading": "ご視聴ありがとうございました",
             "points": [], "narration": "ご視聴ありがとうございました。チャンネル登録もお願いします。"},
        ],
    }


# ---------- drawing (horizontal) ----------

def render(slide: dict, span: str, index: int, total: int, caption: str) -> Image.Image:
    img = Image.new("RGB", (W, H), mv.BG)
    d = ImageDraw.Draw(img)
    f = mv.font
    d.rectangle([0, 0, W, 12], fill=mv.ACCENT)
    d.text((80, 40), mv.CONFIG["site_title"], font=f(30), fill=mv.MUTED)
    d.text((W - 80, 40), span, font=f(30), fill=mv.MUTED, anchor="ra")
    kind = slide["kind"]

    if kind in ("opening", "ending"):
        if kind == "opening":
            d.text((W // 2, 250), "今週の労働ニュースまとめ", font=f(60), fill=mv.ACCENT, anchor="mt")
        y = 370 if kind == "opening" else 330
        hf = f(88)
        for line in mv.wrap(d, slide["heading"], hf, W - 320)[:3]:
            d.text((W // 2, y), line, font=hf, fill=mv.FG, anchor="mt")
            y += 120
        if kind == "ending":
            sub = (mv.VCFG.get("ending") or {}).get("sub")
            if sub:
                d.text((W // 2, y + 10), sub, font=f(52), fill=mv.ACCENT, anchor="mt")
                y += 80
            d.text((W // 2, y + 30), mv.CONFIG["base_url"], font=f(44), fill=mv.MUTED, anchor="mt")
            credit = mv.VCFG.get("credit", "")
            if credit:
                d.text((W // 2, y + 110), credit, font=f(30), fill=mv.MUTED, anchor="mt")
    else:
        label = slide["label"] or {"agenda": "ラインナップ", "summary": "まとめ"}.get(kind, "ニュース")
        lf = f(36)
        lw = d.textlength(label, font=lf)
        d.rounded_rectangle([80, 110, 80 + lw + 56, 176], radius=33, fill=mv.ACCENT)
        d.text((108, 143), label, font=lf, fill=(255, 255, 255), anchor="lm")
        if kind == "news":
            d.text((W - 80, 143), f"{index}/{total}", font=f(32), fill=mv.MUTED, anchor="rm")
        hf = f(64)
        y = 210
        for line in mv.wrap(d, slide["heading"], hf, W - 160)[:2]:
            d.text((80, y), line, font=hf, fill=mv.FG)
            y += 86
        pts = slide["points"][: (6 if kind == "agenda" else 3)]
        if pts:
            pf = f(44 if kind != "agenda" else 40)
            step = 60 if kind != "agenda" else 54
            rows = [mv.wrap(d, p, pf, W - 360)[:2] for p in pts]
            top = y + 24
            bottom = min(top + 30 + sum(len(r) * step + 22 for r in rows), 790)
            d.rounded_rectangle([80, top, W - 80, bottom], radius=24, fill=mv.CARD)
            y = top + 30
            for n, r in enumerate(rows, 1):
                if y > bottom - step:
                    break
                mark = f"{n}." if kind == "agenda" else "●"
                d.text((130, y), mark, font=pf, fill=mv.ACCENT)
                for line in r:
                    d.text((200, y), line, font=pf, fill=mv.FG)
                    y += step
                y += 22

    if caption:
        cf = f(46)
        lines = mv.wrap(d, caption, cf, W - 360)[:2]
        top = H - 70 - len(lines) * 62 - 36
        d.rounded_rectangle([140, top, W - 140, H - 70], radius=20, fill=(0, 0, 0))
        y = top + 20
        for line in lines:
            d.text((W // 2, y), line, font=cf, fill=(255, 235, 120), anchor="mt")
            y += 62
    return img


def thumbnail(text: str, span: str) -> Image.Image:
    img = Image.new("RGB", (1280, 720), mv.BG)
    d = ImageDraw.Draw(img)
    d.rectangle([0, 0, 1280, 120], fill=mv.ACCENT)
    d.text((640, 60), "今週の労働ニュース", font=mv.font(64), fill=(255, 255, 255), anchor="mm")
    hf = mv.font(120)
    lines = mv.wrap(d, text, hf, 1160)[:2]
    y = 410 - len(lines) * 75
    for line in lines:
        d.text((640, y), line, font=hf, fill=mv.FG, anchor="mt")
        y += 150
    d.text((640, 660), span, font=mv.font(40), fill=mv.MUTED, anchor="mm")
    return img


def mmss(t: float) -> str:
    t = int(t)
    return f"{t // 60}:{t % 60:02d}"


# ---------- main ----------

def main() -> None:
    use_mock = "--mock" in sys.argv
    now = datetime.now(mv.JST)
    slug = week_slug(now)
    if (mv.VIDEO_DATA / f"{slug}.json").exists() and "--force" not in sys.argv:
        print(f"{slug} already has a video")
        return
    posts = this_weeks_posts(now)
    if len(posts) < MIN_POSTS:
        print(f"only {len(posts)} post(s) this week; skipping the weekly video")
        return
    span = f"{posts[0]['date'][5:].replace('-', '/')}〜{posts[-1]['date'][5:].replace('-', '/')}"

    script = mv.with_fixed_ending(mock_script(posts, span) if use_mock else write_script(posts, span), "weekly_narration")
    work = mv.OUT / slug
    work.mkdir(parents=True, exist_ok=True)
    speaker = None if use_mock else mv.voicevox_speaker()

    total = sum(1 for s in script["slides"] if s["kind"] == "news")
    segments, captions, chapters, t, n, k = [], [], [], 0.0, 0, 0
    for slide in script["slides"]:
        if slide["kind"] == "news":
            n += 1
        chapters.append((t, slide["chapter"]))
        sents = mv.sentences(slide["narration"]) or [""]
        for j, sent in enumerate(sents):
            clip = mv.silence(len(sent) / 6.5) if use_mock else (mv.pcm(mv.tts(sent, speaker)) if sent else b"")
            lead = 0.4 if j == 0 else 0.0
            tail = 0.8 if j == len(sents) - 1 else 0.3
            dur = len(clip) / 2 / mv.RATE
            if sent:
                captions.append((t + lead, t + lead + dur, sent))
            audio = mv.silence(lead) + clip + mv.silence(tail)
            t += lead + dur + tail

            render(slide, span, n, total, sent).save(work / f"s{k:03d}.png")
            with wave.open(str(work / f"s{k:03d}.wav"), "wb") as w:
                w.setnchannels(1)
                w.setsampwidth(2)
                w.setframerate(mv.RATE)
                w.writeframes(audio)
            seg = work / f"s{k:03d}.mp4"
            subprocess.run(
                ["ffmpeg", "-y", "-loglevel", "error", "-loop", "1", "-framerate", "30", "-i", str(work / f"s{k:03d}.png"),
                 "-i", str(work / f"s{k:03d}.wav"), "-c:v", "libx264", "-tune", "stillimage", "-pix_fmt", "yuv420p",
                 "-c:a", "aac", "-b:a", "160k", "-ar", "48000", "-shortest", str(seg)],
                check=True,
            )
            segments.append(seg)
            k += 1

    (work / "list.txt").write_text("".join(f"file '{s.name}'\n" for s in segments))
    mp4 = mv.OUT / f"{slug}.mp4"
    subprocess.run(["ffmpeg", "-y", "-loglevel", "error", "-f", "concat", "-safe", "0", "-i", str(work / "list.txt"),
                    "-c", "copy", "-movflags", "+faststart", str(mp4)], check=True)
    (mv.OUT / f"{slug}.srt").write_text(
        "\n".join(f"{i}\n{mv.srt_time(a)} --> {mv.srt_time(b)}\n{s}\n" for i, (a, b, s) in enumerate(captions, 1)),
        encoding="utf-8",
    )
    thumbnail(script["thumbnail_text"], span).save(mv.OUT / f"{slug}-thumb.png")

    # YouTube turns "0:00 ..." lines into chapters (first must be 0:00, each at least 10 seconds).
    marks, last = [], -10.0
    for start, name in chapters:
        if not marks or start - last >= 10:
            marks.append((0.0 if not marks else start, name))
            last = start
    base = mv.CONFIG["base_url"].rstrip("/")
    description = f"{script['youtube_summary']}\n\n▼目次\n" + "".join(f"{mmss(a)} {name}\n" for a, name in marks)
    description += "\n▼今週の記事\n" + "".join(f"{p['date']} {p['title']}\n{base}/{p['slug']}.html?utm_source=youtube&utm_medium=weekly\n" for p in posts)
    description += f"\n{mv.CONFIG['site_description']}\n"
    if mv.VCFG.get("credit"):
        description += f"\n音声: {mv.VCFG['credit']}\n"

    (mv.OUT / f"{slug}-youtube.md").write_text(
        f"## タイトル\n```\n{script['youtube_title']}\n```\n\n## 説明\n```\n{description}```\n\n"
        f"## タグ\n```\n{', '.join(script['youtube_tags'])}\n```\n",
        encoding="utf-8",
    )
    mv.VIDEO_DATA.mkdir(parents=True, exist_ok=True)
    (mv.VIDEO_DATA / f"{slug}.json").write_text(json.dumps({
        "format": "long",
        "span": span,
        "youtube_title": script["youtube_title"],
        "youtube_description": description,
        "youtube_tags": script["youtube_tags"],
        "duration_sec": round(t),
        "posts": [{"slug": p["slug"], "title": p["title"]} for p in posts],
        "slides": [{"heading": s["heading"], "narration": s["narration"]} for s in script["slides"]],
    }, ensure_ascii=False, indent=2), encoding="utf-8")
    with open(mv.OUT / "made.txt", "a") as f:
        f.write(slug + "\n")
    chars = sum(len(s["narration"]) for s in script["slides"])
    print(f"made {mp4.relative_to(mv.ROOT)}: {round(t)} sec, {chars} chars, {len(script['slides'])} slides")


if __name__ == "__main__":
    main()
