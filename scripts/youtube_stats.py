"""Collect the channel's YouTube numbers so we can see what gets watched.

Needs the same secrets as the upload (YT_CLIENT_ID, YT_CLIENT_SECRET, YT_REFRESH_TOKEN),
but the refresh token must also carry these read-only scopes:
  https://www.googleapis.com/auth/youtube.readonly
  https://www.googleapis.com/auth/yt-analytics.readonly
(and the "YouTube Analytics API" must be enabled in the Google Cloud project).

Writes:
  data/stats/latest.json   every video: title, published, length, kind (short/long),
                           public counts (views/likes/comments) and, from YouTube Analytics,
                           average view percentage / duration, subscribers gained, shares;
                           plus channel totals by day and by traffic source
  data/stats/history.csv   one row per video per run (to follow growth over time)
  data/stats/latest.md     the same, readable

  python scripts/youtube_stats.py
"""

import csv
import datetime as dt
import json
import os
import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
OUT = ROOT / "data" / "stats"
SCOPES = [
    "https://www.googleapis.com/auth/youtube.readonly",
    "https://www.googleapis.com/auth/yt-analytics.readonly",
]
JST = dt.timezone(dt.timedelta(hours=9))


def seconds(iso: str) -> int:
    m = re.fullmatch(r"P(?:\d+D)?T?(?:(\d+)H)?(?:(\d+)M)?(?:(\d+)S)?", iso or "")
    if not m:
        return 0
    h, mi, s = (int(x or 0) for x in m.groups())
    return h * 3600 + mi * 60 + s


