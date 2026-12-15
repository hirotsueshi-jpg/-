"""Make a ~50 second vertical narrated slide video (YouTube Shorts, MP4) from a published post.

For each recently published post without a video yet:
  1. Claude writes slide text + narration script + YouTube title/description
  2. Pillow renders 1920x1080 slides
  3. VOICEVOX (local engine on port 50021) reads the narration
  4. ffmpeg joins slides and audio into build/video/<date>.mp4 (+ .srt captions)

Writes data/videos/<date>.json (script, used by the site) and
build/video/<date>-youtube.md (text to paste into YouTube).
Dates that were made are listed in build/video/made.txt.

Usage:
  python scripts/make_video.py            # needs ANTHROPIC_API_KEY and VOICEVOX
  python scripts/make_video.py --mock     # no API / no TTS: sample script, silent audio
"""

import io
import json
import os
import re
import subprocess
import sys
import urllib.parse
import urllib.request
import wave
from datetime import datetime, timedelta, timezone
from pathlib import Path

from PIL import Image, ImageDraw, ImageFont

ROOT = Path(__file__).resolve().parent.parent
CONFIG = json.loads((ROOT / "config.json").read_text(encoding="utf-8"))
VCFG = CONFIG.get("video", {})


def avatar_cfg() -> dict:
    """The caster's settings: video.avatar, with the chosen caster's own settings
    (video.avatar.casters[<name>]: sprites folder, voice, credit) on top.

    video.avatar.caster names the caster, or is "rotation": then the casters in
    video.avatar.rotation take turns day by day (Japan time), starting on rotation_start.
    The CASTER environment variable overrides both (for trial videos)."""
    import datetime as _dt

    base = dict(VCFG.get("avatar") or {})
    casters = base.pop("casters", {})
    name = os.environ.get("CASTER") or base.get("caster") or ""
    if name == "rotation" and base.get("rotation"):
        start = _dt.date.fromisoformat(base.get("rotation_start", "2026-01-01"))
        today = _dt.datetime.now(_dt.timezone(_dt.timedelta(hours=9))).date()
        name = base["rotation"][(today - start).days % len(base["rotation"])]
    return {**base, **casters.get(name, {}), "caster": name}
POSTS = ROOT / "posts"
VIDEO_DATA = ROOT / "data" / "videos"
OUT = ROOT / "build" / "video"
JST = timezone(timedelta(hours=9))
MODEL = "claude-opus-5-5"
VOICEVOX = os.environ.get("VOICEVOX_URL", "http://localhost:50021")
W, H = 1080, 1920
RATE = 24000

FONT_CANDIDATES = [
    "/usr/share/fonts/opentype/noto/NotoSansCJK-Bold.ttc",
    "/usr/share/fonts/opentype/noto/NotoSansCJK-Regular.ttc",
    "/usr/share/fonts/truetype/wqy/wqy-zenhei.ttc",
]

