# 日本企業 情報流出ランキング（2025.11〜2026.11）

- `data/breaches.tsv` / `data/ranking.json` … 公表件数上位100社のデータ（公表日・原因・注記つき）
- `output/breach_ranking_100.html` … 100社ランキングの可視化ページ
- `output/breach_top5_short.mp4` … ワースト5のショート動画（縦型1080×1920、ナレーション・BGMつき）
- `video/build_video.py` … 動画生成スクリプト（`pip install pyopenjtalk-plus scipy pillow numpy` と ffmpeg が必要）
- `web/ranking_template.html` … ページのテンプレート

件数は各社の公表値（「最大」「延べ」「可能性」を含む）で、確定した被害人数ではありません。
アララ・ユミルリンクの件数には、利用企業が個別に公表した件数が重なって含まれます。
