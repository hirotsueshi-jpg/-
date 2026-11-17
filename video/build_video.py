#!/usr/bin/env python3
"""情報流出ワースト5 ショート動画ジェネレーター (1080x1920, 30fps)

- ナレーション: pyopenjtalk (オフライン日本語TTS)
- BGM: numpy で合成したシリアスなドローン+心音
- ロゴ: video/logos/<rank>.png があればそれを使用。無ければ社名ロゴプレートを自動生成
"""
import json, math, os, subprocess, wave, random
from pathlib import Path
import numpy as np
from PIL import Image, ImageDraw, ImageFont, ImageFilter

ROOT = Path(__file__).resolve().parent.parent
OUT = ROOT / "output"
WORK = Path(os.environ.get("WORKDIR", "/tmp/breach_video"))
LOGOS = ROOT / "video" / "logos"
W, H, FPS = 1080, 1920, 30
SR = 48000
FONT = "/usr/share/fonts/opentype/ipafont-gothic/ipag.ttf"
OUT.mkdir(exist_ok=True); WORK.mkdir(parents=True, exist_ok=True)
rng = np.random.default_rng(7)

def font(sz): return ImageFont.truetype(FONT, sz)

ranking = json.load(open(ROOT / "data" / "ranking.json", encoding="utf-8"))
top5 = ranking[:5]

# ---- 表示用テキスト（ナレーションは読みやすい表記に） ----
SHORT = {1: "佐川急便", 2: "ニトリ", 3: "良品計画", 4: "Helpfeel", 5: "Eストアー"}
SUB = {1: "SGホールディングス", 2: "ニトリホールディングス", 3: "無印良品", 4: "画像共有サービス Gyazo", 5: "ネットショップ構築 ショップサーブ"}
NARR = {
    5: "第5位。Eストアー。ネットショップ構築サービスの脆弱性を突かれ、約2336万人分。",
    4: "第4位。ヘルプフィール。画像共有サービス、ギャゾーから、約2362万件のユーザー情報。",
    3: "第3位。良品計画。アプリ会員基盤への不正アクセスで、最大2726万件。",
    2: "第2位。ニトリ。管理システムが侵入され、最大3762万件。",
    1: "そして第1位。佐川急便。荷物の問い合わせサービスが狙われ、最大5323万件。",
}
INTRO = "過去1年、日本企業から流出した個人情報。その件数ワースト5。"
OUTRO = "あなたの情報も、すでに漏れているかもしれない。パスワードの使い回しは、今すぐやめろ。"

# ---- TTS ----
def tts(text, path):
    import pyopenjtalk
    x, sr = pyopenjtalk.tts(text, speed=1.08, half_tone=-2.5)
    x = x.astype(np.float32) / 32768.0
    if sr != SR:
        idx = np.arange(0, len(x), sr / SR); x = np.interp(idx, np.arange(len(x)), x)
    return x

def write_wav(path, x):
    x = np.clip(x, -1, 1)
    w = wave.open(str(path), "wb"); w.setnchannels(1); w.setsampwidth(2); w.setframerate(SR)
    w.writeframes((x * 32767).astype(np.int16).tobytes()); w.close()

# ---- シーン構成 ----
scenes = []  # (kind, data, voice, duration)
v = tts(INTRO, None); scenes.append(("intro", None, v, len(v) / SR + 1.0))
for r in reversed(top5):
    v = tts(NARR[r["rank"]], None); scenes.append(("rank", r, v, len(v) / SR + 2.6))
v = tts(OUTRO, None); scenes.append(("outro", None, v, len(v) / SR + 3.0))
starts = np.cumsum([0] + [s[3] for s in scenes[:-1]])
total = float(sum(s[3] for s in scenes))
print(f"total duration {total:.1f}s")

# ---- 音声トラック (ナレーション + BGM) ----
N = int(total * SR)
voice = np.zeros(N, np.float32)
for (kind, d, vx, dur), st in zip(scenes, starts):
    off = int((st + 0.35) * SR); seg = vx[: N - off]; voice[off: off + len(seg)] += seg * 1.15
# 軽いリバーブ風
for dly, g in [(0.045, 0.25), (0.11, 0.15), (0.19, 0.08)]:
    k = int(dly * SR); voice[k:] += voice[:-k] * g