SYSTEM = """あなたは労働ニュース番組の構成作家です。公開済みのニュースまとめ記事をもとに、
YouTubeショート用の縦型スライド動画（約50秒）の構成と読み上げ原稿を作ります。

ルール:
- 内容は渡された記事に書かれていることだけを使います。新しい事実・数字を足さないでください。
- 「要確認」と書かれた点は動画では触れないか、断定せずに伝えます。
- 記事の言い回しの強さを変えません。「決定」「確認」「方針案」「方針を固めたと報じられた」「報じられた」などは記事のとおりに使い、
  記事で「確認」とあるものを「決めました」、「報じられた」とあるものを言い切りに、のように強めてはいけません。
- 読み上げ原稿は合計で260〜300字（約50秒、60秒を超えないこと）。話し言葉で、一文を短く（30字前後）。記号や括弧、英字略語の多用は避け、読み上げやすくします。
- 最初の一文（オープニングの narration）は、見ている人の給料・働く時間・お金・雇用に何が起きるかを、問いかけか「〜かもしれません」の形で言います
  （「こんにちは」などのあいさつは不要）。最初の2秒でスワイプされるかが決まるためです。
  良い例:「長時間働いても、残業代が増えにくい人が増えるかもしれません。」「2027年の春闘で、あなたの給料はいくら上がる？」「鉄鋼や造船で働く人の基本給、次の春闘でいくら上がる？」
  悪い例:「基幹労連が〜の要求案をまとめたと報じられました。」「連合が〜の方針を決めました。」（団体名や「報じられました」から始めない）
  2文目（最初のニュースのスライドの最初の一文）で、必ず「誰が・何を」（主語と、記事のとおりの言い回し）を言います。
  問いかけでも、事実を強めたり、記事にない約束（「必ず上がる」など）をしたりしてはいけません。
- 数字は読み間違えにくい書き方にします（例: 5.01% → 5.01パーセント）。
- スライドは「オープニング1枚 → ニュース2〜3枚 → エンディング1枚」。記事の中から、現場で働く人の給料・働き方・暮らしへの影響が大きいものだけに絞ります。
- 各ニュースでは「働く人にとって何が変わるか」を一言で伝えます。
- 順番は、全国の働く人に影響するニュース（法律・制度の見直し、全国的な春闘方針など）を先に、特定の地域だけのニュース（ある県の最低賃金など）を後にします。
- 各スライドの heading は20字以内、points は画面に出す要点で0〜2個、各16字以内。
- オープニングのスライドは「つかみ＋トピック一覧」です。
  heading は、一番大きなニュースが働く人に何をもたらすかを一言で言う「つかみ」（12字以内。
  制度名から入らず、給料・時間・お金など自分ごとの言葉で。団体の要求や決定なら団体名を入れる。例:「残業代が変わる？」「連合 賃上げ6%要求」「JAM ベア1.7万円要求」）。
  points に、続くニュースのスライドと同じ順で、トピックを短く2〜3個（各10字以内。例:「裁量労働制の見直し」）入れます。
  narration は、見ている人に何が起きるかを問いかけか「〜かもしれません」で言う一文です（例:「残業代の扱いが変わるかもしれません。」「2027年の春闘で、あなたの給料はいくら上がる？」）。
- エンディングのスライドは1枚だけ入れます（文言は固定の決まり文句に差し替えるので、narration は空でかまいません）。
- 主語（誰が）を必ずはっきりさせます。要求・決定・発表・確認などをしたのが誰か（連合、金属労協、JAM、厚生労働省など）を、
  タイトル・つかみ・見出し・説明文・読み上げのどこでも省きません。複数の団体の数字を並べるときは、どの数字がどの団体のものか
  必ず対応づけます（例:「連合は賃上げ6%中心、金属労協はベア月1万5000円以上」）。主語のない「賃上げ6%要求へ」のような書き方はしません。
- 影響を受ける人の範囲を正しく言います。産別（産業別労働組合）の方針や要求は、その産別に加盟する組合の組合員に関わるもので、
  すべての組合員に関わるわけではありません。「組合員の目安」「組合員には〜」のように範囲をぼかさず、
  「基幹労連に加盟する組合の組合員にとって」「鉄鋼や造船で働く人にとって」のように、関係する人たちを具体的に言います。
- 時期は「来年」「再来年」「来春」のような言い方をせず、「2027年4月から」のように年と月で言います
  （記事の日付と年がずれて誤りやすいため）。つかみや問いかけの一文でも同じです。
- 中立な語り口で、特定の政党・団体への支持や批判はしません。"""

