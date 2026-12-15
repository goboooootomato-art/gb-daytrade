"""たくさんのルール案をまとめて試し、「たまたま」でないものを探す。

使い方:  python scripts/explore.py   (data/ を読んで results/explore.md / explore.csv に書く)

すべて「デイトレ」(買った日のうちに売る)。買いのみ(空売りなし)。手数料・税なし。
- 判定は前日(t)まで + 一部ルールは当日の寄り付き値(ギャップ)を使う
  (寄り付きを見てから買う形なので、実際は少し不利な値段になりうる)。
- 決済: 大引け / +2%利確のみ / -3%損切りのみ / +3%利確・-2%損切り(両方届いたら負け扱い)
- 1日あたり最大3銘柄(並び順は売買代金の大きい順)。

たまたまを避ける工夫
- 期間を3つに分けて(前・中・後)、3つともプラスかを見る。
- 前2/3の期間で良かったものが、残り1/3でも良いか(未来の検証)を見る。
"""
import sys
from pathlib import Path

import numpy as np
import pandas as pd

sys.path.insert(0, str(Path(__file__).resolve().parent))
from backtest import load, OUT, MAX_PRICE, MIN_VALUE, md  # noqa: E402

TOP_N = 3


def feats(df):
    g = df.groupby("Code", group_keys=False)
    c = df["AdjC"]
    df["ret1"] = g["AdjC"].pct_change()
    df["ret3"] = g["AdjC"].pct_change(3)
    df["ret5"] = g["AdjC"].pct_change(5)
    df["ret20"] = g["AdjC"].pct_change(20)
    df["ma5"] = g["AdjC"].transform(lambda s: s.rolling(5).mean())
    df["ma25"] = g["AdjC"].transform(lambda s: s.rolling(25, min_periods=20).mean())
    df["ma75"] = g["AdjC"].transform(lambda s: s.rolling(75, min_periods=60).mean())
    df["dev5"] = c / df["ma5"] - 1
    df["dev25"] = c / df["ma25"] - 1
    df["vol20"] = g["AdjVo"].transform(lambda s: s.shift(1).rolling(20, min_periods=15).mean())
    df["volratio"] = df["AdjVo"] / df["vol20"]
    df["hi20"] = g["AdjH"].transform(lambda s: s.shift(1).rolling(20, min_periods=15).max())
    df["lo20"] = g["AdjL"].transform(lambda s: s.shift(1).rolling(20, min_periods=15).min())
    rng = (df["H"] - df["L"]).replace(0, np.nan)
    df["closepos"] = (df["C"] - df["L"]) / rng
    df["range1"] = (df["H"] - df["L"]) / df["C"]
    df["atr10"] = g["range1"].transform(lambda s: s.rolling(10, min_periods=8).mean())
    d = df["AdjC"].diff().where(df["Code"] == df["Code"].shift())
    up = d.clip(lower=0)
    dn = (-d).clip(lower=0)
    for n in (2, 14):
        au = up.groupby(df["Code"]).transform(lambda s: s.ewm(alpha=1 / n, adjust=False).mean())
        ad = dn.groupby(df["Code"]).transform(lambda s: s.ewm(alpha=1 / n, adjust=False).mean())
        df[f"rsi{n}"] = 100 - 100 / (1 + au / ad.replace(0, np.nan))
    down = (df["ret1"] < 0).astype(int)
    df["downstreak"] = down.groupby((down != down.groupby(df["Code"]).shift()).cumsum()).cumsum() * down
    # 市場全体(この銘柄群の平均)の前日騰落と、25日線より上の銘柄の割合
    mk = df.groupby("Date").agg(mkt_ret=("ret1", "mean"))
    mk["mkt_ret5"] = (1 + mk["mkt_ret"]).rolling(5).apply(np.prod, raw=True) - 1
    df = df.merge(mk, left_on="Date", right_index=True, how="left")
    df = df.sort_values(["Code", "Date"]).reset_index(drop=True)
    g = df.groupby("Code", group_keys=False)
    for col in ["Date", "O", "H", "L", "C", "AdjFactor"]:
        df["n_" + col] = g[col].shift(-1)
    df = df[(df["n_AdjFactor"].isna()) | (df["n_AdjFactor"] == 1)]
    df["gap"] = df["n_O"] / df["C"] - 1
    df["dow"] = df["n_Date"].dt.dayofweek
    return df


def exits(d):
    o, h, l, c = d.n_O, d.n_H, d.n_L, d.n_C
    rc = c / o - 1
    tp2 = np.where(h >= o * 1.02, 0.02, rc)
    sl3 = np.where(l <= o * 0.97, -0.03, rc)
    both = np.where(l <= o * 0.98, -0.02, np.where(h >= o * 1.03, 0.03, rc))
    return {"大引け": rc, "+2%利確": tp2, "-3%損切": sl3, "+3%/-2%": both}


