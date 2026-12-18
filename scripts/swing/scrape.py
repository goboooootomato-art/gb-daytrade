import re,json,os,time,subprocess,sys
codes=sys.argv[1].split(',')
os.makedirs('kb',exist_ok=True)
def rows(h):
    out=[]
    for m in re.finditer(r'<th class="sticky">(\d+/\d+)</th>(.*?)</tr>',h,re.S):
        tds=re.findall(r'<td>(.*?)</td>',m.group(2),re.S)
        vals=[re.sub(r'<.*?>','',t).replace(',','').replace('株','').strip() for t in tds]
        try: out.append([m.group(1)]+[float(vals[i]) for i in (0,1,2,3)]+[float(vals[-1])])
        except: pass
    return out
for c in codes:
    p=f'kb/{c}.json'
    if os.path.exists(p): continue
    allr=[];name=''
    for pg in (1,2,3):
        u=f'https://s.kabutan.jp/stocks/{c}/historical_prices/daily/'+(f'?page={pg}' if pg>1 else '')
        h=subprocess.run(['curl','-s',u],capture_output=True,text=True).stdout
        if pg==1:
            m=re.search(r'<title>(.*?)</title>',h); name=m.group(1) if m else ''
        r=rows(h); allr+=r; time.sleep(1)
        if not r: break
    seen=set(); uniq=[]
    for r in allr:
        if r[0] in seen: continue
        seen.add(r[0]); uniq.append(r)
    json.dump({'name':name,'rows':uniq},open(p,'w'),ensure_ascii=False)
    print(c,len(uniq),name[:30],flush=True)
