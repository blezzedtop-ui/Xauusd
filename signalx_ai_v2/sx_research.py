"""Private paper journal and diagnostics. Never places orders."""
import json
import asyncio, datetime as dt, hashlib, io, math, os, statistics, time
from zoneinfo import ZoneInfo
import httpx

TZ=ZoneInfo("Asia/Tashkent")
NY=ZoneInfo("America/New_York")
BOARD={}
CAL={}
import sx_links
CMDS=sx_links.CMDS | set("/menu /trend /zones /buy /sell /entry /liquidity /chart /news /stats /risk /backtest /status /ai /correlation /history /cost".split())
MENU="""🟡 XAU • Tahlil
/xau   /trend   /zones   /buy   /sell
/entry   /liquidity   /chart H1
/news   /correlation   /ai Nega SELL?

🔶 /master   /gpt   /tv
/tv_setup • yangi kanal   /tv_stop   /pine

🔷 SIGNALX PRO
/pro   /pro_on   /pro_stop

📊 Sinov va nazorat
/stats   /history   /backtest snr M15
/risk   /cost   /status
/xau_on   /xau_stop
Vaqt • Toshkent. Barcha natijalar virtual."""
def stamp(t):
    return dt.datetime.fromtimestamp(t,TZ).strftime("%d.%m %H:%M")
def session(t):
    h=dt.datetime.fromtimestamp(t,NY).hour
    if 8<=h<17:return "NY"
    if 8<=dt.datetime.fromtimestamp(t,ZoneInfo("Europe/London")).hour<17:return "London"
    return "Asia"
def rows(s,f):
    return s.get("feeds",{}).get(f,{}).get("rows",[])
def trends(scan):
    import analysis_terminal as a
    return {f:a.bias(v["rows"]) for f,v in scan["feeds"].items() if not scan.get("opened") or v["live"]}
def consensus(t,frames):
    sides=[t.get(k) for k in frames]
    for side in ("BUY","SELL"):
        if sides.count(side)>=2 and sides.count(side)>len(frames)/2:return side
    return "NEUTRAL"
def grade(z,t):
    sources=set(z["src"])
    n=20 if consensus(t,("D1","H4","H1"))==z["side"] else 0
    n+=sum(w for k,w in (("snr",15),("fibonacci",15),("ict",15),("smt",10)) if k in sources)
    if "trendline" in sources and z.get("touches",0)>=3:n+=10
    if z.get("stage",0)>=2:n+=5
    if z.get("stage",0)>=3:n+=10
    return n
def zone_list(s,side=None,watch=None):
    lines=["★ Kamida 2 usul • ball ehtimollik emas"]
    for f,g in s["levels"].items():
        for k,z in g.items():
            if side and k!=side:continue
            active=(watch or {}).get(f+k,{})
            if active and min(active["hi"],z["hi"])>max(active["lo"],z["lo"]):z=active
            lines.append(f'{"★" if z["strong"] else "·"} {f} {k} {z["lo"]:.2f}–{z["hi"]:.2f} • {grade(z,s["trends"])}/100 • {"+".join(z["src"])}')
    return "\n".join(lines) if len(lines)>1 else "Mos zona topilmadi."
def liquidity(s):
    out=["Likvidlik • yopilgan shamlar"]
    for f in ("MN1","W1","D1"):
        a=rows(s,f)
        if a:out.append(f'{f} oldingi H/L {a[-1][2]:.2f} / {a[-1][3]:.2f}')
    a=rows(s,"M15")
    if len(a)<30:return "\n".join(out)
    last=a[-1];prior=a[-25:-1]
    for name,zone,start,end in [("Asia","Asia/Tokyo",9,17),("London","Europe/London",8,17),("NY","America/New_York",8,17)]:
        groups={}
        for b in a:
            d=dt.datetime.fromtimestamp(b[0],ZoneInfo(zone))
            if start<=d.hour<end:groups.setdefault(d.date(),[]).append(b)
        if groups:
            date=max(groups);g=groups[date]
            out.append(f'{name} {date:%d.%m} H/L {max(v[2] for v in g):.2f} / {min(v[3] for v in g):.2f}')
    tol=statistics.mean(b[2]-b[3] for b in prior)*.1
    for col,name,sign in [(2,"High",1),(3,"Low",-1)]:
        edge=max(prior,key=lambda b:b[col]*sign)[col]
        same=sum(abs(b[col]-edge)<=tol for b in prior)
        note=" • Equal "+name if same>=2 else ""
        if (last[col]-edge)*sign>0 and (last[4]-edge)*sign<0:note+=" • sweep / soxta yorilish"
        out.append(f'M15 × 24 {name} {edge:.2f}'+note)
    return "\n".join(out)

