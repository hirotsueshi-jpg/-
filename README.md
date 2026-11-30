# 労働組合ニュースまとめ（スマホで回せる自動まとめサイト）

毎朝AIが労働組合関連ニュースの下書きを作り、あなたがスマホで確認・加筆して公開する仕組みです。

```
毎朝6:37  ニュース見出しを収集 → Claudeが要約と解説の下書きを作成
            ↓
      「確認待ち」のプルリクエストが届く（GitHubアプリに通知）
            ↓
あなた    スマホで読んで直す → draft: false にしてマージ
            ↓
          サイトに自動公開（GitHub Pages）
```

## 最初の設定（1回だけ。スマホのブラウザでできます）

1. **Claude APIキーを用意する**
   [platform.claude.com](https://platform.claude.com) でAPIキーを作る。
   費用は1日数円〜十数円程度です（使ったぶんだけ課金。上限額を設定しておくと安心です）。
2. **キーをGitHubに登録する**
   リポジトリの Settings → Secrets and variables → Actions → New repository secret
   名前: `ANTHROPIC_API_KEY` 値: 1のキー
3. **プルリクエスト作成を許可する**
   Settings → Actions → General → 一番下の「Allow GitHub Actions to create and approve pull requests」にチェック
4. **サイト公開をオンにする**
   Settings → Pages → Source を「GitHub Actions」にする
5. **試しに動かす**
   Actions → 「毎朝の下書き作成」 → Run workflow

> リポジトリが非公開（Private）の場合、無料プランではGitHub Pagesを使えません。公開（Public）にするか、有料プランが必要です。

## 毎日の作業（5〜10分）

1. GitHubアプリに「【確認待ち】今日の労働ニュース下書き」が届く
2. 内容を読む。**「解説」はあなたの知識で加筆する**（ここがサイトの価値になります）
3. AIの間違いは直す。見出しにない事実は書かない
4. `draft: true` を `draft: false` に変えて「Merge」→ 数分でサイトに反映

## 収益化の設定（`config.json` を編集）

| 項目 | 内容 |
|---|---|
| `adsense_client` | Googleアドセンスの審査に通ったら `ca-pub-xxxx` を入れると広告が表示される |
| `newsletter_url` | メルマガ（例: Substack、ブログのメルマガ機能など）の登録ページ |
| `support_url` | 有料の詳しい解説（例: noteの有料記事・メンバーシップ）へのリンク |
| `queries` | 集めるニュースのキーワード |

現実的な順番の目安:
1. まず1〜2か月、毎日更新して記事を貯める（アドセンス審査は記事数と独自性が見られます）
2. X（旧Twitter）などで毎日の記事を紹介して読者を集める
3. アドセンス申請 → 広告収入
4. 読者がついたら、組合役員向けの詳しい解説や春闘データのまとめを note などで有料販売する（いちばん単価が高い収益源です）

## 注意

- ニュース本文を転載しないでください。見出しの要点を自分の言葉でまとめ、出典リンクを付ける形にしています。
- AIの解説は間違うことがあります。公開前に必ず確認してください。
- 個別の労働相談への回答は弁護士法などに触れることがあるため、一般的な情報提供にとどめてください。

## ファイル構成

- `scripts/collect.py` ニュース見出しの収集（Google ニュースRSS）
- `scripts/summarize.py` Claudeで下書き作成（`--mock` でAPIを呼ばずにテスト）
- `scripts/build.py` サイトの生成（`posts/*.md` → `site/`）
- `posts/` 記事（Markdown）
- `.github/workflows/` 毎朝の下書き作成と、サイト公開の自動化