def main() -> None:
    missing = [k for k in ("YT_CLIENT_ID", "YT_CLIENT_SECRET", "YT_REFRESH_TOKEN") if not os.environ.get(k)]
    if missing:
        sys.exit(f"YouTube secrets not set: {', '.join(missing)}")
    for k in ("YT_CLIENT_ID", "YT_CLIENT_SECRET", "YT_REFRESH_TOKEN"):
        os.environ[k] = re.sub(r"[^A-Za-z0-9._/-]", "", os.environ[k])

    from google.auth.exceptions import RefreshError
    from google.oauth2.credentials import Credentials
    from googleapiclient.discovery import build
    from googleapiclient.errors import HttpError

    creds = Credentials(
        None,
        refresh_token=os.environ["YT_REFRESH_TOKEN"],
        token_uri="https://oauth2.googleapis.com/token",
        client_id=os.environ["YT_CLIENT_ID"],
        client_secret=os.environ["YT_CLIENT_SECRET"],
    )
    yt = build("youtube", "v3", credentials=creds, cache_discovery=False)
    try:
        ch = yt.channels().list(part="snippet,statistics,contentDetails", mine=True).execute()["items"][0]
    except (RefreshError, HttpError) as e:
        sys.exit(
            "YouTube の読み取りができませんでした。リフレッシュトークンに youtube.readonly と "
            f"yt-analytics.readonly の権限が入っていない可能性があります。（{type(e).__name__}: {str(e)[:200]}）"
        )

    # every upload
    uploads = ch["contentDetails"]["relatedPlaylists"]["uploads"]
    ids, token = [], None
    while True:
        r = yt.playlistItems().list(part="contentDetails", playlistId=uploads, maxResults=50, pageToken=token).execute()
        ids += [i["contentDetails"]["videoId"] for i in r["items"]]
        token = r.get("nextPageToken")
        if not token:
            break
    videos = {}
    for k in range(0, len(ids), 50):
        r = yt.videos().list(part="snippet,statistics,contentDetails,status", id=",".join(ids[k:k + 50])).execute()
        for v in r["items"]:
            length = seconds(v["contentDetails"]["duration"])
            st = v.get("statistics", {})
            videos[v["id"]] = {
                "id": v["id"],
                "title": v["snippet"]["title"],
                "published": v["snippet"]["publishedAt"],
                "privacy": v["status"]["privacyStatus"],
                "length_sec": length,
                "kind": "short" if "#shorts" in (v["snippet"]["title"] + v["snippet"].get("description", "")).lower() else "long",
                "views": int(st.get("viewCount", 0)),
                "likes": int(st.get("likeCount", 0)),
                "comments": int(st.get("commentCount", 0)),
            }

    # YouTube Analytics (lags 2-3 days)
    analytics_error = ""
    by_day, by_source = [], []
    try:
        ya = build("youtubeAnalytics", "v2", credentials=creds, cache_discovery=False)
        start = (min((v["published"][:10] for v in videos.values()), default="2026-01-01"))
        end = dt.datetime.now(JST).date().isoformat()
        r = ya.reports().query(
            ids="channel==MINE", startDate=start, endDate=end, dimensions="video", sort="-views", maxResults=200,
            metrics="views,estimatedMinutesWatched,averageViewDuration,averageViewPercentage,likes,shares,subscribersGained",
        ).execute()
        cols = [c["name"] for c in r.get("columnHeaders", [])]
        for row in r.get("rows", []):
            d = dict(zip(cols, row))
            if d["video"] in videos:
                videos[d["video"]]["analytics"] = {k: d[k] for k in cols if k != "video"}
        r = ya.reports().query(ids="channel==MINE", startDate=start, endDate=end, dimensions="day",
                               metrics="views,subscribersGained,subscribersLost", sort="day").execute()
        by_day = [dict(zip([c["name"] for c in r["columnHeaders"]], row)) for row in r.get("rows", [])]
        r = ya.reports().query(ids="channel==MINE", startDate=start, endDate=end, dimensions="insightTrafficSourceType",
                               metrics="views", sort="-views").execute()
        by_source = [dict(zip([c["name"] for c in r["columnHeaders"]], row)) for row in r.get("rows", [])]
    except Exception as e:  # keep the public counts even if Analytics is not allowed yet
        analytics_error = f"{type(e).__name__}: {str(e)[:300]}"
        print("analytics:", analytics_error, file=sys.stderr)

    now = dt.datetime.now(JST).strftime("%Y-%m-%d %H:%M")
    rows = sorted(videos.values(), key=lambda v: v["published"], reverse=True)
    OUT.mkdir(parents=True, exist_ok=True)
    (OUT / "latest.json").write_text(json.dumps({
        "fetched": now,
        "channel": {"title": ch["snippet"]["title"], **{k: int(v) for k, v in ch["statistics"].items() if isinstance(v, str) and v.isdigit()}},
        "videos": rows, "by_day": by_day, "by_source": by_source, "analytics_error": analytics_error,
    }, ensure_ascii=False, indent=2), encoding="utf-8")

    hist = OUT / "history.csv"
    new = not hist.exists()
    with hist.open("a", newline="", encoding="utf-8") as f:
        w = csv.writer(f)
        if new:
            w.writerow(["fetched", "id", "kind", "published", "views", "likes", "comments", "avg_view_pct", "subs_gained"])
        for v in rows:
            a = v.get("analytics", {})
            w.writerow([now, v["id"], v["kind"], v["published"][:10], v["views"], v["likes"], v["comments"],
                        a.get("averageViewPercentage", ""), a.get("subscribersGained", "")])

    lines = [f"# YouTube の数字（{now} 時点）", "",
             f"チャンネル登録者 {ch['statistics'].get('subscriberCount', '?')} 人 / 総再生 {ch['statistics'].get('viewCount', '?')} 回", ""]
    if analytics_error:
        lines += [f"※ アナリティクスは取得できませんでした: {analytics_error}", ""]
    lines += ["| 公開日 | 種類 | 再生 | 平均視聴率 | 登録+ | タイトル |", "|---|---|---|---|---|---|"]
    for v in rows:
        a = v.get("analytics", {})
        pct = f"{a['averageViewPercentage']:.0f}%" if "averageViewPercentage" in a else "-"
        lines.append(f"| {v['published'][:10]} | {v['kind']} | {v['views']} | {pct} | {a.get('subscribersGained', '-')} | {v['title'][:40]} |")
    if by_source:
        lines += ["", "## どこから見られたか", ""] + [f"- {s['insightTrafficSourceType']}: {s['views']}" for s in by_source]
    (OUT / "latest.md").write_text("\n".join(lines) + "\n", encoding="utf-8")
    print(f"stats: {len(rows)} videos, analytics {'NG' if analytics_error else 'OK'}")


if __name__ == "__main__":
    main()