def make(source,f,side,t,entry,sl,targets,strategy,created=None):
    sign=1 if side=="BUY" else -1
    if not targets or not all(isinstance(v,(int,float)) and math.isfinite(v) and v>0 for v in [entry,sl,*targets]):return
    if (entry-sl)*sign<=0 or any((b-a)*sign<=0 for a,b in zip([entry]+targets,targets)):return
    key=f"{source}:{strategy}:{f}:{side}:{t}"
    uid=source+"-"+hashlib.sha256(key.encode()).hexdigest()[:10].upper()
    return dict(id=uid,frame=f,side=side,at=t,session=session(t),strategy=strategy,
                entry=entry,sl=sl,tp=targets,next=created if created is not None else t,
                filled=False,hits=0,gross=0.,bars=0,status="WAIT")
def paper_step(p,r,secs=300,cost=0):
    if p["status"] not in ("WAIT","OPEN") or r[0]<p["next"]:return []
    t,o,h,l,c=r;p["next"]=t+secs;p["bars"]+=1
    e=p["entry"];buy=p["side"]=="BUY";risk=abs(e-p["sl"]);hit=p["hits"]
    notes=[]
    if not p["filled"]:
        if not l<=e<=h:
            if p["bars"]>=12:p["status"]="EXPIRED";return ["Entry amalga oshmadi"]
            return []
        p["filled"]=True;p["status"]="OPEN";p["fill"]=t
        notes.append("Entry tegdi")
    stop=e if hit else p["sl"]
    n=len(p["tp"])
    if (l<=stop if buy else h>=stop):
        p["status"]="BE" if hit else "SL"
        if not hit:p["gross"]=-1.
        notes.append(p["status"])
    elif t>p["fill"]:
        for i in range(hit,n):
            level=p["tp"][i]
            if h<level if buy else l>level:break
            p["hits"]+=1;p["gross"]+=abs(level-e)/risk/n
            notes.append(f"TP{i+1}")
        if p["hits"]==n:p["status"]="TP"
        elif not hit and p["hits"]:notes.append("SL → BE")
    if p["status"]=="OPEN" and p["bars"]>=72:
        p["status"]="TIME"
        p["gross"]+=(c-e)*(1 if buy else -1)/risk*(1-p["hits"]/n)
        notes.append("Vaqt tugadi")
    if p["status"] not in ("WAIT","OPEN"):
        p["net"]=round(p["gross"]-cost/risk,4);p["end"]=t+secs
        notes.append(f'{p["net"]:+.2f}R')
    return notes
def record(book,plans,cost):
    result=[]
    for p in plans:
        if not p or p["id"] in book:continue
        p=dict(p,cost=cost)
        book[p["id"]]=p
        result.append(p)
    return result
def settle(book,bars):
    import app
    notes=[]
    if not bars:return notes
    for p in book.values():
        if p["status"] not in ("WAIT","OPEN"):continue
        for r in bars:
            if r[0]<p["next"]:continue
            if r[0]>p["next"] and (r[0]-p["next"]>7*86400 or any(app.gold_session_open(k) for k in range(p["next"],r[0],300))):
                p["status"]="GAP";notes.append(f'⚠ {p["id"]} • shamlar yetishmaydi, statistikadan chiqarildi');break
            a=paper_step(p,r,cost=p["cost"])
            if a:notes.append(f'{p["id"]} • {stamp(r[0]+300)} • '+", ".join(a))
            if p["status"] not in ("WAIT","OPEN"):break
    return notes
