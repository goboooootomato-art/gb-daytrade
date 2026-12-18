"""スイング(25日線タッチ+陽線)の毎日レポート。
使い方: python scripts/swing/daily.py [--start 2026-12-16] [--cache /tmp/kb_swing] [--csv 出力CSV]
- pool.txt の銘柄の日足を株探スマホ版から取り直し(1日1回、約15分)、
- start 以降に出た「合図」を全部、翌日寄りで仮想買い → +8%利確 / -4%損切り / 15営業日で手じまい、
  を毎回最初から計算し直す(実行を休んだ日があっても結果がずれない)。
- 結果を CSV に書き、投稿用のまとめ(JSON)を標準出力に出す。
"""
import argparse
import datetime as dt
import json
import os
import re
import subprocess
import time
from pathlib import Path

import pandas as pd

HERE = Path(__file__).resolve().parent
TP, SL, HOLD, MAXP = 0.08, -0.04, 15, 2000


def rows_of(h):
    out = []
    for m in re.finditer(r'<th class="sticky">(\d+/\d+)</th>(.*?)</tr>', h, re.S):
        tds = re.findall(r'<td>(.*?)</td>', m.group(2), re.S)
        v = [re.sub(r'<.*?>', '', t).replace(',', '').replace('株', '').strip() for t in tds]
        try:
            out.append([m.group(1)] + [float(v[i]) for i in (0, 1, 2, 3)] + [float(v[-1])])
        except Exception:
            pass
    return out


def scrape(code, cache, today):
    p = cache / f'{code}.json'
    if p.exists():
        d = json.load(open(p))
        if d.get('fetched') == today:
            return d
    allr, name = [], ''
    for pg in (1, 2, 3):
        u = f'https://s.kabutan.jp/stocks/{code}/historical_prices/daily/' + (f'?page={pg}' if pg > 1 else '')
        h = subprocess.run(['curl', '-s', '--max-time', '30', u], capture_output=True, text=True).stdout
        if pg == 1:
            m = re.search(r'<title>(.*?)【', h)
            name = m.group(1) if m else ''
        r = rows_of(h)
        allr += r
        time.sleep(1)
        if not r:
            break
    seen, uniq = set(), []
    for r in allr:
        if r[0] not in seen:
            seen.add(r[0])
            uniq.append(r)
    d = {'name': name, 'rows': uniq, 'fetched': today}
    json.dump(d, open(p, 'w'), ensure_ascii=False)
    return d


def to_frame(rows, today):
    df = pd.DataFrame(rows[::-1], columns=['md', 'O', 'H', 'L', 'C', 'V'])
    dates = []
    for md in df.md:
        m, d = map(int, md.split('/'))
        y = today.year - (1 if m > today.month else 0)
        dates.append(dt.date(y, m, d))
    df['date'] = dates
    df['ma25'] = df.C.rolling(25).mean()
    df['ma75'] = df.C.rolling(75).mean()
    df['ma25_10'] = df.ma25.shift(10)
    df['up'] = (df.C > df.ma75) & (df.ma25 > df.ma75) & (df.ma25 > df.ma25_10)
    df['sig'] = df.up & (df.L <= df.ma25 * 1.005) & (df.C > df.ma25) & (df.C > df.O) & (df.C <= MAXP)
    return df


