"""Fact-check today's draft with Claude + web search, and put the report on the pull request.

Reads posts/<today>.md (written by summarize.py), lets Claude search the web and
read the source articles / official pages, and checks every item's facts
(numbers, dates, names, who did what) and the commentary.

Writes:
  build/factcheck.md  - the report (also prepended to build/pr_body.md)
  build/pr_title.txt  - pull request title with the verdict

A failed check never blocks the draft: the report then says the check failed.

  python scripts/factcheck.py              # check today's draft (in the morning workflow)
  python scripts/factcheck.py --post DATE  # check an existing article and print the report
"""

import os
import re
import sys
import traceback
from datetime import datetime, timedelta, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
BUILD = ROOT / "build"
JST = timezone(timedelta(hours=9))
MODEL = "claude-opus-5-5"
MAX_CONTINUATIONS = 5

SYSTEM = """あなたは労働ニュースのファクトチェック担当の編集者です。AIが作ったニュースまとめの下書きを、公開前に厳しく検証します。

進め方:
- 下書きを信用せず、項目ごとにウェブ検索と出典ページの閲覧で裏付けを取ります。出典リンクが開けない場合は、同じ出来事を報じた別の記事や、連合・各労働組合・厚生労働省などの公式発表を探します。
- 確認する点: 数字（率・金額・人数・件数）、日付・時期、団体名・企業名・人名・役職、誰が何をしたか（決定・要求・回答・公表の区別）、地域、制度の名前と中身。
- 「解説」も確認します。制度の説明の誤り、言い過ぎ、根拠のない断定、古い情報がないかを見ます。
- 見出しが元記事の見出しとほぼ同じ文言になっていないか（著作権への配慮）も見ます。
- 一般的な労働法・制度の知識で判断できる点は、公的な情報（厚生労働省など）で確かめられればそれを根拠にします。

判定:
- ✅ 確認済み: 主な事実を信頼できる情報源で確認できた
- ⚠️ 要確認: 裏付けが見つからない、情報源どうしで食い違う、表現があいまい・言い過ぎ
- ❌ 要修正: 情報源と明らかに食い違う誤りがある

最終的な報告は、必ず <report> と </report> の間に、次の形のマークダウンで書いてください（報告の外には何も書かなくてかまいません）:

<report>
判定: ✅ 問題なし（または「判定: ⚠️ 要確認 N件・❌ 要修正 N件」）

### 1. （下書きの見出し）
**✅ 確認済み**（または ⚠️ 要確認 / ❌ 要修正）
- 確認したこと: …
- 根拠: （確認に使ったページのURL。複数可）
- 修正案: （要確認・要修正のときだけ。下書きのどの文をどう直すか具体的に）

### 2. …
（すべての項目について書く。冒頭のまとめ文（リード）に問題があれば最後に「### リード」として書く）
</report>"""


def check(draft: str) -> str:
    import anthropic

    if not os.environ.get("ANTHROPIC_API_KEY"):
        raise RuntimeError("ANTHROPIC_API_KEY is not set")
    client = anthropic.Anthropic()
    tools = [
        {"type": "web_search_20260209", "name": "web_search", "max_uses": 20, "user_location": {"type": "approximate", "country": "JP"}},
        {"type": "web_fetch_20260209", "name": "web_fetch", "max_uses": 15},
    ]
    today = datetime.now(JST).strftime("%Y年%m月%d日")
    messages = [{"role": "user", "content": f"今日は{today}です。次の下書きをファクトチェックしてください。\n\n<draft>\n{draft}\n</draft>"}]

    response = None
    for _ in range(MAX_CONTINUATIONS + 1):
        with client.beta.messages.stream(
            model=MODEL,
            max_tokens=32000,
            system=SYSTEM,
            messages=messages,
            tools=tools,
            output_config={"effort": "medium"},
            betas=["server-side-fallback-2026-07-01"],
            fallbacks="default",
        ) as stream:
            response = stream.get_final_message()
        if response.stop_reason != "pause_turn":
            break
        # The server-side search loop paused; send the turn back and it resumes by itself.
        messages = [messages[0], {"role": "assistant", "content": response.content}]

    if response.stop_reason == "refusal":
        raise RuntimeError(f"Claude declined: {response.stop_details}")
    text = "".join(b.text for b in response.content if b.type == "text")
    found = re.findall(r"<report>(.*?)</report>", text, re.S)
    if not found:
        raise RuntimeError(f"no <report> in the response (stop_reason={response.stop_reason})")
    u = response.usage
    print(f"usage: in={u.input_tokens} out={u.output_tokens} "
          f"searches={getattr(getattr(u, 'server_tool_use', None), 'web_search_requests', '?')}")
    return found[-1].strip()


def title_for(report: str) -> str:
    first = report.splitlines()[0] if report else ""

    def count(word: str) -> int | None:
        m = re.search(word + r"\s*(\d+)\s*件", first)
        return int(m.group(1)) if m else None

    fix, check_ = count("要修正"), count("要確認")
    if fix or (fix is None and "❌" in first):
        return "【確認待ち・要修正あり】今日の労働ニュース下書き"
    if check_ or (check_ is None and "⚠️" in first):
        return "【確認待ち・要確認あり】今日の労働ニュース下書き"
    if "✅" in first or (fix == 0 and check_ == 0):
        return "【確認待ち・ファクトチェック済み】今日の労働ニュース下書き"
    return "【確認待ち】今日の労働ニュース下書き"


def main() -> None:
    if "--post" in sys.argv:  # check an existing article on demand; print the report only
        date = sys.argv[sys.argv.index("--post") + 1]
        report = check((ROOT / "posts" / f"{date}.md").read_text(encoding="utf-8"))
        print(report)
        summary = os.environ.get("GITHUB_STEP_SUMMARY")
        if summary:
            with open(summary, "a", encoding="utf-8") as f:
                f.write(f"## ファクトチェック: {date}\n\n{report}\n")
        return

    import json
    if not json.loads((ROOT / "config.json").read_text(encoding="utf-8")).get("factcheck", True):
        print("fact-check is turned off (config.json: factcheck = false)")
        return

    body_path = BUILD / "pr_body.md"
    if not body_path.exists():
        print("no draft was made today; nothing to check")
        return
    date = datetime.now(JST).strftime("%Y-%m-%d")
    draft = (ROOT / "posts" / f"{date}.md").read_text(encoding="utf-8")

    if "--mock" in sys.argv:
        report = "判定: ⚠️ 要確認 1件・❌ 要修正 0件\n\n### 1. テスト\n**⚠️ 要確認**\n- 確認したこと: テスト\n- 根拠: なし\n- 修正案: テスト"
    else:
        try:
            report = check(draft)
        except Exception as e:
            traceback.print_exc()
            report = (f"判定: ⚠️ ファクトチェックを実行できませんでした（{e.__class__.__name__}）\n\n"
                      "今日は自動のファクトチェックが失敗したため、数字・日付・名前を出典で確認してから公開してください。")

    (BUILD / "factcheck.md").write_text(report, encoding="utf-8")
    body = body_path.read_text(encoding="utf-8")
    body_path.write_text(
        "## ファクトチェック（AIが出典を検索して確認した結果）\n\n" + report +
        "\n\n> AIによる確認です。⚠️ や ❌ の項目は、必ず根拠のページを開いて直してから公開してください。\n\n---\n\n" + body,
        encoding="utf-8",
    )
    (BUILD / "pr_title.txt").write_text(title_for(report), encoding="utf-8")
    print(f"fact-check: {report.splitlines()[0] if report else '(empty)'}")


if __name__ == "__main__":
    main()