t = np.arange(N) / SR
def lp(x, a):  # 1-pole lowpass
    from scipy.signal import lfilter
    return lfilter([a], [1, a - 1], x).astype(np.float32)
try:
    import scipy  # noqa
except ImportError:
    subprocess.run(["pip", "install", "-q", "scipy"], check=True)
# ドローン: 低音 A1 + 不協和の短2度 + 揺らぎ
drone = (0.35 * np.sin(2 * np.pi * 55 * t + 0.6 * np.sin(2 * np.pi * 0.07 * t))
         + 0.22 * np.sin(2 * np.pi * 58.27 * t)
         + 0.12 * np.sin(2 * np.pi * 110 * t + 0.3 * np.sin(2 * np.pi * 0.11 * t))
         + 0.06 * np.sin(2 * np.pi * 164.8 * t) * (0.5 + 0.5 * np.sin(2 * np.pi * 0.05 * t)))
noise = lp(rng.standard_normal(N).astype(np.float32), 0.02) * 1.6
drone = drone * 0.55 + noise * 0.35
# 高音の不穏なパッド (トライトーン)
pad = (np.sin(2 * np.pi * 622.3 * t) + np.sin(2 * np.pi * 880 * t)) * 0.025 * (0.5 + 0.5 * np.sin(2 * np.pi * 0.13 * t))
# 心音 (rankシーンで)
heart = np.zeros(N, np.float32)
def thump(at, amp):
    i = int(at * SR); L = int(0.25 * SR)
    if i + L > N: return
    tt = np.arange(L) / SR
    heart[i:i + L] += amp * np.sin(2 * np.pi * 48 * tt) * np.exp(-tt * 18)
bpm = 72
for (kind, d, vx, dur), st in zip(scenes, starts):
    if kind == "rank":
        rate = 60 / (bpm + (6 - d["rank"]) * 10)
        x = st
        while x < st + dur:
            thump(x, 0.9); thump(x + 0.22, 0.6); x += rate
# インパクト音 (各シーン頭)
hits = np.zeros(N, np.float32)
for (kind, d, vx, dur), st in zip(scenes, starts):
    i = int(st * SR); L = int(2.5 * SR)
    if i + L > N: L = N - i
    tt = np.arange(L) / SR
    boom = np.sin(2 * np.pi * (40 + 60 * np.exp(-tt * 6)) * tt) * np.exp(-tt * 1.6)
    hiss = lp(rng.standard_normal(L).astype(np.float32), 0.3) * np.exp(-tt * 4) * 0.4
    hits[i:i + L] += (boom * 0.9 + hiss) * (1.3 if (kind == "rank" and d["rank"] == 1) else 0.8)
# ---- 暗い曲 (ニ短調 66BPM: Dm - B♭ - Gm - A) ----
from scipy.signal import fftconvolve
def midi(n): return 440.0 * 2 ** ((n - 69) / 12)
BPM = 66; beat = 60 / BPM; bar = beat * 4
prog = [[50, 53, 57], [46, 50, 53], [43, 46, 50], [45, 49, 52]]  # Dm, B♭, Gm, A
score = np.zeros(N, np.float32)
def add(buf, at, sig, amp):
    i = int(at * SR)
    if i >= N: return
    L = min(len(sig), N - i); buf[i:i + L] += amp * sig[:L]
def piano(f, d=2.2):
    tt = np.arange(int(d * SR)) / SR
    s = sum(a * np.sin(2 * np.pi * f * k * tt) for k, a in [(1, 1), (2, .45), (3, .2), (4, .1)])
    return (s * np.exp(-tt * 2.6) * np.minimum(1, tt / 0.004)).astype(np.float32)
def strings(fs, d):
    tt = np.arange(int(d * SR)) / SR
    s = np.zeros_like(tt)
    for f in fs:
        for det in (-0.12, 0, 0.12):
            ph = (f * (1 + det / 100 * 8)) * tt
            s += 2 * (ph - np.floor(ph + 0.5))  # saw
    s = lp(s.astype(np.float32), 0.06)
    env = np.minimum(1, tt / 1.2) * np.minimum(1, (d - tt) / 0.8)
    return (s * env / len(fs)).astype(np.float32)