def replay(df, i):
    """i日目の合図 → i+1日目の寄りで買う。"""
    if i + 1 >= len(df):
        return dict(status='明日の寄りで買う', entry=None)
    e = df.O[i + 1]
    tp, sl = e * (1 + TP), e * (1 + SL)
    j = i + 1
    for j in range(i + 1, min(i + 1 + HOLD, len(df))):
        if j > i + 1 and df.O[j] <= sl:
            return dict(status='損切り(窓あけ)', entry=e, exit=df.O[j], exit_date=df.date[j], days=j - i)
        if df.L[j] <= sl:  # 同じ日に利確にも届いていても損切り扱い(慎重側)
            return dict(status='損切り', entry=e, exit=round(sl, 1), exit_date=df.date[j], days=j - i)
        if j > i + 1 and df.O[j] >= tp:
            return dict(status='利確(窓あけ)', entry=e, exit=df.O[j], exit_date=df.date[j], days=j - i)
        if df.H[j] >= tp:
            return dict(status='利確', entry=e, exit=round(tp, 1), exit_date=df.date[j], days=j - i)
    held = j - i
    if held >= HOLD:
        return dict(status='期限で売却', entry=e, exit=df.C[j], exit_date=df.date[j], days=held)
    return dict(status='保有中', entry=e, now=df.C[len(df) - 1], days=held)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('--start', default='2026-12-16')
    ap.add_argument('--cache', default='/tmp/kb_swing')
    ap.add_argument('--csv', default='/mnt/project-files/daytrade/swing-trades.csv')
    a = ap.parse_args()
    today = dt.date.fromisoformat(os.environ['TODAY']) if os.environ.get('TODAY') else dt.date.today()
    cache = Path(a.cache)
    cache.mkdir(parents=True, exist_ok=True)
    start = dt.date.fromisoformat(a.start)
    codes = (HERE / 'pool.txt').read_text().strip().split(',')
    trades, waits, latest, nfail = [], [], None, 0
    for c in codes:
        d = scrape(c, cache, today.isoformat())
        r = d['rows']
        if len(r) < 80:
            nfail += 1
            continue
        cs = [x[4] for x in r]
        if any(abs(x / y - 1) > 0.35 for x, y in zip(cs, cs[1:])):  # 株式分割などで値が飛んでいる
            continue
        df = to_frame(r, today)
        latest = max(latest or df.date.iloc[-1], df.date.iloc[-1])
        va = float((df.C * df.V).iloc[-20:].mean() / 1e8)
        for i in df.index[(df.date >= start) & df.sig]:
            t = replay(df, i)
            t.update(code=c, name=d['name'], signal_date=df.date[i].isoformat(), signal_close=df.C[i],
                     ma25=round(df.ma25[i], 1), va_oku=round(va, 1))
            trades.append(t)
        x = df.iloc[-1]
        if x.up and not x.sig and 0 <= x.C / x.ma25 - 1 <= 0.03 and x.C <= MAXP:
            waits.append(dict(code=c, name=d['name'], close=x.C, ma25=round(x.ma25, 1),
                              gap_pct=round((x.C / x.ma25 - 1) * 100, 1), va_oku=round(va, 1)))
    t = pd.DataFrame(trades)
    for col in ('entry', 'exit', 'exit_date', 'days', 'now'):
        if col not in t:
            t[col] = None
    if len(t):
        t['pnl_pct'] = ((t['exit'] / t.entry - 1) * 100).round(2)
        t['pnl_100'] = ((t['exit'] - t.entry) * 100).round(0)
        t['now_pct'] = ((t['now'] / t.entry - 1) * 100).round(2)
        t['tp_price'] = (t.entry * (1 + TP)).round(1)
        t['sl_price'] = (t.entry * (1 + SL)).round(1)
        t = t.sort_values(['signal_date', 'va_oku'], ascending=[True, False])
        cols = ['signal_date', 'code', 'name', 'signal_close', 'entry', 'tp_price', 'sl_price', 'status',
                'exit_date', 'exit', 'days', 'pnl_pct', 'pnl_100', 'now', 'now_pct', 'va_oku']
        t.reindex(columns=cols).to_csv(a.csv, index=False)
        done = t[t.pnl_pct.notna()]
    else:
        done = t
    busy = set(t[t.status.isin(['保有中', '明日の寄りで買う'])].code) if len(t) else set()
    rec = lambda z: json.loads(z.to_json(orient='records', force_ascii=False, date_format='iso'))
    out = dict(
        today=today.isoformat(), latest_data_date=str(latest), codes=len(codes), fetch_failed=nfail,
        new_signals=rec(t[t.status == '明日の寄りで買う']) if len(t) else [],
        holding=rec(t[t.status == '保有中']) if len(t) else [],
        closed_today=rec(done[done.exit_date == latest]) if len(done) else [],
        waits=sorted([w for w in waits if w['code'] not in busy], key=lambda w: -w['va_oku'])[:5],
        total=dict(n=len(done), win=int((done.pnl_pct > 0).sum()) if len(done) else 0,
                   sum_100=int(done.pnl_100.sum()) if len(done) else 0,
                   avg_pct=round(float(done.pnl_pct.mean()), 2) if len(done) else None,
                   worst_pct=round(float(done.pnl_pct.min()), 2) if len(done) else None),
    )
    print(json.dumps(out, ensure_ascii=False, default=str, indent=1))


if __name__ == '__main__':
    main()
