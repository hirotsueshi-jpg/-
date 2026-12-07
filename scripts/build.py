"""Build the static site from posts/*.md into site/ (published to GitHub Pages).

Posts with `draft: true` are skipped.
"""

import html
import json
import re
import shutil
from datetime import datetime, timezone
from pathlib import Path

import markdown

ROOT = Path(__file__).resolve().parent.parent
CONFIG = json.loads((ROOT / "config.json").read_text(encoding="utf-8"))
POSTS = ROOT / "posts"
OUT = ROOT / "site"
BASE = CONFIG["base_url"].rstrip("/")

CSS = """
:root{--bg:#fafaf7;--fg:#1d1d1f;--muted:#6b6b70;--line:#e4e3dd;--accent:#b3261e;--card:#fff}
@media (prefers-color-scheme:dark){:root{--bg:#141416;--fg:#ececec;--muted:#a0a0a6;--line:#2c2c30;--accent:#ff7a70;--card:#1c1c1f}}
*{box-sizing:border-box}body{margin:0;background:var(--bg);color:var(--fg);font:17px/1.8 -apple-system,"Hiragino Sans","Noto Sans JP",sans-serif}
a{color:var(--accent)}header,main,footer{max-width:720px;margin:0 auto;padding:0 16px}
header{padding-top:20px;border-bottom:1px solid var(--line)}header a{color:var(--fg);text-decoration:none}
header h1{font-size:1.3rem;margin:0 0 4px}header p{color:var(--muted);font-size:.85rem;margin:0 0 14px}
h2{font-size:1.15rem;line-height:1.5;margin:2em 0 .3em;padding-top:1em;border-top:1px solid var(--line)}
.post-title{font-size:1.5rem;line-height:1.4;margin:1em 0 .2em}.meta{color:var(--muted);font-size:.85rem}
.tag{display:inline-block;font-size:.75rem;border:1px solid var(--line);border-radius:99px;padding:0 10px;margin:0 4px 4px 0;color:var(--muted)}
ul.list{list-style:none;padding:0}ul.list li{background:var(--card);border:1px solid var(--line);border-radius:12px;padding:14px 16px;margin:12px 0}
ul.list a{font-weight:700;text-decoration:none;color:var(--fg)}em{color:var(--muted);font-style:normal;font-size:.8rem}
.cta{background:var(--card);border:1px solid var(--line);border-radius:12px;padding:16px;margin:2em 0;text-align:center}
.cta a{display:block;margin:8px 0;padding:12px;border-radius:10px;background:var(--accent);color:#fff;text-decoration:none;font-weight:700}
.table{overflow-x:auto;margin:1em 0}.table table{border-collapse:collapse;font-size:.85rem;min-width:560px}
.table th,.table td{border:1px solid var(--line);padding:6px 8px;text-align:left;vertical-align:top}
.table th{background:var(--card)}
.video.wide{aspect-ratio:16/9;max-width:none}
.weekly{display:block;background:var(--card);border:2px solid var(--accent);border-radius:12px;padding:14px 16px;margin:16px 0;text-decoration:none;color:var(--fg)}
.weekly b{color:var(--accent)}
.video{position:relative;aspect-ratio:9/16;max-width:360px;margin:1em auto;border-radius:12px;overflow:hidden;background:#000}
.video iframe{position:absolute;inset:0;width:100%;height:100%;border:0}
.script{background:var(--card);border:1px solid var(--line);border-radius:12px;padding:12px 16px;margin:2em 0}
.script summary{font-weight:700;cursor:pointer}.script p{font-size:.95rem}
.note{font-size:.8rem;color:var(--muted)}footer{padding:30px 16px 50px;color:var(--muted);font-size:.8rem}
"""


def wrap_tables(h: str) -> str:
    """Let wide tables scroll sideways on phones instead of breaking the layout."""
    return h.replace("<table>", '<div class="table"><table>').replace("</table>", "</table></div>")