def bass(f, d):
    tt = np.arange(int(d * SR)) / SR
    s = np.sin(2 * np.pi * f * tt) + 0.3 * np.sin(2 * np.pi * 2 * f * tt)
    return (s * np.exp(-tt * 0.5) * np.minimum(1, tt / 0.02) * np.minimum(1, (d - tt) / 0.2)).astype(np.float32)
def bell(f, d=4.0):
    tt = np.arange(int(d * SR)) / SR
    s = np.sin(2 * np.pi * f * tt) + 0.5 * np.sin(2 * np.pi * f * 2.76 * tt) * np.exp(-tt * 3) + 0.25 * np.sin(2 * np.pi * f * 5.4 * tt) * np.exp(-tt * 6)
    return (s * np.exp(-tt * 1.1)).astype(np.float32)
melody = [69, 65, 64, 62, None, 70, 69, 67, None, 65, 64, 61]  # 2小節に1フレーズ
nbars = int(total / bar) + 1
pianob = np.zeros(N, np.float32); strb = np.zeros(N, np.float32); bassb = np.zeros(N, np.float32); bellb = np.zeros(N, np.float32)
arp = [0, 1, 2, 1, 0 + 12, 2, 1, 2]
for b in range(nbars):
    ch = prog[b % 4]; t0 = b * bar
    add(strb, t0, strings([midi(n) for n in ch] + [midi(ch[0] + 12)], bar + 0.6), 0.5)
    add(bassb, t0, bass(midi(ch[0] - 12), bar), 0.9)
    tones = [ch[0] + 12, ch[1] + 12, ch[2] + 12]
    for k, a in enumerate(arp):
        n = (tones[0] + 12) if a == 12 else tones[a]
        add(pianob, t0 + k * beat / 2, piano(midi(n)), 0.22 if k % 4 == 0 else 0.15)
    if b >= 2:
        m = melody[(b % 4) * 3:(b % 4) * 3 + 3]
        for k, n in enumerate(m):
            if n: add(bellb, t0 + k * beat * 1.33, bell(midi(n + 12)), 0.12)
score = pianob * 0.9 + strb * 0.55 + bassb * 0.6 + bellb
ir_t = np.arange(int(2.2 * SR)) / SR
ir = (rng.standard_normal(len(ir_t)) * np.exp(-ir_t * 3.2)).astype(np.float32); ir[0] = 6
score = fftconvolve(score, ir, mode="full")[:N].astype(np.float32)
score /= max(1e-6, np.abs(score).max())
music = score * 0.85 + drone * 0.18 + heart * 0.25 + hits * 0.5
fade = np.minimum(1, np.minimum(t / 1.5, (total - t) / 2.0))
music *= fade
# ナレーション中はダッキング
env = lp(np.abs(voice), 0.0005) * 8
music *= 1 / (1 + np.clip(env, 0, 1.5) * 0.6)
mix = voice + music * 0.5
mix /= max(1e-6, np.abs(mix).max()) / 0.92
write_wav(WORK / "audio.wav", mix)
write_wav(WORK / "music_only.wav", music / max(1e-6, np.abs(music).max()) * 0.8)

if os.environ.get("AUDIO_ONLY"):
    # 既存の映像トラックはそのままに、音声だけ差し替える
    src = OUT / "breach_top5_short.mp4"; tmp = WORK / "video_only.mp4"
    subprocess.run(["ffmpeg", "-y", "-v", "error", "-i", str(src), "-map", "0:v", "-c", "copy", str(tmp)], check=True)
    subprocess.run(["ffmpeg", "-y", "-v", "error", "-i", str(tmp), "-i", str(WORK / "audio.wav"), "-map", "0:v", "-map", "1:a",
                    "-c:v", "copy", "-c:a", "aac", "-b:a", "192k", "-shortest", "-movflags", "+faststart", str(src)], check=True)
    subprocess.run(["ffmpeg", "-y", "-v", "error", "-i", str(src), "-c:v", "libx264", "-profile:v", "main", "-level", "4.1",
                    "-pix_fmt", "yuv420p", "-preset", "slow", "-b:v", "1400k", "-maxrate", "2000k", "-bufsize", "4000k",
                    "-c:a", "aac", "-b:a", "160k", "-ar", "44100", "-ac", "2", "-movflags", "+faststart", "-tag:v", "avc1",
                    str(OUT / "breach_top5_short_compat.mp4")], check=True)
    print("audio replaced"); raise SystemExit

