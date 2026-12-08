---
name: start-draft
description: 毎朝4:40の下書き作成の開始。今日の下書きがまだなければ「毎朝の下書き作成」（daily-draft.yml）を手動実行する。定期タスクから、または「下書きを作り始めて」と言われたときに使う。
---

# 毎朝の下書き作成の開始

GitHub の定時実行がこのリポジトリでは動かない（大きく遅れる）ため、ユーザーに頼まれて毎朝4:40に実行している。
目的は、7:00までにサイト公開と YouTube 投稿を終えること（7:50から働く人もいるため）。

GitHub は `gh api`（REST）だけを使う。`gh pr` などは使えない。

## 手順

1. 日本時間の今日の日付を `TZ=Asia/Tokyo date +%F` で確かめる。
2. 次のどれにも当てはまらないことを確認する。
   - draft/daily に今日の下書きがある: `gh api "repos/hirotsueshi-jpg/-/contents/posts/<今日>.md?ref=draft/daily"` が 404 でない
   - main に公開済みの `posts/<今日>.md` がある
   - 「毎朝の下書き作成」（daily-draft.yml）が queued / in_progress
3. 当てはまらなければ実行を始める:
   `gh api -X POST repos/hirotsueshi-jpg/-/actions/workflows/daily-draft.yml/dispatches -f ref=main`
   完了を待つ必要はない（5:30 の check-draft が続きを行う）。
4. ユーザーへの報告は不要。実行の開始に失敗したときだけ、エラーの内容を短く伝える。