T = 1  # 読みやすさ用
RULES = {
    # 比較用
    "全銘柄": lambda d: d.C > 0,
    # 押し目・逆張り
    "3日-5%&25日線上": lambda d: (d.ret3 <= -0.05) & (d.AdjC > d.ma25),
    "3日-5%&75日線上": lambda d: (d.ret3 <= -0.05) & (d.AdjC > d.ma75),
    "5日-8%&75日線上": lambda d: (d.ret5 <= -0.08) & (d.AdjC > d.ma75),
    "RSI2<10": lambda d: d.rsi2 < 10,
    "RSI2<10&75日線上": lambda d: (d.rsi2 < 10) & (d.AdjC > d.ma75),
    "RSI14<30": lambda d: d.rsi14 < 30,
    "5日線-5%乖離": lambda d: d.dev5 <= -0.05,
    "25日線-10%乖離": lambda d: d.dev25 <= -0.10,
    "4日連続下落": lambda d: d.downstreak >= 4,
    "安値引け(-3%以上下落)": lambda d: (d.closepos <= 0.1) & (d.ret1 <= -0.03),
    "20日安値割れ": lambda d: d.AdjC < d.lo20,
    # 順張り
    "20日高値更新": lambda d: d.AdjC >= d.hi20,
    "20日騰落+20%以上": lambda d: d.ret20 >= 0.20,
    "前日+3〜5%&高値引け": lambda d: d.ret1.between(0.03, 0.05) & (d.closepos >= 0.8),
    "出来高3倍&陽線": lambda d: (d.volratio >= 3) & (d.ret1 > 0),
    # 値動きの小ささ・大きさ
    "値幅が小さい(ATR<2%)": lambda d: d.atr10 < 0.02,
    "値幅が大きい(ATR>6%)": lambda d: d.atr10 > 0.06,
    # 市場全体
    "市場が前日-1%以下": lambda d: d.mkt_ret <= -0.01,
    "市場が前日+1%以上": lambda d: d.mkt_ret >= 0.01,
    "市場5日-3%以下": lambda d: d.mkt_ret5 <= -0.03,
    "市場-1%&個別3日-5%": lambda d: (d.mkt_ret <= -0.01) & (d.ret3 <= -0.05),
    # 寄り付きのギャップ(9時の寄り値を見てから買う)
    "寄りで-2%以上ギャップダウン": lambda d: d.gap <= -0.02,
    "寄りで-4%以上ギャップダウン": lambda d: d.gap <= -0.04,
    "GD-2%&75日線上": lambda d: (d.gap <= -0.02) & (d.AdjC > d.ma75),
    "寄りで+2%以上ギャップアップ": lambda d: d.gap >= 0.02,
    "GD-2%&市場前日-1%": lambda d: (d.gap <= -0.02) & (d.mkt_ret <= -0.01),
    # 曜日
    "月曜": lambda d: d.dow == 0,
    "金曜": lambda d: d.dow == 4,
}


def summarize(r, dates, cuts):
    r = pd.Series(r, index=dates.index)
    out = dict(回数=len(r), 勝率=round((r > 0).mean() * 100, 1), 平均pct=round(r.mean() * 100, 2))
    for i, (a, b) in enumerate(zip(cuts[:-1], cuts[1:])):
        part = r[(dates >= a) & (dates < b)]
        out[f"平均{'前中後'[i]}"] = round(part.mean() * 100, 2) if len(part) else np.nan
    trn = r[dates < cuts[2]]
    tst = r[dates >= cuts[2]]
    out["検証前2/3"] = round(trn.mean() * 100, 2)
    out["検証後1/3"] = round(tst.mean() * 100, 2) if len(tst) else np.nan
    out["後1/3勝率"] = round((tst > 0).mean() * 100, 1) if len(tst) else np.nan
    return out


def main():
    df = feats(load())
    base = df[(df.C <= MAX_PRICE) & (df.Va >= MIN_VALUE) & (df.n_O > 0) & df.n_C.notna()
              & df.ma75.notna()].copy()
    dates = np.sort(base.n_Date.unique())
    cuts = [dates[0], dates[len(dates) // 3], dates[2 * len(dates) // 3], dates[-1] + np.timedelta64(1, "D")]
    rows = []
    for name, rule in RULES.items():
        sel = base[rule(base).fillna(False)]
        top = sel.sort_values("Va", ascending=False).groupby("n_Date").head(TOP_N)
        for label, s in [("全部", sel), ("毎日3つ", top)]:
            if len(s) < 30:
                continue
            for ex, r in exits(s).items():
                rows.append(dict(ルール=name, 対象=label, 決済=ex,
                                 **summarize(np.asarray(r), s.n_Date, cuts)))
    res = pd.DataFrame(rows)
    res["3期間ともプラス"] = (res[["平均前", "平均中", "平均後"]] > 0).all(axis=1)
    OUT.mkdir(exist_ok=True)
    res.to_csv(OUT / "explore.csv", index=False, encoding="utf-8-sig")
    period = f"{pd.Timestamp(dates[0]):%Y-%m-%d} 〜 {pd.Timestamp(dates[-1]):%Y-%m-%d}"
    good = res[(res.回数 >= 60) & res["3期間ともプラス"]].sort_values("平均pct", ascending=False)
    top3 = res[(res.対象 == "毎日3つ") & (res.回数 >= 60)].sort_values("検証前2/3", ascending=False).head(15)
    with open(OUT / "explore.md", "w", encoding="utf-8") as f:
        f.write(f"# いろいろなルールの検証\n\n売買日: {period}。前日終値{MAX_PRICE}円以下・"
                f"前日売買代金{MIN_VALUE/1e8:.0f}億円以上。買った日のうちに売る。手数料・税なし。\n\n")
        f.write("## 3つの期間すべてでプラスだったもの(60回以上)\n\n")
        f.write(md(good) if len(good) else "なし\n")
        f.write("\n\n## 毎日3つ選ぶ版: 前2/3で良かった順 → 後1/3でどうだったか\n\n")
        f.write(md(top3))
        f.write("\n\n## 全結果\n\n")
        f.write(md(res))
        f.write("\n")
    pd.set_option("display.width", 250, "display.max_columns", 30, "display.max_rows", 300)
    print(period)
    print(good.to_string())
    print(top3.to_string())


if __name__ == "__main__":
    main()
