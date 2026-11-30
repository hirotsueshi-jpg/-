"""Collect labor-union related news headlines from Google News RSS.

Writes candidates to build/candidates.json. Already-published URLs
(recorded in data/seen.json) are skipped so the same story is not repeated.
"""

import json
import re
import sys
import urllib.parse
import urllib.request
import xml.etree.ElementTree as ET
from datetime import datetime, timedelta, timezone
from email.utils import parsedate_to_datetime
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
CONFIG = json.loads((ROOT / "config.json").read_text(encoding="utf-8"))
SEEN_PATH = ROOT / "data" / "seen.json"
OUT_PATH = ROOT / "build" / "candidates.json"

# Hangul / simplified-Chinese-only text etc. means the article is not Japanese.
NON_JAPANESE = re.compile(r"[\uac00-\ud7af]")
HAS_KANA = re.compile(r"[\u3040-\u30ff]")

RSS_URL = "https://news.google.com/rss/search?q={q}&hl=ja&gl=JP&ceid=JP:ja"


def fetch(url: str) -> bytes:
    req = urllib.request.Request(url, headers={"User-Agent": "Mozilla/5.0 (news-digest-bot)"})
    with urllib.request.urlopen(req, timeout=30) as resp:
        return resp.read()


def parse_feed(xml_bytes: bytes, query: str):
    root = ET.fromstring(xml_bytes)
    for item in root.iter("item"):
        title = (item.findtext("title") or "").strip()
        link = (item.findtext("link") or "").strip()
        pub = item.findtext("pubDate")
        source_el = item.find("source")
        source = source_el.text.strip() if source_el is not None and source_el.text else ""
        # Google News titles look like "見出し - 媒体名"; strip the trailing source.
        if source and title.endswith(" - " + source):
            title = title[: -len(" - " + source)]
        try:
            published = parsedate_to_datetime(pub) if pub else None
        except (TypeError, ValueError):
            published = None
        yield {
            "title": title,
            "url": link,
            "source": source,
            "published": published.isoformat() if published else None,
            "query": query,
        }


def main(fixture: str | None = None) -> None:
    seen = set(json.loads(SEEN_PATH.read_text(encoding="utf-8"))) if SEEN_PATH.exists() else set()
    cutoff = datetime.now(timezone.utc) - timedelta(hours=CONFIG["lookback_hours"])

    items = []
    for q in CONFIG["queries"]:
        try:
            if fixture:
                data = Path(fixture).read_bytes()
            else:
                data = fetch(RSS_URL.format(q=urllib.parse.quote(q)))
            items.extend(parse_feed(data, q))
        except Exception as e:  # one failing query should not stop the run
            print(f"warn: query {q!r} failed: {e}", file=sys.stderr)

    ex_sources = CONFIG.get("exclude_sources", [])
    ex_words = CONFIG.get("exclude_keywords", [])

    results, titles = [], set()
    for it in sorted(items, key=lambda x: x["published"] or "", reverse=True):
        if not it["title"] or it["url"] in seen or it["title"] in titles:
            continue
        if any(s in it["source"] for s in ex_sources) or any(w in it["title"] for w in ex_words):
            continue
        # Japanese domestic news only: skip titles in other languages.
        if NON_JAPANESE.search(it["title"] + it["source"]) or not HAS_KANA.search(it["title"]):
            continue
        if it["published"] and not fixture and datetime.fromisoformat(it["published"]) < cutoff:
            continue
        titles.add(it["title"])
        results.append(it)
        if len(results) >= CONFIG["max_candidates"]:
            break

    OUT_PATH.parent.mkdir(exist_ok=True)
    OUT_PATH.write_text(json.dumps(results, ensure_ascii=False, indent=2), encoding="utf-8")
    print(f"collected {len(results)} candidates -> {OUT_PATH.relative_to(ROOT)}")


if __name__ == "__main__":
    main(sys.argv[1] if len(sys.argv) > 1 else None)