def parse_post(path: Path) -> dict | None:
    text = path.read_text(encoding="utf-8")
    m = re.match(r"^---\n(.*?)\n---\n(.*)$", text, re.S)
    if not m:
        return None
    meta = {}
    for line in m.group(1).splitlines():
        if ":" in line:
            k, v = line.split(":", 1)
            meta[k.strip()] = v.strip()
    if meta.get("draft", "false").lower() == "true":
        return None
    body = re.sub(r"<!--.*?-->", "", m.group(2), flags=re.S)
    return {
        "slug": path.stem,
        "title": meta.get("title", path.stem),
        "date": meta.get("date", path.stem),
        "tags": [t.strip() for t in meta.get("tags", "").split(",") if t.strip()],
        "youtube": youtube_id(meta.get("youtube", "")),
        "html": wrap_tables(markdown.markdown(body, extensions=["tables"])),
        "text": re.sub(r"\s+", " ", re.sub(r"[#*\[\]()]", "", body)).strip(),
    }


def youtube_id(value: str) -> str:
    """Accept a YouTube URL (watch / youtu.be / shorts) or a bare video id."""
    m = re.search(r"(?:v=|youtu\.be/|shorts/|embed/)([A-Za-z0-9_-]{11})", value) or re.fullmatch(r"([A-Za-z0-9_-]{11})", value)
    return m.group(1) if m else ""


def video_html(p: dict) -> tuple[str, str]:
    """(player at the top, script section at the bottom) for a post."""
    player = ""
    if p["youtube"]:
        player = ('<div class="video"><iframe src="https://www.youtube-nocookie.com/embed/'
                  f'{p["youtube"]}" title="動画で見る" allowfullscreen loading="lazy"></iframe></div>')
    data = ROOT / "data" / "videos" / f"{p['slug']}.json"
    script = ""
    if p["youtube"] and data.exists():
        v = json.loads(data.read_text(encoding="utf-8"))
        paras = "".join(f"<p>{html.escape(s['narration'])}</p>" for s in v["slides"])
        script = f'<details class="script"><summary>動画の台本を読む</summary>{paras}</details>'
    return player, script


def ad_slot() -> str:
    if not CONFIG.get("adsense_client"):
        return ""
    c = html.escape(CONFIG["adsense_client"])
    return (f'<ins class="adsbygoogle" style="display:block" data-ad-client="{c}" '
            'data-ad-format="auto" data-full-width-responsive="true"></ins>'
            "<script>(adsbygoogle=window.adsbygoogle||[]).push({});</script>")


def cta() -> str:
    links = []
    for key in ("newsletter", "support"):
        url = CONFIG.get(f"{key}_url")
        if url:
            links.append(f'<a href="{html.escape(url)}">{html.escape(CONFIG[key + "_label"])}</a>')
    return f'<div class="cta">{"".join(links)}</div>' if links else ""


def page(title: str, body: str, description: str, path: str) -> str:
    t = html.escape(title)
    head_ads = ""
    if CONFIG.get("adsense_client"):
        head_ads = ('<script async src="https://pagead2.googlesyndication.com/pagead/js/adsbygoogle.js'
                    f'?client={html.escape(CONFIG["adsense_client"])}" crossorigin="anonymous"></script>')
    if CONFIG.get("goatcounter"):  # cookie-free access counter (no consent banner needed)
        gc = html.escape(CONFIG["goatcounter"])
        head_ads += f'<script data-goatcounter="https://{gc}.goatcounter.com/count" async src="//gc.zgo.at/count.js"></script>'
    return f"""<!doctype html><html lang="ja"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1">
<title>{t}</title><meta name="description" content="{html.escape(description[:120])}">
<meta property="og:title" content="{t}"><meta property="og:description" content="{html.escape(description[:120])}">
<meta property="og:type" content="article"><meta property="og:url" content="{BASE}/{path}">
<link rel="alternate" type="application/rss+xml" href="{BASE}/feed.xml">
<style>{CSS}</style>{head_ads}</head><body>
<header><a href="{BASE}/"><h1>{html.escape(CONFIG['site_title'])}</h1></a><p>{html.escape(CONFIG['site_description'])}</p></header>
<main>{body}</main>
<footer><a href="{BASE}/about.html">このサイトについて</a> ・ <a href="{BASE}/privacy.html">プライバシーポリシー</a> ・ <a href="{BASE}/feed.xml">RSS</a><br>
記事の要約・解説はAIの下書きを編集者が確認して掲載しています。詳細は各出典元の記事をご確認ください。</footer>
</body></html>"""


