"""Turn collected headlines into a draft digest post using Claude.

Reads build/candidates.json, writes posts/YYYY-MM-DD.md.
The post comes as a pull request: reviewing and merging it is what publishes it
(the file is already marked draft: false, so there is nothing to flip by hand).

Usage:
  python scripts/summarize.py           # calls the Claude API (needs ANTHROPIC_API_KEY)
  python scripts/summarize.py --mock    # no API call; writes a sample draft for testing
"""

import json
import sys
from datetime import datetime, timedelta, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
CONFIG = json.loads((ROOT / "config.json").read_text(encoding="utf-8"))
CANDIDATES = ROOT / "build" / "candidates.json"
POSTS = ROOT / "posts"
SEEN_PATH = ROOT / "data" / "seen.json"
JST = timezone(timedelta(hours=9))

MODEL = "claude-opus-5-5"

SYSTEM = """あなたは労働組合・労使関係に詳しい編集者です。日本の労働ニュースの見出し一覧から、
働く人と労働組合関係者にとって重要なものを選び、毎日のニュースまとめの下書きを作ります。

編集方針:
- 最も重視するのは「現場で働く人の仕事と暮らしに直接、大きく影響するニュース」です。たとえば、
  賃金・最低賃金・ボーナス、労働時間・残業・休日、雇用の安定（解雇・雇い止め・非正規の待遇）、
  職場の安全・労災・ハラスメント、社会保険・年金・育児や介護の休業制度、ストライキや労使交渉の結果などです。
- 「自分の給料や働き方に何が起きるか」がはっきりするニュースほど上位にし、items は影響が大きい順に並べます。
- 全国の働く人に影響するニュース（法律・制度の見直し、全国的な春闘方針や交渉結果など）を、特定の地域だけのニュース（ある県の最低賃金など）より上位にします。地域のニュースは、まとめられるものは「各地の最低賃金」のように1つにまとめます。
- 連合（日本労働組合総連合会）と加盟産別・単組（UAゼンセン、自動車総連、電機連合、JAM、基幹労連、自治労、情報労連、電力総連、私鉄総連、JP労組など）の動きは、
  働く人への影響があるもの（賃上げ要求・交渉結果・政策要請など）を優先します。組織内の行事・研修・講演など、現場への影響が小さいものは他に候補がない場合だけ選びます。
- 全労連・全労協や共産党系の団体・媒体のニュースは選びません。
- 日本国内のニュースだけを選びます。海外の労働組合や外国の労働法制のニュースは選びません。
- 「公式発表」と付いた候補（連合、JAM、金属労協、自動車総連の公式サイト、厚生労働省）は一次情報なので優先します。報道と同じ出来事なら1つにまとめ、公式発表も出典に含めます。

厳守すること:
- 事実として書いてよいのは、渡された見出しと媒体名から読み取れることだけです。見出しにない数字・人名・経緯を足さないでください。
- 記事本文の文章を再現しないでください。自分の言葉で短くまとめます。
- 影響を受ける人の範囲を正しく書いてください。産別（産業別労働組合）の方針や要求は、その産別に加盟する組合の組合員に関わるもので、すべての組合員に関わるわけではありません。「組合員の方は」のように範囲をぼかさず、「基幹労連に加盟する組合の組合員は」「鉄鋼や造船で働く人は」のように、関係する人たちを具体的に書いてください。
- 「解説の下書き」は一般的な制度知識や背景に基づく補足です。確信が持てない点は「〜と考えられる」「要確認」と明記してください。編集者が後で確認・加筆します。
- 同じ出来事を報じた見出しは1つにまとめ、sources に複数の媒体を入れてください。
- 労働と関係の薄いもの（例: スポーツ選手会の話題でも労使問題でなければ除外）、広告・PR記事は除外します。
- 特定の政党・団体への支持や批判はせず、中立に書きます。
- やさしい日本語で、専門用語には短い説明を添えます。"""

