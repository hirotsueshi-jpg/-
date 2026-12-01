"""Collect labor-union related news headlines from Google News RSS
and from official list pages (連合, 厚生労働省; see official_sources in config.json).

Writes candidates to build/candidates.json. Already-published URLs
(recorded in data/seen.json) are skipped so the same story is not repeated.
"""

import html
import json
import re
import sys
import urllib.parse
import urllib.request
import xml.etree.ElementTree as ET
from datetime import datetime, timedelta, timezone
from email.utils import parsedate_to_datetime
from pathlib import Path

JST = timezone(timedelta(hours=9))
ROOT = Path(__file__).resolve().parent.parent
CONFIG = json.loads((ROOT / "config.json").read_text(encoding="utf-8"))
SEEN_PATH = ROOT / "data" / "seen.json"
FIRST_SEEN_PATH = ROOT / "data" / "official_first_seen.json"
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


DATE_RE = re.compile(r"(20\d\d)\s*[年./-]\s*(\d{1,2})\s*[月./-]\s*(\d{1,2})|(\d{1,2})月(\d{1,2})日")
ANCHOR_RE = re.compile(r"<a\s[^>]*?href=[\"']([^\"']+)[\"'][^>]*>(.*?)</a>", re.S | re.I)


def decode(raw: bytes) -> str:
    head = raw[:2000].decode("ascii", "ignore").lower()
    for enc in ("utf-8", "shift_jis", "euc-jp"):
        if enc.replace("_", "-") in head or enc in head:
            return raw.decode(enc, "ignore")
    try:
        return raw.decode("utf-8")
    except UnicodeDecodeError:
        return raw.decode("cp932", "ignore")


def parse_list_page(page: str, src: dict, now: datetime):
    """Read article links from an official news list page, whatever its exact markup.

    Each link matching src["link_pattern"] becomes an item; its date is the last
    date written in the HTML just before the link (list pages put dates first)."""
    items, last_end = [], 0
    for m in ANCHOR_RE.finditer(page):
        href, inner = m.group(1), m.group(2)
        if not re.search(src["link_pattern"], href):
            continue
        title = html.unescape(re.sub(r"<[^>]+>", "", inner)).strip()
        title = re.sub(r"\s+", " ", title)
        if len(title) < 8:
            continue
        before = page[max(last_end, m.start() - src.get("date_window", 600)): m.start()]
        dates = list(DATE_RE.finditer(re.sub(r"<[^>]+>", " ", before)))
        # Some sites write the date inside the link text ("2026/11/25 ＪＡＭ第28回…"): use it and drop it from the title.
        lead = re.match(r"\s*(" + DATE_RE.pattern + r")\s*", title)
        if lead:
            dates = [DATE_RE.match(lead.group(1))]
            title = title[lead.end():].strip()
            if len(title) < 8:
                continue
        published = None
        if dates:
            d = dates[-1]
            try:
                if d.group(1):
                    published = datetime(int(d.group(1)), int(d.group(2)), int(d.group(3)), tzinfo=JST)
                else:
                    published = datetime(now.year, int(d.group(4)), int(d.group(5)), tzinfo=JST)
                    if published > now + timedelta(days=1):  # "12月28日" seen in January
                        published = published.replace(year=now.year - 1)
            except ValueError:
                published = None
        last_end = m.end()
        if src.get("require_date") and not published:
            continue  # home pages: only dated links are news (skips menus and banners)
        kws = src.get("keywords")
        if kws and not any(k in title for k in kws):
            continue
        items.append({
            "title": title,
            "url": urllib.parse.urljoin(src.get("base", src["url"]), href),
            "source": src["name"],
            "published": published.isoformat() if published else None,
            "query": "official",
            "official": True,
        })
        if len(items) >= src.get("max_items", 10):
            break
    return items


def collect_official(now: datetime) -> list[dict]:
    # Links without a date on the list page get the time we first saw them,
    # so an old link is offered once and then ages out like everything else.
    first_seen = json.loads(FIRST_SEEN_PATH.read_text(encoding="utf-8")) if FIRST_SEEN_PATH.exists() else {}
    out = []
    for src in CONFIG.get("official_sources", []):
        try:
            page = decode(fetch(src["url"]))
            got = parse_list_page(page, src, now)
            if not got:
                # Help find out why: how many links / dates the page has, and a few samples.
                anchors = ANCHOR_RE.findall(page)
                text = re.sub(r"<[^>]+>", " ", page)
                print(f"debug: {src['name']}: {len(page)} chars, {len(anchors)} links, "
                      f"{len(DATE_RE.findall(text))} dates, <title>={re.search(r'<title>(.*?)</title>', page, re.S | re.I).group(1).strip()[:40] if re.search(r'<title>', page, re.I) else '-'}")
                for href, inner in anchors[:60]:
                    t = re.sub(r"\s+", " ", re.sub(r"<[^>]+>", "", inner)).strip()[:30]
                    if t:
                        print(f"debug:   link {href[:80]} | {t}")
                for d in DATE_RE.finditer(text):
                    print(f"debug:   date {d.group(0)} … {text[d.end():d.end() + 40].strip()[:40]}")
                    break
            print(f"official: {src['name']}: {len(got)} items ({sum(1 for g in got if g['published'])} dated)")
            for g in got:
                first_seen.setdefault(g["url"], now.isoformat())
                g["published"] = g["published"] or first_seen[g["url"]]
            out.extend(got)
        except Exception as e:  # one site being down should not stop the run
            print(f"warn: official source {src['name']!r} failed: {e}", file=sys.stderr)
    FIRST_SEEN_PATH.parent.mkdir(exist_ok=True)
    keep = sorted(first_seen.items(), key=lambda kv: kv[1])[-2000:]
    FIRST_SEEN_PATH.write_text(json.dumps(dict(keep), ensure_ascii=False, indent=0), encoding="utf-8")
    return out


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

    if not fixture:
        items.extend(collect_official(datetime.now(JST)))

    ex_sources = CONFIG.get("exclude_sources", [])
    ex_words = CONFIG.get("exclude_keywords", [])

    results, titles = [], set()
    # Official items first (so news volume never pushes them out), then newest first.
    for it in sorted(items, key=lambda x: (bool(x.get("official")), x["published"] or ""), reverse=True):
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
