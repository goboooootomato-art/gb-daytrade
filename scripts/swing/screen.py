import json,glob
import pandas as pd
out=[]
for p in glob.glob('kb/*.json'):
    d=json.load(open(p)); r=d['rows']
    if len(r)<80: continue
    cs=[x[4] for x in r]
    if any(abs(a/b-1)>0.35 for a,b in zip(cs,cs[1:])): continue
    df=pd.DataFrame(r[::-1],columns=['d','O','H','L','C','V'])
    df['ma25']=df.C.rolling(25).mean(); df['ma75']=df.C.rolling(75).mean()
    df['ma25_10']=df.ma25.shift(10); df['va']=df.C*df.V
    for k in (1,2,3):
        x=df.iloc[-k]
        up=x.C>x.ma75 and x.ma25>x.ma75 and x.ma25>x.ma25_10
        sig=up and x.L<=x.ma25*1.005 and x.C>x.ma25 and x.C>x.O
        gap=x.C/x.ma25-1
        if k==1 or sig:
            out.append(dict(code=p[3:-5],name=d['name'].split('【')[0],day=x.d,k=k,C=x.C,ma25=round(x.ma25,1),ma75=round(x.ma75,1),gap25=round(gap*100,1),up=up,sig=sig,va_oku=round(df.va.iloc[-20:].mean()/1e8,1),r20=round((x.C/df.C.iloc[-k-20]-1)*100,1)))
t=pd.DataFrame(out)
t=t[(t.C<=2000)]
print(len(t[t.k==1]),'銘柄(2000円以下)')
print('--- シグナル(直近3日) ---'); print(t[t.sig].sort_values('va_oku',ascending=False).to_string())
print('--- 上昇トレンドで25日線の0〜4%上(当日) ---')
print(t[(t.k==1)&t.up&(t.gap25.between(0,4))].sort_values('va_oku',ascending=False).to_string())