SCHEMA = {
    "type": "object",
    "properties": {
        "title": {"type": "string", "description": "記事タイトル（30字以内、その日の一番大きな話題を含める）"},
        "lead": {"type": "string", "description": "今日のまとめ（2〜3文）。働く人への影響が一番大きいニュースから書く"},
        "items": {
            "type": "array",
            "items": {
                "type": "object",
                "properties": {
                    "headline": {"type": "string", "description": "見出し（自分の言葉で）"},
                    "category": {
                        "type": "string",
                        "enum": ["春闘・賃金", "労働争議・スト", "労働法・制度", "組合の動き", "職場の問題", "その他"],
                    },
                    "summary": {"type": "string", "description": "何が起きたか（見出しから読み取れる範囲、1〜2文）"},
                    "commentary": {"type": "string", "description": "解説の下書き（2〜3文）。現場で働く人の給料・働き方・手続きに具体的に何が起きるか、職場や給与明細で確認すべきことを中心に書く"},
                    "source_indexes": {
                        "type": "array",
                        "items": {"type": "integer"},
                        "description": "根拠とした候補の番号",
                    },
                },
                "required": ["headline", "category", "summary", "commentary", "source_indexes"],
                "additionalProperties": False,
            },
        },
        "tags": {"type": "array", "items": {"type": "string"}, "description": "記事のタグ（3〜6個）"},
        "x_post": {
            "type": "string",
            "description": (
                "X（旧Twitter）で記事を紹介する投稿文の案。全角120字以内。URLは入れない。"
                "一番大きな話題を具体的に1つ挙げ、読みたくなる書き出しにする。要求・決定・発表などは誰がしたか（団体名）を必ず書き、"
                "複数の団体の数字を並べるときはどの数字がどの団体のものかはっきりさせる。末尾にハッシュタグを2〜3個（例: #連合 #春闘 #労働組合）"
            ),
        },
    },
    "required": ["title", "lead", "items", "tags", "x_post"],
    "additionalProperties": False,
}


def call_claude(candidates: list[dict]) -> dict:
    import os

    import anthropic

    if not os.environ.get("ANTHROPIC_API_KEY"):
        raise SystemExit(
            "APIキーが見つかりません。GitHubの Settings → Secrets and variables → Actions に "
            "ANTHROPIC_API_KEY という名前で登録してください。"
        )

    listing = "\n".join(
        f"[{i}] {c['title']}（{c['source'] or '媒体不明'}{'・公式発表' if c.get('official') else ''}）"
        for i, c in enumerate(candidates)
    )
    prompt = (
        f"今日は{datetime.now(JST):%Y年%m月%d日}です。以下は直近の労働関連ニュースの見出し候補です。\n"
        f"重要なものを最大{CONFIG['max_items_per_post']}件選んで、まとめ記事の下書きを作ってください。\n\n{listing}"
    )

    client = anthropic.Anthropic()
    response = client.beta.messages.create(
        model=MODEL,
        max_tokens=16000,
        system=SYSTEM,
        messages=[{"role": "user", "content": prompt}],
        output_config={"effort": "medium", "format": {"type": "json_schema", "schema": SCHEMA}},
        # If the main model declines, the API retries on a fallback model in the same call.
        betas=["server-side-fallback-2026-07-01"],
        fallbacks="default",
    )
    if response.stop_reason == "refusal":
        raise SystemExit(f"Claude declined the request: {response.stop_details}")
    if response.stop_reason == "max_tokens":
        raise SystemExit("Response was cut off (max_tokens). Try lowering max_items_per_post.")
    text = "".join(b.text for b in response.content if b.type == "text")
    print(f"usage: in={response.usage.input_tokens} out={response.usage.output_tokens}")
    return json.loads(text)


def mock(candidates: list[dict]) -> dict:
    picks = list(range(min(3, len(candidates))))
    return {
        "title": "（テスト）今日の労働ニュース",
        "lead": "これはAPIを呼ばずに作ったテスト用の下書きです。",
        "items": [
            {
                "headline": candidates[i]["title"],
                "category": "その他",
                "summary": "テスト用の要約です。",
                "commentary": "テスト用の解説です。",
                "source_indexes": [i],
            }
            for i in picks
        ],
        "tags": ["テスト"],
        "x_post": "（テスト）今日の労働ニュースをまとめました。 #連合 #春闘",
    }


