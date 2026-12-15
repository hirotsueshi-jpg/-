"""Collect the comments on this channel's videos, so Claude can draft replies.

Uses the same OAuth secrets as youtube_stats.py (youtube.readonly is enough).
Writes data/stats/comments.json: the newest comment threads on the channel, newest first,
each with the video, the comment text, when it was written, and whether the channel already replied.
Replying itself is done by hand in YouTube.
"""
import datetime as dt
import json
import os
import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
OUT = ROOT / "data" / "stats"
JST = dt.timezone(dt.timedelta(hours=9))
MAX_THREADS = 200


def main() -> None:
    missing = [k for k in ("YT_CLIENT_ID", "YT_CLIENT_SECRET", "YT_REFRESH_TOKEN") if not os.environ.get(k)]
    if missing:
        sys.exit(f"YouTube secrets not set: {', '.join(missing)}")
    for k in ("YT_CLIENT_ID", "YT_CLIENT_SECRET", "YT_REFRESH_TOKEN"):
        os.environ[k] = re.sub(r"[^A-Za-z0-9._/-]", "", os.environ[k])

    from google.oauth2.credentials import Credentials
    from googleapiclient.discovery import build

    creds = Credentials(
        None,
        refresh_token=os.environ["YT_REFRESH_TOKEN"],
        token_uri="https://oauth2.googleapis.com/token",
        client_id=os.environ["YT_CLIENT_ID"],
        client_secret=os.environ["YT_CLIENT_SECRET"],
    )
    yt = build("youtube", "v3", credentials=creds, cache_discovery=False)
    ch = yt.channels().list(part="id", mine=True).execute()["items"][0]
    me = ch["id"]

    threads, token = [], None
    while len(threads) < MAX_THREADS:
        r = yt.commentThreads().list(
            part="snippet,replies", allThreadsRelatedToChannelId=me, order="time",
            maxResults=100, textFormat="plainText", pageToken=token,
        ).execute()
        threads += r.get("items", [])
        token = r.get("nextPageToken")
        if not token:
            break

    vids = sorted({t["snippet"]["videoId"] for t in threads if t["snippet"].get("videoId")})
    titles = {}
    for k in range(0, len(vids), 50):
        r = yt.videos().list(part="snippet", id=",".join(vids[k:k + 50])).execute()
        titles.update({v["id"]: v["snippet"]["title"] for v in r.get("items", [])})

    out = []
    for t in threads[:MAX_THREADS]:
        top = t["snippet"]["topLevelComment"]["snippet"]
        replies = [c["snippet"] for c in (t.get("replies") or {}).get("comments", [])]
        mine = [c for c in replies if (c.get("authorChannelId") or {}).get("value") == me]
        vid = t["snippet"].get("videoId", "")
        out.append({
            "id": t["id"],
            "video_id": vid,
            "video_title": titles.get(vid, ""),
            "url": f"https://www.youtube.com/watch?v={vid}&lc={t['id']}" if vid else "",
            "author": top.get("authorDisplayName", ""),
            "is_mine": (top.get("authorChannelId") or {}).get("value") == me,
            "text": top.get("textDisplay", ""),
            "published": top.get("publishedAt", ""),
            "likes": top.get("likeCount", 0),
            "reply_count": t["snippet"].get("totalReplyCount", 0),
            "replied_by_me": bool(mine),
            "replies": [{"author": c.get("authorDisplayName", ""), "text": c.get("textDisplay", ""),
                         "published": c.get("publishedAt", "")} for c in replies],
        })

    now = dt.datetime.now(JST).strftime("%Y-%m-%d %H:%M")
    OUT.mkdir(parents=True, exist_ok=True)
    (OUT / "comments.json").write_text(json.dumps({"fetched": now, "comments": out}, ensure_ascii=False, indent=2),
                                       encoding="utf-8")
    waiting = [c for c in out if not c["is_mine"] and not c["replied_by_me"]]
    print(f"comments: {len(out)} threads, {len(waiting)} without a reply from the channel")


if __name__ == "__main__":
    main()
