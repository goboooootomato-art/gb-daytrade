import sys; sys.path.insert(0,'/home/user/gb-daytrade/scripts')
import jq_fetch as j, os, json
k=os.environ['JQUANTS_API_KEY']
rows=json.load(open(sys.argv[1] if len(sys.argv)>1 else 'day.json'))
def etf(c):
    n=int(c[:4]) if c[:4].isdigit() else 9999
    return 1300<=n<1700 or 2000<=n<2100 or 2500<=n<2600
rows=[r for r in rows if r['C'] and 200<=r['C']<=2000 and r['Va'] and not etf(r['Code'])]
rows.sort(key=lambda r:-r['Va'])
codes=[r['Code'] for r in rows[:150]]
os.makedirs('hist',exist_ok=True)
for i,c in enumerate(codes):
    p=f'hist/{c}.json'
    if os.path.exists(p): continue
    d=j.get("/equities/bars/daily",{"code":c,"from":"2024-09-24","to":"2026-09-18"},k)
    json.dump(d,open(p,'w')); print(i,c,len(d),flush=True)
print("done")