def metrics(series):
    if not series:return "Yopilgan sinovlar yo‘q"
    pos=[v for v in series if v>0];neg=-sum(v for v in series if v<0)
    pf=f'{sum(pos)/neg:.2f}' if neg else '—'
    peak=dd=total=streak=bad=0
    for v in series:
        total+=v;peak=max(peak,total);dd=max(dd,peak-total)
        streak=streak+1 if v<0 else 0;bad=max(streak,bad)
    return f'{len(series)} ta • Win {100*len(pos)/len(series):.1f}% • PF {pf}\n{total:+.2f}R • E {total/len(series):+.2f}R • DD {dd:.2f}R • zarar seriyasi {bad}'
def summary(book):
    done=sorted([p for p in book.values() if "net" in p],key=lambda p:p["end"])
    lines=[metrics([p["net"] for p in done])]
    costs={p.get("cost",0) for p in book.values()}
    if costs:lines.append(f"Xarajat {min(costs):.2f}–{max(costs):.2f} USD/oz")
    for tag in ("side","frame","session","strategy"):
        for name in sorted({p[tag] for p in done}):
            vals=[p["net"] for p in done if p[tag]==name]
            lines.append(f'{name} • {len(vals)} ta • {sum(vals):+.2f}R')
    for status in ("WAIT","OPEN","GAP","EXPIRED"):
        n=sum(p["status"]==status for p in book.values())
        if n:lines.append(f'{status} {n}')
    return "\n".join(lines)
def history(books,active=False):
    entries=sorted([p for b in books for p in b.values() if not active or p["status"] in ("OPEN","WAIT")],key=lambda p:-p["at"])
    return "\n".join(f'{p["id"]} {stamp(p["at"])} {p["frame"]} {p["side"]} {p["status"]} • {p["hits"]} TP\nEntry {p["entry"]:.2f} SL {p["sl"]:.2f} TP '+"/".join(f'{v:.2f}' for v in p["tp"]) for p in entries[:12]) or "Signal yo‘q."

def week(t):
    d=dt.datetime.fromtimestamp(t,NY).date()
    return d-dt.timedelta(days=(d.weekday()+1)%7)

def official(now,ical):
    import re
    # Confirmed snapshot of BLS January and the Fed's published 2027 dates.
    dates={"20261230T140000":"FOMC minutes","20270105T100000":"JOLTS","20270108T083000":"NFP / ishsizlik","20270113T083000":"CPI","20270114T083000":"PPI"}
    for md in ("0127","0317","0428","0609","0728","0915","1117"):
        dates["2027"+md+"T140000"]="FOMC"
        dates["2027"+md+"T143000"]="Fed matbuot anjumani"
    events={int(dt.datetime.strptime(d,"%Y%m%dT%H%M%S").replace(tzinfo=NY).timestamp()):v for d,v in dates.items()}
    releases=[]
    for raw in ical.replace("\r","").split("BEGIN:VEVENT")[1:]:
        start=re.search(r"^DTSTART([^:]*):([0-9T]+Z?)$",raw,re.M)
        title=re.search(r"^SUMMARY:(.+)$",raw,re.M)
        if not start or not title:continue
        try:
            t=int(dt.datetime.strptime(start[2].rstrip("Z"),"%Y%m%dT%H%M%S").replace(tzinfo=dt.timezone.utc if start[2].endswith("Z") else NY).timestamp())
        except ValueError:continue
        releases.append(t)
        if any(q in title[1].lower() for q in ("employment situation","consumer price","producer price","job openings","employment cost")):
            events.setdefault(t,title[1][:85])
    cutoff=dt.datetime(2027,2,1,tzinfo=NY).timestamp()
    supported=dt.datetime(2026,12,26,tzinfo=NY).timestamp()<=now<cutoff
    if releases and max(releases)>now+7*86400 and now<dt.datetime(2027,12,1,tzinfo=NY).timestamp() and min(releases)<now+7*86400:
        supported=True
    return sorted(events.items()),supported

