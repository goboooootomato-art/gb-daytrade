"""過去の日足データで「前日の動きを見て、翌日の寄り付きで買い→その日のうちに売る」
ルールを検証する。

使い方:  python scripts/backtest.py            (data/ を読んで results/ に書く)

考え方
- 朝8時のレポートで使えるのは「前日まで」の情報だけ。なので判定は前日(t)の
  終値までで行い、翌日(t+1)の寄り付きで買う。
- 決済は2通り:
  close : 大引け(終値)で売る
  tpsl  : +3%で利確 / -2%で損切り。どちらも届かなければ大引け。
          両方届いた日は順番が分からないので「負け」扱い(picks の判定ルールと同じ)。
- 手数料・税は含めない。
"""
import gzip
import sys
from pathlib import Path

import numpy as np
import pandas as pd

ROOT = Path(__file__).resolve().parent.parent
DATA = ROOT / "data"
OUT = ROOT / "results"

MAX_PRICE = 2000        # 1株2,000円以下
MIN_VALUE = 3e8         # 前日の売買代金3億円以上(売買しやすさ)
TP, SL = 0.03, -0.02
TOP_N = 3               # 1日に選ぶ銘柄数
MARKETS = {"0111", "0112", "0113"}  # プライム/スタンダード/グロース


def load():
    files = sorted((DATA / "bars").glob("*.csv.gz"))
    if not files:
        sys.exit("data/bars にデータがありません。先に jq_fetch.py を実行してください。")
    df = pd.concat((pd.read_csv(f, dtype={"Code": str}) for f in files), ignore_index=True)
    df["Date"] = pd.to_datetime(df["Date"])
    mpath = DATA / "master.csv.gz"
    if mpath.exists():
        m = pd.read_csv(mpath, dtype=str)
        m = m.sort_values("Date").drop_duplicates("Code", keep="last")
        keep = m[m["Mkt"].isin(MARKETS)][["Code", "CoName", "MktNm"]]
        if keep.empty:
            print("注意: 市場コードで絞り込めなかったので全銘柄を使います", file=sys.stderr)
            keep = m[["Code", "CoName", "MktNm"]]
        df = df.merge(keep, on="Code", how="inner")
    for c in ["O", "H", "L", "C", "Vo", "Va", "AdjO", "AdjH", "AdjL", "AdjC", "AdjVo", "UL", "LL"]:
        if c in df:
            df[c] = pd.to_numeric(df[c], errors="coerce")
    return df.sort_values(["Code", "Date"]).reset_index(drop=True)


def features(df):
    g = df.groupby("Code", group_keys=False)
    df["ret1"] = g["AdjC"].pct_change()
    df["ret3"] = g["AdjC"].pct_change(3)
    df["vol20"] = g["AdjVo"].transform(lambda s: s.shift(1).rolling(20, min_periods=15).mean())
    df["volratio"] = df["AdjVo"] / df["vol20"]
    df["ma25"] = g["AdjC"].transform(lambda s: s.rolling(25, min_periods=20).mean())
    df["hi20"] = g["AdjH"].transform(lambda s: s.shift(1).rolling(20, min_periods=15).max())
    rng = (df["H"] - df["L"]).replace(0, np.nan)
    df["closepos"] = (df["C"] - df["L"]) / rng
    # 翌日の値(売買する日)
    for c in ["Date", "O", "H", "L", "C", "AdjFactor"]:
        if c in df:
            df["n_" + c] = g[c].shift(-1)
    # 翌日に分割などがあると価格が飛ぶので除外
    if "n_AdjFactor" in df:
        df = df[(df["n_AdjFactor"].isna()) | (df["n_AdjFactor"] == 1)]
    return df


RULES = {
    "全銘柄(比較用)": lambda d: pd.Series(True, index=d.index),
    "A 前日急騰+出来高2倍": lambda d: (d.ret1 >= 0.05) & (d.volratio >= 2),
    "B 前日ストップ高": lambda d: d.UL == 1,
    "C 前日急落(-7%以下)の反発狙い": lambda d: d.ret1 <= -0.07,
    "D 高値引け+出来高2倍": lambda d: (d.closepos >= 0.9) & (d.volratio >= 2) & (d.ret1 >= 0.02),
    "E 20日高値更新+上昇トレンド": lambda d: (d.AdjC >= d.hi20) & (d.AdjC > d.ma25) & (d.volratio >= 1.5),
    "F 上昇トレンド中の押し目": lambda d: (d.AdjC > d.ma25) & (d.ret3 <= -0.05),
}