SCHEMA = {
    "type": "object",
    "properties": {
        "youtube_title": {"type": "string", "description": (
            "YouTubeショートのタイトル（全角35字以内、末尾に #Shorts）。働く人の給料・働き方・お金に何が起きるかがわかるように書き、"
            "数字があれば入れる。要求・決定・発表などは、誰がしたのか（団体名）を必ず入れる。"
            "タイトルの先頭は団体名・制度名ではなく、働く人に何が変わるか（給料・時給・休み・残業代など自分ごとの言葉）から始め、"
            "団体名はその後ろに置く（組合員以外の人にも、自分に関係があると一目でわかるように）。"
            "例:「パートの時給7%上げ要求へ UAゼンセン執行部案 #Shorts」「連勤は13日まで？厚労省審議会で労使一致 #Shorts」"
            "「27年春闘のベアは1.7万円以上？JAMが要求方針案 #Shorts」。"
            "悪い例（団体名から始まる）:「UAゼンセン執行部案 パート時給7%・正社員6% #Shorts」")},
        "youtube_summary": {"type": "string", "description": "YouTube概要欄の冒頭に置く要約（2〜3文）。ニュースごとに、誰が何をしたかを団体名つきで書く"},
        "youtube_tags": {"type": "array", "items": {"type": "string"}, "description": "YouTubeのタグ（5〜10個）"},
        "slides": {
            "type": "array",
            "items": {
                "type": "object",
                "properties": {
                    "kind": {"type": "string", "enum": ["opening", "news", "ending"]},
                    "label": {"type": "string", "description": "画面左上の小見出し（例: 春闘・賃金）。10字以内"},
                    "heading": {"type": "string", "description": "スライドの見出し（20字以内）"},
                    "points": {"type": "array", "items": {"type": "string"}},
                    "narration": {"type": "string", "description": "このスライドで読み上げる原稿"},
                },
                "required": ["kind", "label", "heading", "points", "narration"],
                "additionalProperties": False,
            },
        },
    },
    "required": ["youtube_title", "youtube_summary", "youtube_tags", "slides"],
    "additionalProperties": False,
}


# ---------- posts ----------

def read_post(path: Path) -> dict | None:
    text = path.read_text(encoding="utf-8")
    m = re.match(r"^---\n(.*?)\n---\n(.*)$", text, re.S)
    if not m:
        return None
    meta = dict(
        (k.strip(), v.strip()) for k, v in (l.split(":", 1) for l in m.group(1).splitlines() if ":" in l)
    )
    if meta.get("draft", "false").lower() == "true":
        return None
    body = re.sub(r"<!--.*?-->", "", m.group(2), flags=re.S)
    body = re.sub(r"^出典:.*$", "", body, flags=re.M)  # links are not needed for the script
    return {"date": meta.get("date", path.stem), "title": meta.get("title", ""), "body": body.strip()}


def posts_needing_video() -> list[dict]:
    days = VCFG.get("max_age_days", 3)
    cutoff = (datetime.now(JST) - timedelta(days=days)).strftime("%Y-%m-%d")
    todo = []
    for f in sorted(POSTS.glob("*.md"), reverse=True):
        post = read_post(f)
        if post and post["date"] >= cutoff and not (VIDEO_DATA / f"{f.stem}.json").exists():
            post["slug"] = f.stem
            todo.append(post)
    return todo[:1]  # at most one video per run


# ---------- script ----------

def write_script(post: dict) -> dict:
    import anthropic

    if not os.environ.get("ANTHROPIC_API_KEY"):
        raise SystemExit("APIキーが見つかりません（ANTHROPIC_API_KEY）。")
    prompt = f"番組名: {CONFIG['site_title']}\n日付: {post['date']}\n\n# {post['title']}\n\n{post['body']}"
    note = os.environ.get("VIDEO_NOTE", "").strip()
    if note:  # the editor's instruction for this video (e.g. the order of the news)
        prompt += f"\n\n編集者からの指示（必ず従う）: {note}"
    client = anthropic.Anthropic()
    response = client.beta.messages.create(
        model=MODEL,
        max_tokens=16000,
        system=SYSTEM,
        messages=[{"role": "user", "content": prompt}],
        output_config={"effort": "medium", "format": {"type": "json_schema", "schema": SCHEMA}},
        betas=["server-side-fallback-2026-07-01"],
        fallbacks="default",
    )
    if response.stop_reason == "refusal":
        raise SystemExit(f"Claude declined the request: {response.stop_details}")
    if response.stop_reason == "max_tokens":
        raise SystemExit("Response was cut off (max_tokens).")
    print(f"usage: in={response.usage.input_tokens} out={response.usage.output_tokens}")
    return json.loads("".join(b.text for b in response.content if b.type == "text"))