async def calendar(client):
    now=int(time.time())
    if now-CAL.get("tried",0)<900:return
    CAL["tried"]=now
    try:
        r=await client.get("https://nfs.faireconomy.media/ff_calendar_thisweek.json",timeout=5)
        r.raise_for_status()
        items=r.json()
        if not isinstance(items,list) or not items:raise ValueError()
        events=[];covered=False
        for item in items:
            d=dt.datetime.fromisoformat(item["date"].replace("Z","+00:00"))
            if not d.tzinfo:raise ValueError()
            t=int(d.timestamp())
            if week(t)!=week(now):continue
            covered=True
            if item["country"]=="USD" and item["impact"]=="High":events.append((t,str(item["title"])[:100]))
        if covered:
            CAL.update(at=now,events=sorted(events),source="Forex Factory • USD High")
            print("SX calendar FF",len(events),flush=True)
            return
    except Exception as e:print("SX calendar FF",type(e).__name__,getattr(getattr(e,"response",None),"status_code",0),flush=True)
    ical=""
    try:
        r=await client.get("https://www.bls.gov/schedule/news_release/bls.ics",timeout=5)
        if r.status_code==200 and "BEGIN:VEVENT" in r.text:ical=r.text
    except Exception:pass
    events,ok=official(now,ical)
    if ok:
        CAL.update(at=now,events=events,source="BLS + Fed • qisman zaxira • "+("BLS onlayn" if ical else "31.01.27 gacha"))
    print("SX calendar BLS + Fed",ok,bool(ical),flush=True)
def gate(t):
    if not CAL.get("at") or abs(CAL["at"]-t)>3600 or week(CAL["at"])!=week(t):return "Kalendar tasdiqlanmadi"
    return next((name for ts,name in CAL["events"] if abs(ts-t)<=1800),"")
def news():
    now=int(time.time())
    if gate(now)=="Kalendar tasdiqlanmadi":return "Kalendar tasdiqlanmadi. Yangi entry vaqtincha yopiq."
    return CAL["source"]+" • ±30 daqiqa\n"+("\n".join(stamp(t)+" "+name for t,name in CAL["events"] if now-1800<=t<=now+31*86400) or "Jadvalda yaqin tadbir yo‘q.")
def correlation(a,b,yield_change=False):
    shared=sorted(set(a)&set(b))[-61:]
    if len(shared)<21 or shared[-1]<max(a)-5*86400:return "yetarli mos tarix yo‘q"
    x=[a[t]/a[u]-1 for u,t in zip(shared,shared[1:])]
    y=[b[t]-b[u] if yield_change else b[t]/b[u]-1 for u,t in zip(shared,shared[1:])]
    if not statistics.pstdev(x) or not statistics.pstdev(y):return "o‘zgarish yo‘q"
    return f'{statistics.correlation(x,y):+.2f} • n={len(x)} • {stamp(shared[-1])[:5]}'
