---
name: weekly-video
description: 日曜7:41の週1回のまとめ動画（長尺・約5分）を作ってYouTubeに投稿し、結果を報告する。定期タスクから、または「週まとめ動画を作って」と言われたときに使う。
---

# 週1回のまとめ動画

GitHub の定時実行がこのリポジトリでは動かないため、ユーザーに頼まれて毎週日曜7:41に実行している。
GitHub は `gh api`（REST）だけを使う。

## 手順

1. 今週のまとめ動画の名前を確かめる: `week-$(TZ=Asia/Tokyo date +%G-W%V)`（例: week-2026-W50）。
2. main に `data/videos/<その名前>.json` があれば（`gh api "repos/hirotsueshi-jpg/-/contents/data/videos/<名前>.json?ref=main"`）、もうできているので何もせず終える。
3. 「動画を作る」（make-video.yml）が queued / in_progress なら、終わるまで待つ（バックグラウンドで30秒おきに確認、最大20分）。そのあと2をもう一度確認する。
4. まだなければ次のコマンドで作り始め、終わるまで見届ける（10分ほどかかる）:
   `gh api -X POST repos/hirotsueshi-jpg/-/actions/workflows/make-video.yml/dispatches -f ref=main -F 'inputs[weekly]=true'`
5. ジョブのログの `made ` と `uploaded ` の行から、長さと YouTube のURLを読み取る。`data/videos/<名前>.json` から、タイトルとスライドの見出しも読む。
6. この会話に日本語で短く報告する: 動画のURL、長さ、タイトル、取り上げた内容（見出しの一覧）。失敗したときは、ログの要点を伝える。
7. 報告のあと、PushNotification ツール（ToolSearch で `select:PushNotification` を読み込む）で「週1回のまとめ動画を公開しました：<URL>」のように1行で通知する。

ユーザーから、公開済みの動画は作り直さないよう言われている（読みの修正などがあっても、次の回から反映する）。