def render(digest: dict, candidates: list[dict], date: str) -> str:
    lines = [
        "---",
        f"title: {digest['title']}",
        f"date: {date}",
        f"tags: {', '.join(digest['tags'])}",
        "draft: false",
        "---",
        "",
        "<!-- このプルリクエストをマージすると、そのまま公開されます。直したいところは、マージする前に直してください。",
        "     「解説」はAIの下書きです。あなたの言葉で加筆すると記事の価値が上がります。 -->",
        "",
        digest["lead"],
        "",
    ]
    for item in digest["items"]:
        lines += [f"## {item['headline']}", "", f"*{item['category']}*", "", item["summary"], ""]
        lines += [f"**解説**: {item['commentary']}", ""]
        srcs = [candidates[i] for i in item["source_indexes"] if 0 <= i < len(candidates)]
        if srcs:
            lines.append("出典: " + " / ".join(f"[{s['source'] or '記事'}]({s['url']})" for s in srcs))
            # Some official sources require a specific credit line (e.g. 厚生労働省 / PDL1.0).
            attributions = {o["name"]: o["attribution"] for o in CONFIG.get("official_sources", []) if o.get("attribution")}
            for src in srcs:
                if src["source"] in attributions:
                    lines.append("")
                    lines.append(attributions[src["source"]].format(url=src["url"]))
            lines.append("")
    return "\n".join(lines)


def write_pr_body(digest: dict, date: str) -> None:
    """Pull request description: review steps plus a ready-to-edit X post."""
    # utm_source tells the site's access counter (GoatCounter) that the visitor came from X
    url = f"{CONFIG['base_url'].rstrip('/')}/{date}.html?utm_source=x"
    n = len(digest["x_post"])
    warn = f"\n> ⚠️ {n}字あります。Xの上限（全角140字）を超えないよう短くしてください。\n" if n > 140 else ""
    body = f"""AIが作った今日の下書きです。

## 公開の手順
1. 「Files changed」で内容を確認する
2. 直したいときは、ファイルの「…」メニューから「Edit file」で直す
3. 「Merge pull request」を押すと、数分でサイトに公開され、ショート動画も YouTube に投稿されます

## X用の紹介文（案・{n}字）
公開してから投稿してください。**自分の言葉に直してから**投稿すると、Xの「オリジナル投稿」として扱われやすくなります。
{warn}
**① 本文**（リンクなし）
```
{digest["x_post"]}
```

**② ①への返信**（記事のリンク）
```
詳しくはこちら👇
{url}
```
"""
    (ROOT / "build" / "pr_body.md").write_text(body, encoding="utf-8")


def main() -> None:
    candidates = json.loads(CANDIDATES.read_text(encoding="utf-8"))
    if not candidates:
        print("no new candidates; nothing to do")
        return
    date = datetime.now(JST).strftime("%Y-%m-%d")
    POSTS.mkdir(exist_ok=True)
    path = POSTS / f"{date}.md"
    if path.exists() and "draft: false" in path.read_text(encoding="utf-8"):
        print(f"{path.name} is already published; not overwriting it")
        return

    digest = mock(candidates) if "--mock" in sys.argv else call_claude(candidates)
    path.write_text(render(digest, candidates, date), encoding="utf-8")
    write_pr_body(digest, date)

    used = {candidates[i]["url"] for it in digest["items"] for i in it["source_indexes"] if 0 <= i < len(candidates)}
    seen = set(json.loads(SEEN_PATH.read_text(encoding="utf-8"))) if SEEN_PATH.exists() else set()
    SEEN_PATH.parent.mkdir(exist_ok=True)
    # Keep the list from growing forever.
    SEEN_PATH.write_text(json.dumps(sorted(seen | used)[-3000:], ensure_ascii=False, indent=0), encoding="utf-8")
    print(f"wrote draft -> {path.relative_to(ROOT)}")


if __name__ == "__main__":
    main()
