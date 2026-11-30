"""Upload the videos listed in build/video/made.txt to YouTube.

Needs these environment variables (GitHub Secrets):
  YT_CLIENT_ID, YT_CLIENT_SECRET, YT_REFRESH_TOKEN

For each uploaded video it:
  - writes build/video/<date>-uploaded.json  ({id, url, requested, privacy})
  - adds `youtube: <url>` to posts/<date>.md so the article page embeds it

YouTube restricts videos uploaded from unverified API projects to private.
If the video comes back private although public was requested, that is
reported (the workflow puts it in the notification issue).

Usage:
  python scripts/upload_youtube.py            # upload
  python scripts/upload_youtube.py --dry-run  # print what would be sent
"""

import json
import os
import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
CONFIG = json.loads((ROOT / "config.json").read_text(encoding="utf-8"))
VCFG = CONFIG.get("video", {})
OUT = ROOT / "build" / "video"
VIDEO_DATA = ROOT / "data" / "videos"
POSTS = ROOT / "posts"
SCOPES = ["https://www.googleapis.com/auth/youtube.upload"]


def clean(text: str) -> str:
    # YouTube rejects "<" and ">" in titles/descriptions.
    return text.replace("<", "＜").replace(">", "＞")


def request_body(slug: str) -> dict:
    meta = json.loads((VIDEO_DATA / f"{slug}.json").read_text(encoding="utf-8"))
    tags, total = [], 0
    for tag in meta.get("youtube_tags", []):
        total += len(tag) + 1
        if total > 450:  # YouTube limit is 500 characters for all tags
            break
        tags.append(tag)
    title = clean(meta["youtube_title"])
    if meta.get("format") != "long" and "#shorts" not in title.lower():
        title = f"{title} #Shorts"
    return {
        "snippet": {
            "title": title[:100],
            "description": clean(meta.get("youtube_description", ""))[:4900],
            "tags": tags,
            "categoryId": "25",  # News & Politics
            "defaultLanguage": "ja",
            "defaultAudioLanguage": "ja",
        },
        "status": {
            "privacyStatus": VCFG.get("youtube_privacy", "public"),
            "selfDeclaredMadeForKids": False,
        },
    }


def add_to_post(slug: str, url: str) -> None:
    path = POSTS / f"{slug}.md"
    text = path.read_text(encoding="utf-8")
    if re.search(r"^youtube:", text, re.M):
        return
    text = re.sub(r"^(draft:.*)$", rf"\1\nyoutube: {url}", text, count=1, flags=re.M)
    path.write_text(text, encoding="utf-8")


def main() -> None:
    made = OUT / "made.txt"
    if not made.exists():
        print("nothing to upload")
        return
    slugs = [s for s in made.read_text().split() if s]

    if "--dry-run" in sys.argv:
        for slug in slugs:
            print(json.dumps(request_body(slug), ensure_ascii=False, indent=2))
        return

    missing = [k for k in ("YT_CLIENT_ID", "YT_CLIENT_SECRET", "YT_REFRESH_TOKEN") if not os.environ.get(k)]
    if missing:
        print(f"YouTube secrets not set ({', '.join(missing)}); skipping upload")
        return

    # Values pasted from a phone often carry stray spaces or line breaks.
    # Invisible characters (zero-width spaces etc.) are not removed by split(),
    # so keep only the characters these values can actually contain.
    for k in ("YT_CLIENT_ID", "YT_CLIENT_SECRET", "YT_REFRESH_TOKEN"):
        os.environ[k] = re.sub(r"[^A-Za-z0-9._/-]", "", os.environ[k])
    cid = os.environ["YT_CLIENT_ID"]
    if not re.fullmatch(r"[0-9]+-[0-9a-z]+\.apps\.googleusercontent\.com", cid):
        # Describe the shape only; never print the value itself.
        print(
            "YT_CLIENT_ID の形が正しくありません（長さ "
            f"{len(cid)} 文字、末尾の15文字は「{cid[-15:]}」）。"
            "Google Cloud の「クライアント」画面の「クライアント ID」をそのままコピーして登録し直してください。",
            file=sys.stderr,
        )
        sys.exit(1)

    from google.oauth2.credentials import Credentials
    from googleapiclient.discovery import build
    from googleapiclient.http import MediaFileUpload

    creds = Credentials(
        None,
        refresh_token=os.environ["YT_REFRESH_TOKEN"],
        token_uri="https://oauth2.googleapis.com/token",
        client_id=os.environ["YT_CLIENT_ID"],
        client_secret=os.environ["YT_CLIENT_SECRET"],
        scopes=SCOPES,
    )
    youtube = build("youtube", "v3", credentials=creds, cache_discovery=False)

    for slug in slugs:
        body = request_body(slug)
        media = MediaFileUpload(str(OUT / f"{slug}.mp4"), mimetype="video/mp4", resumable=True, chunksize=8 * 1024 * 1024)
        req = youtube.videos().insert(part="snippet,status", body=body, media_body=media)
        resp = None
        while resp is None:
            _, resp = req.next_chunk()
        vid = resp["id"]
        meta_path = VIDEO_DATA / f"{slug}.json"
        meta = json.loads(meta_path.read_text(encoding="utf-8"))
        is_long = meta.get("format") == "long"
        url = f"https://youtu.be/{vid}" if is_long else f"https://youtube.com/shorts/{vid}"
        requested = body["status"]["privacyStatus"]
        privacy = resp.get("status", {}).get("privacyStatus", "unknown")
        (OUT / f"{slug}-uploaded.json").write_text(
            json.dumps({"id": vid, "url": url, "requested": requested, "privacy": privacy}), encoding="utf-8"
        )
        if is_long:
            # Weekly videos have no post file; the site reads the URL from the JSON.
            meta["youtube"] = url
            meta_path.write_text(json.dumps(meta, ensure_ascii=False, indent=2), encoding="utf-8")
            thumb = OUT / f"{slug}-thumb.png"
            if thumb.exists():
                try:  # custom thumbnails need a phone-verified channel; skip quietly if not allowed
                    youtube.thumbnails().set(videoId=vid, media_body=MediaFileUpload(str(thumb), mimetype="image/png")).execute()
                except Exception as e:
                    print(f"warn: thumbnail not set ({e.__class__.__name__}); verify the channel by phone to allow it", file=sys.stderr)
        else:
            add_to_post(slug, url)
        print(f"uploaded {slug}: {url} (requested={requested}, got={privacy})")
        if requested != privacy:
            print("warn: YouTube kept the video at a different privacy setting; "
                  "uploads from unverified API projects are locked to private", file=sys.stderr)


if __name__ == "__main__":
    main()