def trade(d):
    o, h, l, c = d.n_O, d.n_H, d.n_L, d.n_C
    r_close = c / o - 1
    hit_tp = h >= o * (1 + TP)
    hit_sl = l <= o * (1 + SL)
    r_tpsl = np.where(hit_sl, SL, np.where(hit_tp, TP, r_close))
    return r_close, pd.Series(r_tpsl, index=d.index)


def stats(r):
    r = r.dropna()
    if len(r) == 0:
        return dict(回数=0)
    wins, losses = r[r > 0].sum(), -r[r < 0].sum()
    return dict(
        回数=len(r),
        勝率=round((r > 0).mean() * 100, 1),
        平均損益pct=round(r.mean() * 100, 2),
        合計損益pct=round(r.sum() * 100, 1),
        PF=round(wins / losses, 2) if losses > 0 else np.inf,
    )


def run(df):
    base = df[(df.C <= MAX_PRICE) & (df.Va >= MIN_VALUE) & df.n_O.notna() & (df.n_O > 0)].copy()
    base["r_close"], base["r_tpsl"] = trade(base)
    dates = np.sort(base.Date.unique())
    mid = dates[len(dates) // 2] if len(dates) else None
    rows = []
    for name, rule in RULES.items():
        sel = base[rule(base).fillna(False)]
        # 実際のレポートと同じく、1日あたり出来高急増率の高い順に TOP_N だけ選ぶ版も見る
        top = sel.sort_values("volratio", ascending=False).groupby("Date").head(TOP_N)
        for label, s in [("全部", sel), (f"毎日上位{TOP_N}", top)]:
            for exitname in ["r_close", "r_tpsl"]:
                st = stats(s[exitname])
                st1 = stats(s[s.Date < mid][exitname]) if mid is not None else {}
                st2 = stats(s[s.Date >= mid][exitname]) if mid is not None else {}
                rows.append(dict(
                    ルール=name, 対象=label,
                    決済="大引け" if exitname == "r_close" else f"+{TP:.0%}利確/{SL:.0%}損切",
                    **st,
                    前半勝率=st1.get("勝率"), 後半勝率=st2.get("勝率"),
                    前半平均pct=st1.get("平均損益pct"), 後半平均pct=st2.get("平均損益pct"),
                ))
    return pd.DataFrame(rows), base


def md(t):
    cols = list(t.columns)
    lines = ["| " + " | ".join(cols) + " |", "|" + "---|" * len(cols)]
    for _, r in t.iterrows():
        lines.append("| " + " | ".join("" if pd.isna(v) else str(v) for v in r) + " |")
    return "\n".join(lines)


def main():
    df = features(load())
    res, base = run(df)
    OUT.mkdir(exist_ok=True)
    res.to_csv(OUT / "summary.csv", index=False, encoding="utf-8-sig")
    period = f"{base.Date.min():%Y-%m-%d} 〜 {base.n_Date.max():%Y-%m-%d}"
    ranked = res[(res.対象 != "全部") & (res.回数 >= 30)].sort_values("平均損益pct", ascending=False)
    with open(OUT / "summary.md", "w", encoding="utf-8") as f:
        f.write(f"# バックテスト結果\n\n期間: {period}(取引日ベース)\n\n")
        f.write(f"条件: 前日終値{MAX_PRICE}円以下、前日売買代金{MIN_VALUE/1e8:.0f}億円以上、"
                "翌日寄り付きで買い。手数料・税なし。\n\n")
        f.write("## 毎日上位3銘柄の成績(平均損益の高い順・30回以上)\n\n")
        f.write(md(ranked))
        f.write("\n\n## 全結果\n\n")
        f.write(md(res))
        f.write("\n")
    print(open(OUT / "summary.md", encoding="utf-8").read())


if __name__ == "__main__":
    main()