CORR={}
async def correlations(client,s):
    import xau_dynamic as x
    if time.time()-CORR.get("at",0)<1800:return CORR["text"]
    def index(rr):return {int(r[0]//86400)*86400:r[4] for r in rr}
    a=index(rows(s,"D1"))
    if not a:return "D1 hali mavjud emas"
    async def daily(sym):
        if sym=="XAGUSD":return index(s["feeds"]["D1"].get("peer",[]))
        if sym in ("DGS10","DGS2"):
            since=dt.date.today()-dt.timedelta(days=130)
            r=await client.get("https://fred.stlouisfed.org/graph/fredgraph.csv",params={"id":sym,"cosd":str(since)},timeout=6)
            r.raise_for_status()
            out={}
            for line in r.text.splitlines()[1:]:
                d,v=line.split(",")[:2]
                if v not in ("","."):out[int(dt.datetime.fromisoformat(d).replace(tzinfo=dt.timezone.utc).timestamp())]=float(v)
            return out
        if sym=="GC=F":
            r=await client.get("https://query1.finance.yahoo.com/v8/finance/chart/GC=F",params={"interval":"1d","range":"6mo"},timeout=6)
            r.raise_for_status();d=r.json()["chart"]["result"][0]
            return {(t//86400)*86400:c for t,c in zip(d["timestamp"],d["indicators"]["quote"][0]["close"]) if c and t//86400<time.time()//86400}
        return index(await x.bq(client,sym,"D1",int(time.time())))
    names=["XAGUSD","EURUSD","DXY","DGS10","DGS2","GC=F"]
    data=await asyncio.gather(*(daily(k) for k in names),return_exceptions=True)
    lines=["XAU • D1 Pearson • 20–60 davr","Narx qaytimi, DGS uchun daromadlilik farqi"]
    for k,b in zip(names,data):
        lines.append(k+" • "+(correlation(a,b,k.startswith("DGS")) if isinstance(b,dict) else "manba mavjud emas"))
    lines.append("Biquote • FRED • Yahoo Finance")
    result="\n".join(lines);CORR.update(at=time.time(),text=result)
    print("SX correlations",lines[2:-1],flush=True)
    return result

def test_strategy(s,key,f,cost):
    import analysis_terminal as terminal
    a=rows(s,f)
    b=s.get("feeds",{}).get(f,{}).get("peer",[])
    if len(a)<120:return "Kamida 120 sham kerak."
    if key=="smt" and len(b)<40:return "Kumush tarixi yetarli emas."
    result=[f'{key.upper()} {f} • zonaga qaytish sinovi • {len(a)} sham',f'Xarajat {cost:.2f} USD/oz • 4 qism • 72 sham','Har 3-sham • kelajak shamlari hisobga kirmaydi']
    mid=int(len(a)*.7)
    for name,start,end in (("Dastlabki 70%",60,mid),("Nazorat 30%",mid,len(a))):
        vals=[];pending=0;skip=start
        for i in range(start,end-1,3):
            if i<skip:continue
            obj=terminal.analyze(key,a[:i+1],f,[v for v in b if v[0]<=a[i][0]])
            if obj["signal"] not in ("BUY","SELL") or not obj["plan"]:continue
            q=obj["plan"];e=q["entry"];sl=q["sl"]
            p=make("TEST",f,obj["signal"],a[i][0],e,sl,[e+j*(e-sl) for j in range(1,5)],key)
            if not p:continue
            for j in range(i+1,min(i+73,end)):
                paper_step(p,a[j],1,cost);skip=j+1
                if p["status"] not in ("WAIT","OPEN"):break
            if "net" in p:vals.append(p["net"])
            else:pending+=1
        result.append(name+" • "+metrics(vals)+f" • natijasiz {pending}")
    result.append("Bu alohida strategiya sinovi. Jonli MTF filtrlarisiz.")
    return "\n".join(result)
def risk(args):
    example="/risk balans foiz entry sl kontrakt lot_qadami\nMasalan: /risk 1000 1 3600 3590 100 0.01"
    try:
        bal,pct,entry,sl,contract,step=map(float,args)
        if not all(0<n<1e10 for n in (bal,pct,entry,sl,contract,step)) or pct>100 or sl==entry:return example
        money=bal*pct/100;lots=math.floor(money/(abs(entry-sl)*contract*step))*step
        return f'Limit ${money:.2f} • {lots:.6f} lot\nSL bo‘yicha ${lots*contract*abs(entry-sl):.2f}. Spread, komissiya va sirpanishsiz. Broker kontraktini tekshiring.'
    except (ValueError,OverflowError,ZeroDivisionError):return example

def chart(s,f,p=None):
    from PIL import Image,ImageDraw,ImageFont
    d=rows(s,f)[-75:]
    if len(d)<15:return None
    img=Image.new("RGB",(1170,710),"#091524");g=ImageDraw.Draw(img,"RGBA")
    def put(x,y,txt,size=19,color="#e1ecff"):
        g.text((x,y),txt,font=ImageFont.load_default(size=size),fill=color)
    levels=s["levels"].get(f,{})
    vals=[v for r in d for v in r[2:4]]
    if p:vals.extend([p["entry"],p["sl"],*p["tp"]])
    for z in levels.values():vals.extend([z["lo"],z["hi"]])
    high=max(vals);low=min(vals);span=max(.01,high-low)
    def y(v):return 595-445*(v-low)/span
    def xx(i):return 40+12*i
    put(28,20,"SIGNALX    /    XAUUSD     "+f,31)
    put(680,28,stamp(d[-1][0])+"  Tashkent | "+s["feeds"][f]["source"],20)
    put(28,70,"CLOSE %.2f     |     "%d[-1][4]+s["trends"].get(f,"WAIT"),19,"#f5c865")
    for j in range(7):
        v=low+j*span/6;g.line((23,y(v),945,y(v)),fill="#23354a");put(956,y(v)-9,f"{v:.2f}",15)
    for k,z in levels.items():
        color="#27dbad" if k=="BUY" else "#ff647f"
        g.rectangle((24,y(z["hi"]),943,y(z["lo"])),fill=color+"35",outline=color)
        put(28 if k=="BUY" else 485,644,f'{k} {z["lo"]:.2f} - {z["hi"]:.2f}',19,color)
    # Swing anchors and structural breaks use only confirmed two-sided pivots.
    bias=0
    swings={2:[],3:[]}
    for col,sgn in ((2,1),(3,-1)):
        piv=[i for i in range(2,len(d)-2) if all((d[i][col]-d[i+k][col])*sgn>0 for k in (-2,-1,1,2))]
        swings[col]=piv
        if len(piv)>=2:
            i,j=piv[-2:]
            g.line((xx(i),y(d[i][col]),xx(j),y(d[j][col])),fill="#bb9aff",width=2)
    for i in range(5,len(d)):
        for col,sgn in ((2,1),(3,-1)):
            hist=[j for j in swings[col] if j+2<i]
            if not hist:continue
            j=hist[-1];v=d[j][col]
            if (d[i][4]-v)*sgn>0 and all((d[k][4]-v)*sgn<=0 for k in range(j+1,i)):
                if i>len(d)-35:
                    g.line((xx(j),y(v),xx(i),y(v)),fill="#90c9fa",width=2)
                    put(xx(i)-25,y(v)-20,"CHoCH" if bias==-sgn else "BOS",13,"#90c9fa")
                bias=sgn
    top=max(r[2] for r in d);bottom=min(r[3] for r in d)
    for v,tag in [(top,"BSL"),(bottom,"SSL")]:
        put(30,y(v)-18,tag,14,"#d8c092")
    for ratio in (.382,.5,.618):
        v=bottom+(top-bottom)*ratio
        g.line((635,y(v),938,y(v)),fill="#b99b58a0")

    for i,(_,o,h,l,c) in enumerate(d):
        col="#27dbad" if c>=o else "#ff647f";u=xx(i)
        g.line((u,y(h),u,y(l)),fill=col,width=2)
        g.rectangle((u-4,min(y(o),y(c)),u+4,max(y(o),y(c))+1),fill=col)
    for ratio in (.382,.5,.618):
        yy=y(bottom+(top-bottom)*ratio)
        g.rectangle((845,yy-16,939,yy),fill="#091524")
        put(850,yy-15,f"Fib {ratio:.3f}",13,"#e6bc68")
    for i in range(0,len(d),16):put(xx(i)-12,610,stamp(d[i][0]),14)
    if p:
        for name,v in [("SL",p["sl"]),("ENTRY",p["entry"])]+[(f"TP{i+1}",v) for i,v in enumerate(p["tp"])]:
            col="#ff647f" if name=="SL" else "#ffcf65"
            g.line((24,y(v),944,y(v)),fill=col,width=2);put(1024,y(v)-8,f"{name} {v:.2f}",14,col)
    put(28,677,"PAPER  /  "+(p["id"] if p else "CLOSED BARS"),15)
    out=io.BytesIO();img.save(out,"PNG");return out.getvalue()

async def photo(bot,client,cid,s,f,p=None):
    blob=await asyncio.to_thread(chart,s,f,p)
    if not blob:return False
    r=await client.post("https://api.telegram.org/bot"+bot.token+"/sendPhoto",data={"chat_id":str(cid),"caption":("🔷 PRO" if p and p["id"].startswith("PRO") else "🟡 XAU")+" • "+f+" • virtual"},files={"photo":("chart.png",blob,"image/png")},timeout=12)
    return r.status_code==200 and r.json().get("ok")

def trend_text(s):
    t=s["trends"]
    return "EMA20/50 • Global "+consensus(t,("D1","H4","H1"))+" • Lokal "+consensus(t,("M30","M15","M5"))+"\n"+"\n".join(f+" • "+t.get(f,"—") for f in ("MN1","W1","D1","H4","H1","M30","M15","M5","M1"))

async def explain(s,args,client):
    import app
    prompt=" ".join(args)[:450] or "Trend va yaqin zonalarni tushuntir"
    context=(stamp(s["at"])+" Toshkent\n"+trend_text(s)+"\n"+s["body"]+"\n"+liquidity(s)+"\n"+news())
    messages=[{"role":"system","content":"O‘zbek tilida faqat quyidagi XAU kuzatuvlari asosida 5 qisqa jumlada javob ber. Signal yaratma, kafolat bermagin, ma'lumot bo‘lmasa ayt. Sana va bozor holatini ko‘rsat. Faqat JSON qaytar: {\"reply\":\"matn\",\"items\":[]}. "+context},{"role":"user","content":prompt}]
    try:
        if app.AI_SETTINGS["free"]:
            answer=await asyncio.wait_for(app.shokhprint_explabs(client,messages),9)
            if answer:
                obj=json.loads(answer.strip().removeprefix('```json').strip('` \n'))
                if obj.get('reply'):return "AI sharhi • Experiential\n"+obj['reply'][:2500]
    except Exception:pass
    return "AI javob bermadi. Hisoblangan ko‘rsatkichlar\n"+context[:3000]

def cost_of(config):
    return sum(config.get("cost",[0,0,0]))
def cost_text(config):
    if "cost" not in config:return "Xarajatlar kiritilmagan • brutto. /cost spread komissiya sirpanish (USD/oz, to‘liq bitim)"
    return f'Xarajat {cost_of(config):.3f} USD/oz • yangi sinovlar uchun'
def stats(x,p):
    return "Virtual • har maqsadda teng ulush, TP1 dan keyin BE\n🟡 XAU\n"+summary(x)+"\n🔷 PRO\n"+summary(p)
def intro(p):
    return f'#{p["id"]} • virtual • {p["session"]}\n{p["side"]} {p["frame"]} • {p["strategy"]}\nEntry {p["entry"]:.2f} • SL {p["sl"]:.2f}\n'+" • ".join(f"TP{i+1} {v:.2f}" for i,v in enumerate(p["tp"]))

async def handle(bot,client,cid,cmd,args,state,pro):
    s=BOARD.get("scan",{})
    config=state.setdefault("config",{})
    x=state.get("book",{});p=pro.get("book",{})
    if cmd=="/menu":return MENU
    if cmd in sx_links.CMDS:return await sx_links.handle(client,cid,cmd,args,state["_uid"],s,pro,state)
    if cmd=="/risk":return risk(args)
    if cmd=="/cost":
        try:
            vals=list(map(float,args))
            if len(vals)==3 and all(0<=v<=1000 for v in vals):config["cost"]=vals
            elif args:return "/cost spread komissiya sirpanish • USD/oz"
        except ValueError:return "/cost spread komissiya sirpanish • USD/oz"
        return cost_text(config)
    if cmd=="/stats":return stats(x,p)+"\n"+cost_text(config)
    if cmd=="/history":return history((x,p))
    if cmd=="/entry":return "Virtual kuzatuv • mavjud rejalar\n"+history((x,p),True)+"\n"+(gate(time.time()) or CAL.get("source",""))
    if cmd=="/news":
        await calendar(client)
        extra=[]
        try:
            import xml.etree.ElementTree as ET
            rss=await client.get("https://news.google.com/rss/search",params={"q":"gold geopolitical tensions oil when:1d","hl":"en-US","gl":"US","ceid":"US:en"},timeout=5)
            rss.raise_for_status()
            for item in ET.fromstring(rss.content[:1000000]).findall("./channel/item")[:3]:
                extra.append((item.findtext("title") or "")[:165])
        except Exception:pass
        return news()+"\n\nGeosiyosat • Google News • faqat kuzatuv\n"+("\n".join(extra) or "Manba mavjud emas")
    if cmd=="/status":
        return "Webhook faol • Render Free\n"+("XAU "+("ON " if state.get("_xau_enabled") else "OFF ")+stamp(s["at"])+" • "+("bozor ochiq" if s["opened"] else "bozor yopiq")+"\n"+"\n".join(f+' '+v['source']+' '+stamp(v['end']) for f,v in s["feeds"].items()) if s else "Tahlil yuklanmoqda")+"\nPRO "+("yoqilgan" if pro.get("_enabled") else "o‘chiq")+"\n"+(gate(time.time()) or CAL.get("source","Kalendar faol"))
    if not s:return "Server uyg‘onmoqda. Tahlil uchun 1 daqiqadan so‘ng qayta so‘rang."
    head="🟡 XAU • "+stamp(s["at"])+" Toshkent"+(" • arxiv" if time.time()-s["at"]>180 or not s["active"] else "")+"\n"
    if cmd=="/trend":return head+trend_text(s)
    if cmd in ("/zones","/buy","/sell"):return head+zone_list(s,None if cmd=="/zones" else cmd[1:].upper(),state.get("dynamic",{}).get("watch"))
    if cmd=="/liquidity":return head+liquidity(s)
    if cmd=="/correlation":return head+await correlations(client,s)
    if cmd=="/ai":return head+await explain(s,args,client)
    if cmd=="/chart":
        f=args[0].upper() if args else "H1"
        if await photo(bot,client,cid,s,f):return ""
        return "Grafik tayyor emas. /chart H1"
    if cmd=="/backtest":
        import analysis_terminal as a
        k=args[0].lower() if args else "snr";f=args[1].upper() if len(args)>1 else "M15"
        if k not in a.NAMES or f not in s["feeds"]:return "/backtest snr M15 • "+", ".join(a.NAMES)
        return head+await asyncio.to_thread(test_strategy,s,k,f,cost_of(config))+"\n"+cost_text(config)
    return MENU

async def register_menu(bot):
    import app,psycopg
    labels={"master":"Umumiy tekshiruv","gpt":"OpenAI yoki Plus uchun so‘rov","tv":"TradingView ekrani","tv_setup":"Shaxsiy TV kanalini yangilash","tv_stop":"TV kanalini o‘chirish","pine":"Pine Script misoli","xau":"Dinamik XAUUSD","pro":"SignalX PRO","menu":"Barcha buyruqlar","trend":"Trendlar","zones":"Zonalar va ball","buy":"BUY zonalari","sell":"SELL zonalari","entry":"Virtual rejalar","chart":"Grafik","liquidity":"Likvidlik","news":"USD va geosiyosat","correlation":"Korrelyatsiya","stats":"Statistika","history":"Signal jurnali","backtest":"Tarixiy sinov","risk":"Lot hisoblash","cost":"Sinov xarajatlari","ai":"AI tahlili","status":"Holat","xau_on":"XAU yoqish","xau_stop":"XAU to‘xtatish","pro_on":"PRO yoqish","pro_stop":"PRO to‘xtatish","start":"Botni ochish","reset":"Suhbatni tozalash"}
    try:
        async with await psycopg.AsyncConnection.connect(app.db_url(),connect_timeout=8) as conn:
            users=await (await conn.execute("SELECT abs(recipient) FROM sx_xau_dec26 WHERE id IN (1,2) AND recipient IS NOT NULL")).fetchall()
        async with httpx.AsyncClient(timeout=10) as client:
            for (cid,) in users:
                try:
                    await bot.telegram(client,"setMyCommands",dict(scope=dict(type="chat",chat_id=cid),commands=[dict(command=k,description=v) for k,v in labels.items()]))
                    print("SX private menu ready",flush=True)
                except Exception as exc:print("SX menu",type(exc).__name__,flush=True)
    except Exception as exc:print("SX menus",type(exc).__name__,flush=True)