def main() -> None:
    posts = [p for p in (parse_post(f) for f in sorted(POSTS.glob("*.md"), reverse=True)) if p]
    if OUT.exists():
        shutil.rmtree(OUT)
    OUT.mkdir()

    for p in posts:
        tags = "".join(f'<span class="tag">{html.escape(t)}</span>' for t in p["tags"])
        player, script = video_html(p)
        body = (f'<h1 class="post-title">{html.escape(p["title"])}</h1><p class="meta">{p["date"]}</p>{tags}'
                f"{player}{ad_slot()}{p['html']}{script}{cta()}{ad_slot()}")
        (OUT / f"{p['slug']}.html").write_text(page(f"{p['title']}｜{CONFIG['site_title']}", body, p["text"], f"{p['slug']}.html"), encoding="utf-8")

    # Weekly long-form videos: one page per week once it is on YouTube.
    weeks = []
    for f in sorted((ROOT / "data" / "videos").glob("week-*.json"), reverse=True):
        v = json.loads(f.read_text(encoding="utf-8"))
        vid = youtube_id(v.get("youtube", ""))
        if not vid:
            continue
        weeks.append((f.stem, v))
        links = "".join(
            f'<li><a href="{BASE}/{q["slug"]}.html">{html.escape(q["title"])}</a></li>' for q in v["posts"]
        )
        paras = "".join(f"<p>{html.escape(s['narration'])}</p>" for s in v["slides"])
        body = (f'<h1 class="post-title">{html.escape(v["youtube_title"])}</h1><p class="meta">{html.escape(v["span"])}</p>'
                f'<div class="video wide"><iframe src="https://www.youtube-nocookie.com/embed/{vid}" title="動画で見る" '
                f'allowfullscreen loading="lazy"></iframe></div>{ad_slot()}'
                f'<h2>今週の記事</h2><ul>{links}</ul>'
                f'<details class="script"><summary>動画の台本を読む</summary>{paras}</details>{cta()}{ad_slot()}')
        (OUT / f"{f.stem}.html").write_text(
            page(f"{v['youtube_title']}｜{CONFIG['site_title']}", body, v["youtube_title"], f"{f.stem}.html"), encoding="utf-8")
    weekly_banner = ""
    if weeks:
        slug, v = weeks[0]
        weekly_banner = (f'<a class="weekly" href="{BASE}/{slug}.html"><b>▶ 今週のまとめ動画</b>（{html.escape(v["span"])}）<br>'
                         f'{html.escape(v["youtube_title"])}</a>')

    items = "".join(
        f'<li><a href="{BASE}/{p["slug"]}.html">{html.escape(p["title"])}</a><br>'
        f'<span class="meta">{p["date"]}</span><br><span class="note">{html.escape(p["text"][:90])}…</span></li>'
        for p in posts
    ) or "<li>まだ記事がありません。</li>"
    (OUT / "index.html").write_text(page(CONFIG["site_title"], f'{weekly_banner}{cta()}<ul class="list">{items}</ul>', CONFIG["site_description"], ""), encoding="utf-8")

    about = f"""<h1 class="post-title">このサイトについて</h1>
<p>{html.escape(CONFIG['site_description'])}</p>
<p>報道各社のニュース見出しをもとにAIが要約の下書きを作り、労働組合に詳しい編集者が内容を確認・加筆して公開しています。
各記事の本文・詳細は出典元のサイトでご確認ください。誤りに気づかれた場合はお知らせください。</p>
<p>本サイトの解説は一般的な情報提供を目的としたもので、個別の法律相談に代わるものではありません。</p>
<p>本サイトは個人が運営する情報サイトで、日本労働組合総連合会（連合）および各労働組合・官公庁の公式サイトではありません。
各団体・官公庁の発表は、出典を明記して紹介しています。</p>"""
    (OUT / "about.html").write_text(page("このサイトについて", about, CONFIG["site_description"], "about.html"), encoding="utf-8")

    privacy = """<h1 class="post-title">プライバシーポリシー</h1>
<h2>広告について</h2><p>当サイトは第三者配信の広告サービス（Google アドセンス等）を利用することがあります。広告配信事業者は、ユーザーの興味に応じた広告を表示するためにCookieを使用することがあります。Cookieを無効にする方法やGoogleアドセンスについては、<a href="https://policies.google.com/technologies/ads?hl=ja">Googleの広告に関するポリシー</a>をご覧ください。</p>
<h2>アクセス解析について</h2><p>当サイトは、どの記事がどれだけ読まれているかを知るために、アクセス解析ツール「GoatCounter」を利用しています。GoatCounterはCookieを使用せず、閲覧したページ、参照元（どのサイトから来たか）、ブラウザの種類、画面の大きさ、おおまかな国・地域などを匿名で集計するもので、個人を特定する情報は収集しません。詳しくは<a href="https://www.goatcounter.com/help/privacy">GoatCounterのプライバシーポリシー</a>をご覧ください。</p>
<h2>免責事項</h2><p>当サイトの情報の正確性には努めていますが、内容を保証するものではありません。当サイトの情報によって生じた損害について責任を負いかねます。</p>
<h2>著作権</h2><p>引用・出典元の記事の著作権は各報道機関に帰属します。当サイトの要約・解説は独自に作成したものです。</p>"""
    (OUT / "privacy.html").write_text(page("プライバシーポリシー", privacy, "プライバシーポリシー", "privacy.html"), encoding="utf-8")

    now = datetime.now(timezone.utc).strftime("%a, %d %b %Y %H:%M:%S +0000")
    rss_items = "".join(
        f"<item><title>{html.escape(p['title'])}</title><link>{BASE}/{p['slug']}.html</link>"
        f"<guid>{BASE}/{p['slug']}.html</guid><description>{html.escape(p['text'][:200])}</description></item>"
        for p in posts[:30]
    )
    (OUT / "feed.xml").write_text(
        f'<?xml version="1.0" encoding="UTF-8"?><rss version="2.0"><channel><title>{html.escape(CONFIG["site_title"])}</title>'
        f"<link>{BASE}/</link><description>{html.escape(CONFIG['site_description'])}</description><lastBuildDate>{now}</lastBuildDate>{rss_items}</channel></rss>",
        encoding="utf-8",
    )
    urls = [f"{BASE}/"] + [f"{BASE}/{p['slug']}.html" for p in posts] + [f"{BASE}/{w}.html" for w, _ in weeks]
    (OUT / "sitemap.xml").write_text(
        '<?xml version="1.0" encoding="UTF-8"?><urlset xmlns="http://www.sitemaps.org/schemas/sitemap/0.9">'
        + "".join(f"<url><loc>{u}</loc></url>" for u in urls) + "</urlset>", encoding="utf-8")
    (OUT / "robots.txt").write_text(f"User-agent: *\nAllow: /\nSitemap: {BASE}/sitemap.xml\n", encoding="utf-8")
    print(f"built {len(posts)} posts -> site/")


if __name__ == "__main__":
    main()
