"""J-Quants API (V2) から日足株価と銘柄一覧を取ってきて data/ に保存する。

使い方:
    export JQUANTS_API_KEY=...   (環境変数で渡す。コードには書かない)
    python scripts/jq_fetch.py --days 260

- 無料プランは 1分5回まで → 13秒おきにリクエストする。
- 1日分ずつ data/bars/YYYY-MM-DD.csv.gz に保存。途中で止まっても、
  もう一度実行すれば続きから取り直す(取得済みの日は飛ばす)。
- 無料プランのデータは約12週間遅れ・過去2年分まで。
"""
import argparse
import datetime as dt
import gzip
import json
import os
import sys
import time
import urllib.error
import urllib.parse
import urllib.request
from pathlib import Path

BASE = "https://api.jquants.com/v2"
ROOT = Path(__file__).resolve().parent.parent
DATA = ROOT / "data"
INTERVAL = 13.0  # 秒。5回/分の上限を守る
_last = 0.0


def get(path, params, key):
    """1ページずつ取ってきて、pagination_key があれば次も取る。"""
    global _last
    out = []
    params = dict(params)
    while True:
        wait = INTERVAL - (time.time() - _last)
        if wait > 0:
            time.sleep(wait)
        url = f"{BASE}{path}?{urllib.parse.urlencode(params)}"
        req = urllib.request.Request(url, headers={"x-api-key": key})
        for attempt in range(5):
            _last = time.time()
            try:
                with urllib.request.urlopen(req, timeout=60) as r:
                    body = json.load(r)
                break
            except urllib.error.HTTPError as e:
                if e.code == 429 or e.code >= 500:
                    time.sleep(60 * (attempt + 1))
                    continue
                msg = e.read().decode("utf-8", "replace")[:300]
                raise SystemExit(f"HTTP {e.code} {path}: {msg}")
        else:
            raise SystemExit(f"何度試しても失敗しました: {path}")
        out.extend(body.get("data", []))
        pk = body.get("pagination_key")
        if not pk:
            return out
        params["pagination_key"] = pk


def write_csv_gz(path, rows):
    import csv
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(".tmp")
    keys = sorted({k for r in rows for k in r}) if rows else ["Date"]
    with gzip.open(tmp, "wt", newline="", encoding="utf-8") as f:
        w = csv.DictWriter(f, fieldnames=keys)
        w.writeheader()
        w.writerows(rows)
    tmp.replace(path)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--days", type=int, default=260, help="さかのぼる平日の数")
    ap.add_argument("--end", default=None, help="最終日 YYYY-MM-DD(省略時は12週間前)")
    args = ap.parse_args()

    key = os.environ.get("JQUANTS_API_KEY")
    if not key:
        sys.exit("JQUANTS_API_KEY が設定されていません。")

    end = dt.date.fromisoformat(args.end) if args.end else dt.date.today() - dt.timedelta(weeks=12)
    days = []
    d = end
    while len(days) < args.days:
        if d.weekday() < 5:
            days.append(d)
        d -= dt.timedelta(days=1)
    days.reverse()

    master_path = DATA / "master.csv.gz"
    if not master_path.exists():
        rows = get("/equities/master", {"date": end.isoformat()}, key)
        if not rows:
            rows = get("/equities/master", {}, key)
        write_csv_gz(master_path, rows)
        print(f"銘柄一覧: {len(rows)} 件")

    empty_log = DATA / "bars" / "_holidays.txt"
    known_empty = set(empty_log.read_text().split()) if empty_log.exists() else set()
    for i, day in enumerate(days, 1):
        p = DATA / "bars" / f"{day.isoformat()}.csv.gz"
        if p.exists() or day.isoformat() in known_empty:
            continue
        rows = get("/equities/bars/daily", {"date": day.isoformat()}, key)
        if rows:
            write_csv_gz(p, rows)
        else:
            empty_log.parent.mkdir(parents=True, exist_ok=True)
            with open(empty_log, "a") as f:
                f.write(day.isoformat() + "\n")
        print(f"[{i}/{len(days)}] {day} {len(rows)} 件", flush=True)
    print("完了")


if __name__ == "__main__":
    main()
