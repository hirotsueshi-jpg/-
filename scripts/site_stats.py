"""Collect the site's access numbers from GoatCounter (who came, from where, to which page).

Needs GOATCOUNTER_TOKEN (GitHub Secret; an API token with "Read statistics") and
config.json "goatcounter" (the site code, e.g. "roudounews").

Writes:
  data/stats/site.json   last 7 and 28 days: total visitors, top pages, referrers
                         (youtube / x / google ...), campaigns (utm_campaign = the Short's date)
  data/stats/site.md     the same, readable

  python scripts/site_stats.py
"""

import datetime as dt
import json
import os
import sys
import urllib.parse
import urllib.request
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
CONFIG = json.loads((ROOT / "config.json").read_text(encoding="utf-8"))
OUT = ROOT / "data" / "stats"
JST = dt.timezone(dt.timedelta(hours=9))


def get(base: str, token: str, path: str, **params) -> dict:
    url = f"{base}/api/v0/{path}?{urllib.parse.urlencode(params)}"
    req = urllib.request.Request(url, headers={"Authorization": f"Bearer {token}", "Content-Type": "application/json"})
    with urllib.request.urlopen(req, timeout=60) as r:
        return json.load(r)


def rows(data: dict) -> list[dict]:
    return [{"name": s.get("name") or s.get("path") or s.get("id") or "(なし)", "count": s.get("count", 0)}
            for s in data.get("stats") or data.get("hits") or []]


def main() -> None:
    code, token = CONFIG.get("goatcounter"), os.environ.get("GOATCOUNTER_TOKEN", "").strip()
    if not code or not token:
        print("site stats: GoatCounter not set up (config.goatcounter / GOATCOUNTER_TOKEN); skipping")
        return
    base = f"https://{code}.goatcounter.com"
    now = dt.datetime.now(JST)
    result = {"fetched": now.strftime("%Y-%m-%d %H:%M"), "periods": {}}
    for label, days in (("7日", 7), ("28日", 28)):
        start = (now - dt.timedelta(days=days)).date().isoformat()
        end = now.date().isoformat()
        # the API wants RFC 3339 times
        p = {"start": f"{start}T00:00:00Z", "end": f"{end}T23:59:59Z", "limit": 20}
        period = {"start": start, "end": end}
        calls = (("total", "stats/total"), ("pages", "stats/hits"), ("referrers", "stats/toprefs"), ("campaigns", "stats/campaigns"))
        for key, path in calls:  # one failure (e.g. 404 while there is no data yet) must not hide the others
            try:
                data = get(base, token, path, **(p if key != "total" else {"start": p["start"], "end": p["end"]}))
                period[key] = data.get("total", 0) if key == "total" else rows(data)
            except Exception as e:
                period.setdefault("errors", []).append(f"{path}: {type(e).__name__}: {str(e)[:150]}")
                print("site stats:", period["errors"][-1], file=sys.stderr)
        result["periods"][label] = period

    OUT.mkdir(parents=True, exist_ok=True)
    (OUT / "site.json").write_text(json.dumps(result, ensure_ascii=False, indent=2), encoding="utf-8")
    lines = [f"# サイトのアクセス（{result['fetched']} 時点）", ""]
    for label, per in result["periods"].items():
        lines += [f"## 直近{label}（{per['start']}〜{per['end']}）: 訪問 {per.get('total', '?')}", ""]
        for err in per.get("errors", []):
            lines += [f"※ 取得できませんでした: {err}（まだ訪問がないときは 404 になります）"]
        for key, name in (("referrers", "どこから来たか"), ("campaigns", "どの動画から来たか（utm_campaign）"), ("pages", "読まれたページ")):
            if per.get(key):
                lines += [f"### {name}"] + [f"- {r['name']}: {r['count']}" for r in per[key][:10]] + [""]
    (OUT / "site.md").write_text("\n".join(lines) + "\n", encoding="utf-8")
    print(f"site stats: OK ({result['periods'].get('7日', {}).get('total', '?')} visits in 7 days)")


if __name__ == "__main__":
    main()