def mock_script(post: dict) -> dict:
    return {
        "youtube_title": f"【{post['date']}】{post['title']}",
        "youtube_summary": "テスト用の動画です。",
        "youtube_tags": ["連合", "春闘"],
        "slides": [
            {"kind": "opening", "label": "労働ニュース", "heading": "残業代が変わる？",
             "points": ["裁量労働制の見直し", "JAM ベア要求", "最低賃金 沖縄・熊本"],
             "narration": "今年の春闘、賃上げ率は3年連続で5パーセント台になりました。"},
            {"kind": "news", "label": "春闘・賃金", "heading": "春闘の賃上げ率5.01%",
             "points": ["3年連続で5%の大台", "中小への波及が焦点"],
             "narration": "まずは春闘です。連合の集計で、今年の平均賃上げ率は5.01パーセントでした。"},
            {"kind": "ending", "label": "", "heading": "詳しくはサイトで", "points": [],
             "narration": "詳しくはプロフィールのリンクから。フォローもお願いします。"},
        ],
    }


def with_fixed_ending(script: dict, key: str) -> dict:
    """Replace the ending slide with the channel's fixed sign-off (config video.ending)."""
    end = VCFG.get("ending")
    if not end:
        return script
    slides = [s for s in script["slides"] if s["kind"] != "ending"]
    slides.append({"kind": "ending", "label": "", "chapter": "エンディング", "heading": end["heading"],
                   "points": [], "narration": end[key]})
    return {**script, "slides": slides}


# ---------- slides ----------

def font(size: int) -> ImageFont.FreeTypeFont:
    for path in FONT_CANDIDATES:
        if Path(path).exists():
            return ImageFont.truetype(path, size)
    raise SystemExit("日本語フォントが見つかりません（fonts-noto-cjk をインストールしてください）")


_PHRASES = None


def _phrases(text: str) -> list[str]:
    """Split Japanese into natural phrases (BudouX), e.g. 来春の|賃上げ6%要求へ."""
    global _PHRASES
    if _PHRASES is None:
        import budoux
        _PHRASES = budoux.load_default_japanese_parser()
    return _PHRASES.parse(text)


def _tokens(text: str) -> list[str]:
    """Smaller pieces for a phrase too long for one line: never split numbers or katakana words."""
    return re.findall(r"[0-9０-９][0-9０-９.,．，%％]*[円%％]?|[A-Za-z]+|[ァ-ヶー]+|.", text)


def wrap(draw: ImageDraw.ImageDraw, text: str, f, width: int) -> list[str]:
    """Wrap Japanese text to a pixel width, breaking only between natural phrases
    (so not 来春の賃上|げ but 来春の|賃上げ), and never starting a line with closing punctuation."""
    lines, cur = [], ""
    for phrase in _phrases(text):
        pieces = [phrase] if draw.textlength(phrase, font=f) <= width else _tokens(phrase)
        for tok in pieces:
            if cur and draw.textlength(cur + tok, font=f) > width:
                if tok in "、。）」』,.!?！？":
                    cur += tok
                    continue
                lines.append(cur)
                cur = tok
            else:
                cur += tok
    if cur:
        lines.append(cur)
    return lines


BG = (18, 24, 38)
FG = (240, 240, 240)
MUTED = (160, 168, 184)
ACCENT = (214, 58, 47)
CARD = (30, 38, 56)
M = 80  # side margin
# YouTube Shorts overlays its buttons on the right and its title at the bottom,
# so keep text inside y=180..1560 and away from the right edge.
SAFE_RIGHT = W - 140