# ---- ビジュアル素材 ----
def make_logo_plate(rank, name, sub):
    """公式ロゴ画像が無い場合の社名ロゴプレート"""
    p = LOGOS / f"{rank}.png"
    if p.exists():
        im = Image.open(p).convert("RGBA"); im.thumbnail((640, 300))
        plate = Image.new("RGBA", (720, 360), (255, 255, 255, 235))
        plate.paste(im, ((720 - im.width) // 2, (360 - im.height) // 2), im)
        return plate
    plate = Image.new("RGBA", (720, 300), (0, 0, 0, 0))
    d = ImageDraw.Draw(plate)
    d.rounded_rectangle((0, 0, 719, 299), 28, fill=(245, 245, 245, 240), outline=(200, 20, 30, 255), width=6)
    fs = 120
    while d.textlength(name, font=font(fs)) > 640: fs -= 4
    tw = d.textlength(name, font=font(fs))
    d.text(((720 - tw) / 2, 150 - fs * 0.62), name, font=font(fs), fill=(20, 20, 20))
    sw = d.textlength(sub, font=font(36))
    d.text(((720 - sw) / 2, 228), sub, font=font(36), fill=(90, 90, 90))
    return plate

plates = {r["rank"]: make_logo_plate(r["rank"], SHORT[r["rank"]], SUB[r["rank"]]) for r in top5}

# 背景: 暗い赤黒 + 2進数レイン + スキャンライン + ビネット
yy, xx = np.mgrid[0:H, 0:W]
vign = 1 - np.clip(((xx - W / 2) ** 2 / (W * 0.75) ** 2 + (yy - H / 2) ** 2 / (H * 0.62) ** 2), 0, 1)
vign = (vign ** 1.4)[..., None]
scan = (0.82 + 0.18 * (yy % 4 < 2))[..., None]
base_grad = np.stack([22 + 40 * (yy / H), 2 + 4 * (yy / H), 6 + 6 * (yy / H)], -1)
noise_tex = [rng.integers(0, 40, (H // 4, W // 4), dtype=np.uint8) for _ in range(6)]
COLS = 36; colw = W // COLS
rain_y = rng.uniform(-H, H, COLS); rain_v = rng.uniform(180, 520, COLS)
rain_chars = [[random.choice("01") for _ in range(60)] for _ in range(COLS)]
f_rain = font(30)

def background(ti):
    img = base_grad.copy()
    n = np.kron(noise_tex[int(ti * 20) % 6], np.ones((4, 4), np.uint8))[..., None].astype(np.float32)
    img = img + n * np.array([0.6, 0.15, 0.2])
    pulse = 0.85 + 0.15 * math.sin(ti * 2 * math.pi * 0.6)
    img = img * vign * scan * pulse
    im = Image.fromarray(np.clip(img, 0, 255).astype(np.uint8))
    d = ImageDraw.Draw(im, "RGBA")
    for c in range(COLS):
        y0 = (rain_y[c] + rain_v[c] * ti) % (H + 900) - 900
        for k in range(18):
            a = int(75 * (k / 18))
            d.text((c * colw + 6, y0 + k * 34), rain_chars[c][(k + int(ti * 8)) % 60], font=f_rain, fill=(200, 20, 30, a))
    return im

def glitch(im, amount):
    if amount <= 0: return im
    a = np.array(im)
    for _ in range(int(6 * amount)):
        y = random.randint(0, H - 40); h = random.randint(6, 40); s = random.randint(-60, 60)
        a[y:y + h] = np.roll(a[y:y + h], s, axis=1)
    r = np.roll(a[..., 0], int(8 * amount), axis=1); a[..., 0] = r
    return Image.fromarray(a)

def ctext(d, y, s, f, fill, stroke=0, sfill=(0, 0, 0)):
    tw = d.textlength(s, font=f); d.text(((W - tw) / 2, y), s, font=f, fill=fill, stroke_width=stroke, stroke_fill=sfill)

def ease(x): x = max(0, min(1, x)); return 1 - (1 - x) ** 3

F = {k: font(v) for k, v in dict(h1=120, h2=86, h3=60, b=46, s=36, xs=30, rank=260, num=150).items()}

def fmt_count(n):
    man = n / 10000
    return f"{man:,.0f}万件"

def draw_header(d, ti):
    d.rectangle((0, 0, W, 150), fill=(0, 0, 0, 170))
    ctext(d, 30, "日本企業 情報流出ランキング", F["b"], (235, 235, 235))
    ctext(d, 92, "2025.11 – 2026.11  公表件数ベース", F["xs"], (200, 60, 60))
    if int(ti * 2) % 2 == 0:
        d.ellipse((60, 56, 84, 80), fill=(230, 0, 20)); d.text((94, 50), "REC", font=F["xs"], fill=(230, 0, 20))

def frame_intro(lt, dur, ti):
    im = background(ti); d = ImageDraw.Draw(im, "RGBA")
    a = ease(lt / 0.8)
    ctext(d, 420, "⚠ WARNING ⚠" if False else "WARNING", F["h2"], (230, 0, 20, int(255 * a)))
    ctext(d, 600, "情報流出", F["h1"], (255, 255, 255, int(255 * a)), 4, (120, 0, 0))
    ctext(d, 750, "ワースト", F["h1"], (255, 255, 255, int(255 * ease((lt - .3) / .8))), 4, (120, 0, 0))
    sc = ease((lt - 0.8) / 0.6)
    if sc > 0:
        f5 = font(int(420 * (2 - sc)))
        ctext(d, 880 + (1 - sc) * -100, "5", f5, (220, 0, 20, int(255 * sc)), 6, (0, 0, 0))
    ctext(d, 1420, "過去1年で最も多く", F["b"], (220, 220, 220, int(255 * ease((lt - 1.2) / .6))))
    ctext(d, 1490, "個人情報が流出した企業", F["b"], (220, 220, 220, int(255 * ease((lt - 1.4) / .6))))
    return glitch(im, 1.5 if lt < 0.25 or (lt % 2.3) < 0.08 else 0)

def frame_rank(r, lt, dur, ti):
    im = background(ti); d = ImageDraw.Draw(im, "RGBA"); draw_header(d, ti)
    rk = r["rank"]
    # 赤いフラッシュ
    if lt < 0.25: d.rectangle((0, 0, W, H), fill=(200, 0, 0, int(140 * (1 - lt / 0.25))))
    a = ease(lt / 0.5)
    ctext(d, 230, f"第{rk}位", font(int(170 + 60 * (1 - a))), (230, 20, 30, int(255 * a)), 5, (0, 0, 0))
    # ロゴ
    pa = ease((lt - 0.4) / 0.6)
    if pa > 0:
        pl = plates[rk].copy(); pl.putalpha(pl.getchannel("A").point(lambda v: int(v * pa)))
        im.paste(pl, ((W - pl.width) // 2, 520 + int(40 * (1 - pa))), pl)
        d = ImageDraw.Draw(im, "RGBA")
    # 件数カウントアップ
    ca = ease((lt - 0.8) / 1.3)
    if lt > 0.9:
        n = int(r["count"] * ca)
        ctext(d, 900, "流出件数（最大・可能性含む）", F["s"], (210, 210, 210))
        s = fmt_count(n)
        ctext(d, 960, s, F["num"], (255, 40, 50), 6, (40, 0, 0))
        ctext(d, 1130, f"{r['count']:,} 件", F["b"], (240, 240, 240, int(255 * ca)))
    ia = ease((lt - 1.9) / 0.5)
    if ia > 0:
        d.rounded_rectangle((90, 1250, W - 90, 1560), 22, fill=(0, 0, 0, int(170 * ia)), outline=(180, 0, 20, int(255 * ia)), width=3)
        ctext(d, 1280, "原因", F["xs"], (200, 60, 60, int(255 * ia)))
        cause = r["cause"]
        fs = 46
        while d.textlength(cause, font=font(fs)) > W - 240: fs -= 2
        ctext(d, 1325, cause, font(fs), (255, 255, 255, int(255 * ia)))
        ctext(d, 1410, "公表日", F["xs"], (200, 60, 60, int(255 * ia)))
        ds = r["date"].replace("-", ".")
        ctext(d, 1455, ds, F["b"], (255, 255, 255, int(255 * ia)))
    na = ease((lt - 2.3) / 0.5)
    if na > 0:
        note = "※" + r["note"]
        fs = 30
        while d.textlength(note, font=font(fs)) > W - 120: fs -= 2
        ctext(d, 1600, note, font(fs), (190, 190, 190, int(230 * na)))
    # 下部の警告テープ
    tape = Image.new("RGBA", (W + 400, 70), (200, 0, 20, 220)); td = ImageDraw.Draw(tape)
    msg = "  DATA BREACH  ●  情報流出  ●  " * 6
    off = int(ti * 160) % 600
    td.text((-off, 12), msg, font=F["s"], fill=(0, 0, 0))
    im.paste(tape, (-200, 1760), tape)
    g = 1.6 if lt < 0.2 else (0.8 if (lt % 3.1) < 0.06 else 0)
    if rk == 1 and lt < 0.5: g = 2.5
    return glitch(im, g)

def frame_outro(lt, dur, ti):
    im = background(ti); d = ImageDraw.Draw(im, "RGBA")
    a = ease(lt / 0.8)
    ctext(d, 360, "あなたの情報も", F["h2"], (255, 255, 255, int(255 * a)), 3, (60, 0, 0))
    ctext(d, 480, "すでに漏れている", F["h2"], (230, 20, 30, int(255 * ease((lt - .4) / .8))), 3, (0, 0, 0))
    ctext(d, 600, "かもしれない", F["h2"], (255, 255, 255, int(255 * ease((lt - .8) / .8))), 3, (60, 0, 0))
    b = ease((lt - 2.2) / 0.8)
    for i, s in enumerate(["✓ パスワードの使い回しをやめる", "✓ 二段階認証を設定する", "✓ 不審なメール・SMSは開かない"]):
        d.text((180, 860 + i * 100), s.replace("✓", "■"), font=F["b"], fill=(235, 235, 235, int(255 * ease((lt - 1.4 - i * .3) / .6))))
    tot = sum(x["count"] for x in top5)
    ctext(d, 1260, "ワースト5 合計", F["s"], (200, 200, 200, int(255 * b)))
    ctext(d, 1310, f"約{tot/1e8:.2f}億件", F["h2"], (255, 40, 50, int(255 * b)), 4, (0, 0, 0))
    ctext(d, 1560, "出典：各社公表資料・報道（東京商工リサーチ等）", F["xs"], (170, 170, 170, int(220 * b)))
    ctext(d, 1605, "件数は「最大」「可能性」「延べ」を含む公表値", F["xs"], (170, 170, 170, int(220 * b)))
    if lt > dur - 1.0: d.rectangle((0, 0, W, H), fill=(0, 0, 0, int(255 * (lt - (dur - 1.0)))))
    return glitch(im, 1.2 if lt < 0.2 else 0)

# ---- レンダリング (ffmpeg へパイプ) ----
out = OUT / "breach_top5_short.mp4"
cmd = ["ffmpeg", "-y", "-loglevel", "error", "-f", "rawvideo", "-pix_fmt", "rgb24", "-s", f"{W}x{H}", "-r", str(FPS), "-i", "-",
       "-i", str(WORK / "audio.wav"), "-c:v", "libx264", "-preset", "medium", "-crf", "27", "-pix_fmt", "yuv420p",
       "-c:a", "aac", "-b:a", "192k", "-shortest", "-movflags", "+faststart", str(out)]
p = subprocess.Popen(cmd, stdin=subprocess.PIPE)
nf = int(total * FPS)
for fi in range(nf):
    ti = fi / FPS
    si = int(np.searchsorted(starts, ti, side="right") - 1)
    kind, d, _, dur = scenes[si]; lt = ti - starts[si]
    if kind == "intro": im = frame_intro(lt, dur, ti)
    elif kind == "rank": im = frame_rank(d, lt, dur, ti)
    else: im = frame_outro(lt, dur, ti)
    p.stdin.write(im.convert("RGB").tobytes())
    if fi % 150 == 0: print(f"frame {fi}/{nf}", flush=True)
    if fi in (int((starts[1] + 4) * FPS), int((starts[5] + 4) * FPS), int((starts[6] + 4) * FPS)):
        im.convert("RGB").save(OUT / f"preview_{fi}.jpg", quality=85)
p.stdin.close(); p.wait()
print("done", out)
