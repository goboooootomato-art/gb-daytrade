import json,glob,sys
import pandas as pd, numpy as np
fr=[]
for p in glob.glob('hist/*.json'):
    d=pd.DataFrame(json.load(open(p)))
    if len(d)<150: continue
    fr.append(d)
df=pd.concat(fr)
df=df[['Date','Code','AdjO','AdjH','AdjL','AdjC','AdjVo','Va']].rename(columns={'AdjO':'O','AdjH':'H','AdjL':'L','AdjC':'C','AdjVo':'V'})
df['Date']=pd.to_datetime(df['Date']); df=df.sort_values(['Code','Date']).dropna(subset=['O','C'])
g=df.groupby('Code')
df['ma25']=g['C'].transform(lambda s:s.rolling(25).mean())
df['ma75']=g['C'].transform(lambda s:s.rolling(75).mean())
df['ma25_10']=g['ma25'].shift(10)
df['r5']=g['C'].pct_change(5)
df['r1']=g['C'].pct_change(1)
df['hi20']=g['H'].transform(lambda s:s.rolling(20).max().shift(1))
df['v20']=g['V'].transform(lambda s:s.rolling(20).mean().shift(1))
up=(df.C>df.ma75)&(df.ma25>df.ma75)&(df.ma25>df.ma25_10)
rules={
 'ALL 全部(比較)':pd.Series(True,index=df.index),
 'P1 上昇トレンドの押し目(25日線付近, 5日で-3%以下)':up&(df.r5<=-0.03)&(df.C/df.ma25-1).between(-0.04,0.01),
 'P2 上昇トレンドで25日線タッチ+陽線':up&(df.L<=df.ma25*1.005)&(df.C>df.ma25)&(df.C>df.O),
 'P3 上昇トレンド中の急な下げ(5日-7%以下)':up&(df.r5<=-0.07),
 'B1 20日高値ブレイク+出来高1.5倍(上昇トレンド)':up&(df.C>df.hi20)&(df.V>1.5*df.v20),
 'D1 下落中の急落(5日-10%以下, 75日線の下)':(df.C<df.ma75)&(df.r5<=-0.10),
}
exits=[('5日後の終値',5,None,None),('10日後の終値',10,None,None),('+5%利確/-3%損切/最大10日',10,.05,-.03),('+8%利確/-4%損切/最大15日',15,.08,-.04),('+10%利確/-5%損切/最大20日',20,.10,-.05)]
arr={c:d.reset_index(drop=True) for c,d in df.groupby('Code')}
start=pd.Timestamp('2025-01-06')  # MA warmup
mid=pd.Timestamp('2025-11-15')
out=[]
for rn,mask in rules.items():
    sig=df[mask&(df.Date>=start)&(df.C<=2000)][['Code','Date']]
    for en,hold,tp,sl in exits:
        res=[]
        for c,grp in sig.groupby('Code'):
            d=arr[c]; idx=d.index[d.Date.isin(grp.Date)]
            last_exit=-1
            for i in idx:
                if i+1>=len(d) or i+1<=last_exit: continue  # no overlapping positions per stock
                e=d.O[i+1]; ret=None; j=i+1
                for j in range(i+1,min(i+1+hold,len(d))):
                    if sl is not None:
                        if j>i+1 and d.O[j]<=e*(1+sl): ret=d.O[j]/e-1; break
                        if d.L[j]<=e*(1+sl): ret=sl; break
                        if j>i+1 and d.O[j]>=e*(1+tp): ret=d.O[j]/e-1; break
                        if d.H[j]>=e*(1+tp): ret=tp; break
                if j-(i+1)<hold-1 and ret is None: continue  # data ends
                if ret is None: ret=d.C[j]/e-1
                last_exit=j
                res.append((d.Date[i],ret,j-i))
        if not res: continue
        r=pd.DataFrame(res,columns=['d','r','days'])
        a=r[r.d<mid].r; b=r[r.d>=mid].r
        pf=r.r[r.r>0].sum()/max(1e-9,-r.r[r.r<0].sum())
        out.append([rn,en,len(r),round((r.r>0).mean()*100,1),round(r.r.mean()*100,2),round(r.r.median()*100,2),round(pf,2),round((a>0).mean()*100,1),round(a.mean()*100,2),round((b>0).mean()*100,1),round(b.mean()*100,2),round(r.r.min()*100,1),round(r.days.mean(),1)])
t=pd.DataFrame(out,columns=['ルール','決済','回数','勝率','平均%','中央値%','PF','前半勝率','前半平均%','後半勝率','後半平均%','最悪%','平均保有日'])
print(df.Code.nunique(),'銘柄', df.Date.min().date(), df.Date.max().date())
print(t.to_markdown(index=False))
