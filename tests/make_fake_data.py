"""動作確認用のニセデータを作る(結果は意味なし)。 python tests/make_fake_data.py <出力先>"""
import gzip, sys, csv
from pathlib import Path
import numpy as np, pandas as pd
out = Path(sys.argv[1]); (out / "bars").mkdir(parents=True, exist_ok=True)
rng = np.random.default_rng(0)
days = pd.bdate_range("2025-01-06", periods=80)
codes = [f"{1000+i}0" for i in range(60)]
price = {c: rng.uniform(200, 2500) for c in codes}
for d in days:
    rows = []
    for c in codes:
        o = price[c] * (1 + rng.normal(0, 0.02)); cl = o * (1 + rng.normal(0, 0.03))
        h = max(o, cl) * (1 + abs(rng.normal(0, 0.01))); l = min(o, cl) * (1 - abs(rng.normal(0, 0.01)))
        vo = int(rng.lognormal(13, 1)); price[c] = cl
        rows.append(dict(Date=d.date().isoformat(), Code=c, O=o, H=h, L=l, C=cl, Vo=vo, Va=vo*cl,
                         AdjO=o, AdjH=h, AdjL=l, AdjC=cl, AdjVo=vo, AdjFactor=1, UL=int(rng.random()<0.02), LL=0))
    with gzip.open(out / "bars" / f"{d.date()}.csv.gz", "wt", newline="") as f:
        w = csv.DictWriter(f, fieldnames=list(rows[0])); w.writeheader(); w.writerows(rows)
pd.DataFrame([dict(Date="2025-01-06", Code=c, CoName="テスト", Mkt="0111", MktNm="プライム") for c in codes]).to_csv(out / "master.csv.gz", index=False)