def centered(d, lines, f, y, step, fill):
    for line in lines:
        d.text((W // 2, y), line, font=f, fill=fill, anchor="mt")
        y += step
    return y


def render_slide(slide: dict, date: str, index: int, total: int, caption: str = "") -> Image.Image:
    img = Image.new("RGB", (W, H), BG)
    d = ImageDraw.Draw(img)
    d.rectangle([0, 0, W, 16], fill=ACCENT)
    d.text((M, 70), CONFIG["site_title"], font=font(36), fill=MUTED)
    d.text((M, 120), date.replace("-", "."), font=font(32), fill=MUTED)

    if slide["kind"] == "opening":
        # Big hook first (Shorts are decided in the first 1-2 seconds), then a small topic list.
        d.text((W // 2, 260), "今日の労働ニュース", font=font(52), fill=ACCENT, anchor="mt")
        hook = slide["heading"] if slide["heading"] != "今日のトピック" else ""
        y = 380
        if hook:
            hf = font(124)
            y = centered(d, wrap(d, hook, hf, W - 2 * M)[:2], hf, y, 160, FG) + 40
        topics = slide["points"][:3]
        if topics:  # a short list of today's topics
            tf = font(56 if hook else 74)
            step = 78 if hook else 104
            y = max(y, 560 if not hook else y)
            for n, t in enumerate(topics, 1):
                lines = wrap(d, t, tf, W - 2 * M - 150)[:2]
                d.rounded_rectangle([M, y - 16, W - M, y + len(lines) * step + 6], radius=24, fill=CARD)
                d.text((M + 40, y), f"{n}", font=tf, fill=ACCENT)
                for line in lines:
                    d.text((M + 120, y), line, font=tf, fill=FG)
                    y += step
                y += 36
        else:
            hf = font(96)
            centered(d, wrap(d, slide["heading"], hf, W - 2 * M)[:4], hf, 560, 130, FG)
    elif slide["kind"] == "ending":
        hf = font(80)
        y = centered(d, wrap(d, slide["heading"], hf, W - 2 * M)[:3], hf, 600, 110, FG)
        sub = (VCFG.get("ending") or {}).get("sub", "▶ プロフィールのリンクから")
        d.text((W // 2, y + 60), sub, font=font(46), fill=ACCENT, anchor="mt")
        end = VCFG.get("ending") or {}
        if end.get("site_guide"):
            d.text((W // 2, y + 160), end["site_guide"], font=font(48), fill=FG, anchor="mt")
        if end.get("search_guide"):
            d.text((W // 2, y + 240), end["search_guide"], font=font(40), fill=MUTED, anchor="mt")
        credit = VCFG.get("credit", "")
        if credit:
            d.text((W // 2, 1180), credit, font=font(34), fill=MUTED, anchor="mt")
    else:
        label = slide["label"] or "ニュース"
        lf = font(44)
        lw = d.textlength(label, font=lf)
        d.rounded_rectangle([M, 260, M + lw + 64, 340], radius=40, fill=ACCENT)
        d.text((M + 32, 300), label, font=lf, fill=(255, 255, 255), anchor="lm")
        d.text((SAFE_RIGHT, 300), f"{index}/{total}", font=font(40), fill=MUTED, anchor="rm")
        hf = font(84)
        y = 400
        for line in wrap(d, slide["heading"], hf, SAFE_RIGHT - M)[:4]:
            d.text((M, y), line, font=hf, fill=FG)
            y += 112
        pts = slide["points"][:2]
        if pts:
            pf = font(54)
            rows = [wrap(d, p, pf, SAFE_RIGHT - M - 120)[:2] for p in pts]
            top = y + 40
            bottom = top + 40 + sum(len(r) * 74 + 36 for r in rows)
            d.rounded_rectangle([M, top, SAFE_RIGHT, bottom], radius=28, fill=CARD)
            y = top + 40
            for r in rows:
                d.ellipse([M + 40, y + 22, M + 62, y + 44], fill=ACCENT)
                for line in r:
                    d.text((M + 90, y), line, font=pf, fill=FG)
                    y += 74
                y += 36

    if caption:  # burned-in subtitles: many Shorts viewers watch muted
        cf = font(58)
        lines = wrap(d, caption, cf, W - 2 * M - 40)[:3]
        top = 1560 - len(lines) * 78 - 40
        d.rounded_rectangle([M - 20, top, W - M + 20, 1560], radius=24, fill=(0, 0, 0))
        centered(d, lines, cf, top + 26, 78, (255, 235, 120))
    return img


# ---------- audio ----------

def voicevox_speaker() -> int:
    with urllib.request.urlopen(f"{VOICEVOX}/speakers", timeout=30) as r:
        speakers = json.load(r)
    want, style = VCFG.get("speaker", "青山龍星"), VCFG.get("style", "ノーマル")
    for sp in speakers:
        if sp["name"] == want:
            for st in sp["styles"]:
                if st["name"] == style:
                    return st["id"]
            return sp["styles"][0]["id"]
    names = ", ".join(s["name"] for s in speakers)
    print(f"warn: speaker {want!r} not found; using {speakers[0]['name']}. available: {names}", file=sys.stderr)
    return speakers[0]["styles"][0]["id"]


def spoken(text: str) -> str:
    """Text as it should be read aloud: names VOICEVOX misreads (e.g. UAゼンセン → ユーエーゼンセン).
    Only the voice uses this; the captions keep the original spelling. Longest names first."""
    for k, v in sorted((VCFG.get("readings") or {}).items(), key=lambda kv: -len(kv[0])):
        text = text.replace(k, v)
    return text


def tts(text: str, speaker: int) -> bytes:
    q = urllib.parse.urlencode({"text": spoken(text), "speaker": speaker})
    req = urllib.request.Request(f"{VOICEVOX}/audio_query?{q}", method="POST")
    with urllib.request.urlopen(req, timeout=120) as r:
        query = json.load(r)
    query["speedScale"] = VCFG.get("speed", 1.1)
    query["outputSamplingRate"] = RATE
    query["outputStereo"] = False
    req = urllib.request.Request(
        f"{VOICEVOX}/synthesis?speaker={speaker}", data=json.dumps(query).encode(),
        headers={"Content-Type": "application/json"}, method="POST",
    )
    with urllib.request.urlopen(req, timeout=300) as r:
        return r.read()


def pcm(wav_bytes: bytes) -> bytes:
    with wave.open(io.BytesIO(wav_bytes)) as w:
        assert w.getframerate() == RATE and w.getnchannels() == 1 and w.getsampwidth() == 2
        return w.readframes(w.getnframes())


def silence(sec: float) -> bytes:
    return b"\x00\x00" * int(RATE * sec)


def sentences(text: str) -> list[str]:
    return [s for s in re.split(r"(?<=[。！？!?])", text.replace("\n", "")) if s.strip()]


def srt_time(t: float) -> str:
    ms = int(round(t * 1000))
    return f"{ms // 3600000:02d}:{ms // 60000 % 60:02d}:{ms // 1000 % 60:02d},{ms % 1000:03d}"


# ---------- main ----------

def make(post: dict, use_mock: bool) -> None:
    slug = post["slug"]
    script = with_fixed_ending(mock_script(post) if use_mock else write_script(post), "shorts_narration")
    work = OUT / slug
    work.mkdir(parents=True, exist_ok=True)
    mp4 = OUT / f"{slug}.mp4"
    avatar = VCFG.get("format") == "avatar"  # "avatar" = talking caster, anything else = slides only
    if avatar:  # the caster talks next to the slides (scripts/avatar_video.py)
        import avatar_video

        t, captions = avatar_video.render(script, post["date"], mp4, use_mock)
    else:
        t, captions = make_slides_video(post, script, work, mp4, use_mock)
    if t > 60:
        print(f"warn: video is {t:.0f} sec; YouTube Shorts work best under 60 sec", file=sys.stderr)

    (OUT / f"{slug}.srt").write_text(
        "\n".join(f"{k}\n{srt_time(a)} --> {srt_time(b)}\n{s}\n" for k, (a, b, s) in enumerate(captions, 1)),
        encoding="utf-8",
    )

    # utm_* tells the site's access counter (GoatCounter) that the visitor came from this Short
    url = f"{CONFIG['base_url'].rstrip('/')}/{slug}.html?utm_source=youtube&utm_medium=shorts&utm_campaign={slug}"
    credit = avatar_cfg().get("credit", "") if avatar else VCFG.get("credit", "")
    description = f"{script['youtube_summary']}\n\n▼記事と出典はこちら\n{url}\n\n{CONFIG['site_description']}\n"
    if credit:
        description += f"\n音声: {credit}\n"
    (OUT / f"{slug}-youtube.md").write_text(
        f"## タイトル\n```\n{script['youtube_title']}\n```\n\n## 説明\n```\n{description}```\n\n"
        f"## タグ\n```\n{', '.join(script['youtube_tags'])}\n```\n",
        encoding="utf-8",
    )

    narration = "".join(s["narration"] for s in script["slides"])
    VIDEO_DATA.mkdir(parents=True, exist_ok=True)
    (VIDEO_DATA / f"{slug}.json").write_text(json.dumps({
        "youtube_title": script["youtube_title"],
        "youtube_description": description,
        "youtube_tags": script["youtube_tags"],
        "duration_sec": round(t),
        "slides": [{"heading": s["heading"], "narration": s["narration"]} for s in script["slides"]],
    }, ensure_ascii=False, indent=2), encoding="utf-8")

    with open(OUT / "made.txt", "a") as f:
        f.write(slug + "\n")
    print(f"made {mp4.relative_to(ROOT)}: {round(t)} sec, {len(narration)} chars, {len(script['slides'])} slides"
          f"{' (caster)' if avatar else ''}")


def make_slides_video(post: dict, script: dict, work: Path, mp4: Path, use_mock: bool):
    """The slide-only Shorts (no caster). Returns (seconds, captions)."""
    speaker = None if use_mock else voicevox_speaker()
    news_total = sum(1 for s in script["slides"] if s["kind"] == "news")
    segments, captions, t, n, k = [], [], 0.0, 0, 0
    for slide in script["slides"]:
        if slide["kind"] == "news":
            n += 1
        sents = sentences(slide["narration"]) or [""]
        for j, sent in enumerate(sents):
            if use_mock:
                clip = silence(len(sent) / 6.5)  # ~6.5 chars/sec, roughly VOICEVOX speed
            else:
                clip = pcm(tts(sent, speaker)) if sent else b""
            lead = 0.3 if j == 0 else 0.0
            tail = 0.5 if j == len(sents) - 1 else 0.25
            dur = len(clip) / 2 / RATE
            if sent:
                captions.append((t + lead, t + lead + dur, sent))
            audio = silence(lead) + clip + silence(tail)
            t += lead + dur + tail

            render_slide(slide, post["date"], n, news_total, sent).save(work / f"s{k:02d}.png")
            with wave.open(str(work / f"s{k:02d}.wav"), "wb") as w:
                w.setnchannels(1)
                w.setsampwidth(2)
                w.setframerate(RATE)
                w.writeframes(audio)
            seg = work / f"s{k:02d}.mp4"
            subprocess.run(
                ["ffmpeg", "-y", "-loglevel", "error", "-loop", "1", "-framerate", "30", "-i", str(work / f"s{k:02d}.png"),
                 "-i", str(work / f"s{k:02d}.wav"), "-c:v", "libx264", "-tune", "stillimage", "-pix_fmt", "yuv420p",
                 "-c:a", "aac", "-b:a", "160k", "-ar", "48000", "-shortest", str(seg)],
                check=True,
            )
            segments.append(seg)
            k += 1
    (work / "list.txt").write_text("".join(f"file '{s.name}'\n" for s in segments))
    subprocess.run(["ffmpeg", "-y", "-loglevel", "error", "-f", "concat", "-safe", "0", "-i", str(work / "list.txt"),
                    "-c", "copy", "-movflags", "+faststart", str(mp4)], check=True)
    return t, captions


def main() -> None:
    todo = posts_needing_video()
    if not todo:
        print("no published post needs a video")
        return
    OUT.mkdir(parents=True, exist_ok=True)
    for post in todo:
        make(post, "--mock" in sys.argv)


if __name__ == "__main__":
    main()
