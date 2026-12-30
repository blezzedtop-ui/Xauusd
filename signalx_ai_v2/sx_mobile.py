"""Private Telegram navigation and read-only per-timeframe research views."""
import asyncio
import io
import math
import time
from dataclasses import dataclass
from zoneinfo import ZoneInfo
from datetime import datetime

FRAMES=("MN1","W1","D1","H4","H1","M30","M15","M5","M1")
NAMES={"snr":"SNR / Support–Resistance","ict":"ICT","smc":"SMC / Order Block",
       "fibonacci":"Fibonacci","trendline":"Trendline","classic":"Classic",
       "technical":"Technical (indikatorlar)","price_action":"Price Action",
       "supply_demand":"Supply & Demand","smt":"SMT (XAU–XAG)","multi":"Multi-Strategy"}
SHORT={"snr":"SNR / S&R","ict":"ICT","smc":"SMC / OB","fibonacci":"Fibonacci",
       "trendline":"Trendline","classic":"Classic","technical":"Technical",
       "price_action":"Price Action","supply_demand":"Supply / Demand","smt":"SMT","multi":"Multi"}
CMDS={"/trendline","/strategies","/strategy","/pro_details","/gpt_copy"}
RESEARCH={}
TZ=ZoneInfo("Asia/Tashkent")

def stamp(t):
    return datetime.fromtimestamp(t,TZ).strftime("%d.%m %H:%M") if t else "—"

def button(label,cmd):
    return {"text":label,"callback_data":"sx:"+cmd}

def rows_of(items,n):
    return [items[i:i+n] for i in range(0,len(items),n)]

def keyrows(*rows):
    return {"inline_keyboard":list(rows)}

def nav():
    return [button("🏠 XAU","/xau"),button("◀ Menyu","/menu")]

def frame_buttons(cmd,k=None):
    return rows_of([button(f,cmd+" "+f+(" "+k if k else "")) for f in FRAMES],3)

def strategy_buttons(f,cmd="/strategy"):
    return rows_of([button(SHORT[k],cmd+" "+f+" "+k) for k in NAMES],2)

@dataclass
class Panel:
    text:str
    keyboard:dict

def panel(text,rows):
    return Panel(text,{"inline_keyboard":rows})

def menu():
    return panel("SIGNALX • Bosh menyu\n\nXAUUSD tahlili, grafiklar va strategiyalar.\nKerakli bo‘limni tanlang.",[
        [button("🟡 XAUUSD","/xau"),button("🔷 PRO","/pro")],
        [button("📊 Grafik","/chart"),button("📚 Strategiyalar","/strategies")],
        [button("🟢 BUY","/buy"),button("🔴 SELL","/sell")],
        [button("📐 Trendline · barcha TF","/trendline")],
        [button("📈 Trend","/trend"),button("🎯 Rejalar","/entry")],
        [button("🔶 MASTER","/master"),button("GPT","/gpt")],
        [button("📺 TradingView","/tv"),button("📰 Yangilik","/news")],
        [button("📋 Statistika","/stats"),button("⚙ Holat","/status")]
    ])

def market(s,f=None):
    if not s:return "Ma’lumot yuklanmoqda"
    if not s.get("opened"):return "🔒 Bozor yopiq • tarixiy ma’lumot"
    if time.time()-s.get("at",0)>180 or (f and not s.get("feeds",{}).get(f,{}).get("live")):return "⏳ Ma’lumot eskirgan"
    if not s.get("active"):return "⏳ Tasdiq kutilmoqda"
    return "🟢 Bozor ochiq • yopilgan sham"

def feed_label(s,f):
    feed=s.get("feeds",{}).get(f,{})
    if not feed.get("rows"):return "Ma’lumot yo‘q"
    return f'{feed["rows"][-1][4]:.2f} USD\n{stamp(feed.get("end"))} Toshkent · {feed.get("source","—")}'

def fmt(z):
    if not z:return "—"
    lo,hi=z.get("lo",z.get("low")),z.get("hi",z.get("high"))
    return ("★ " if z.get("strong") else "")+f"{lo:.2f} – {hi:.2f}"

def pair(zones):
    return "🟢 BUY  "+fmt(zones.get("BUY"))+"\n🔴 SELL "+fmt(zones.get("SELL"))

def summary(s,enabled=None):
    import sx_research as sx
    t=s.get("trends",{})
    f=next((f for f in ("M5","M1","H1","D1") if s.get("feeds",{}).get(f,{}).get("rows")),None)
    lines=["🟡 XAUUSD",market(s)]
    if f:lines.extend(["",feed_label(s,f)])
    if t:lines.extend(["", "Katta TF  "+sx.consensus(t,("D1","H4","H1")), "Kichik TF  "+sx.consensus(t,("M30","M15","M5"))])
    if s.get("levels",{}).get("H4"):
        lines.extend(["","H4 · asosiy zonalar",pair(s["levels"]["H4"])])
    if enabled is not None:lines.extend(["","XAU xabarlari  "+("ON" if enabled else "OFF")])
    lines.extend(["","Timeframe tanlang ↓"])
    return panel("\n".join(lines),frame_buttons("/zones")+[
        [button("📊 Grafik","/chart"),button("📚 Strategiyalar","/strategies")],
        [button("🟢 BUY","/buy"),button("🔴 SELL","/sell")],
        [button("🔷 PRO","/pro"),button("◀ Menyu","/menu")]])

def zones_panel(s,f=None,side=None):
    if f:
        levels=s.get("levels",{}).get(f,{})
        t=s.get("trends",{}).get(f,"—")
        lines=[f"🟡 XAUUSD · {f}",market(s,f),"",feed_label(s,f),"Trend  "+t,""]
        for k in ("BUY","SELL"):
            if side and k!=side:continue
            z=levels.get(k)
            lines.append(("🟢 " if k=="BUY" else "🔴 ")+k+"  "+fmt(z))
            if z:lines.append("  "+" + ".join(SHORT.get(k,k) for k in z.get("src",[])))
        lines.extend(["","Zona • tasdiqlangan entry alohida.","★ bir necha usul mos kelgan"])
        return panel("\n".join(lines),[
            [button("📊 Grafik","/chart "+f),button("📚 Strategiyalar","/strategies "+f)],
            *frame_buttons("/zones"),nav()])
    if side:
        lines=[("🟢 BUY" if side=="BUY" else "🔴 SELL")+" · XAUUSD",market(s),""]
        lines.extend(f+"   "+fmt(s.get("levels",{}).get(f,{}).get(side)) for f in FRAMES)
        lines.extend(["","★ bir necha usul mos kelgan","— mos zona yo‘q yoki ma’lumot yetarli emas"])
        return panel("\n".join(lines),frame_buttons("/"+side.lower())+[nav()])
    return summary(s)

def selected(zones,terminal):
    return {side:max(zz,key=terminal.rank) for side in ("BUY","SELL")
            if (zz:=[z for z in zones if z["side"]==side])}

def research(s,f,k):
    import analysis_terminal as a
    feed=s.get("feeds",{}).get(f,{})
    data=feed.get("rows",[])
    if not data:return {},{},"NO_HISTORY"
    # Cache only the current calculation snapshot; never share zones from other frames.
    token=(s.get("at"),id(s))
    if RESEARCH.get("token")!=token:
        RESEARCH.clear();RESEARCH["token"]=token
    key=(f,k)
    if key in RESEARCH:return RESEARCH[key]
    try:
        if k=="multi":
            all_zones={};atr=0
            for name in a.FAMILY:
                z,m,status=research(s,f,name)
                if status=="OK":all_zones[name]=RESEARCH.get(("raw",f,name),[])
                atr=m.get("atr") or atr
            zz=a.confluence(all_zones,atr,data[-1][4]) if atr else []
            m={"atr":atr};status="OK" if atr else "NO_HISTORY"
        else:zz,m,status=a.zones_for(k,data,f,feed.get("peer",[]))
        RESEARCH[("raw",f,k)]=zz
        result=(selected(zz,a),m,status)
    except Exception as e:
        print("SX mobile strategy",f,k,type(e).__name__,flush=True)
        result=({},{},"ERROR")
    RESEARCH[key]=result
    return result

def status_text(status):
    if status=="OK":return "Mos zona topilmadi"
    if "XAG" in status:return "XAG/USD mos yopilgan shamlar yetarli emas"
    if status=="ERROR":return "Hisoblash vaqtincha ishlamadi"
    if status=="FLAT_MARKET":return "ATR hisoblanmadi"
    return "Shamlar yetarli emas"

def strategy_list(s,f=None):
    if not f:
        return panel("📚 Strategiyalar\n\nHar bir timeframe uchun 11 usul.\nAvval timeframe tanlang.",frame_buttons("/strategies")+[nav()])
    return panel(f"📚 XAUUSD · {f}\n{market(s,f)}\n\n{feed_label(s,f)}\n\nStrategiyani tanlang. Har birida BUY va SELL zonalari hamda grafik bor.\nBu mustaqil tadqiqot; avtomatik signallar o‘zgarmaydi.",
                 strategy_buttons(f)+frame_buttons("/strategies")+[nav()])

def trend_views(s,f):
    rows=s.get("feeds",{}).get(f,{}).get("rows",[])[-400:]
    def best(d,w,side):
        n=len(d)
        if n<40:return None
        atr=sum(max(r[2],prev[4])-min(r[3],prev[4]) for prev,r in zip(d[-15:-1],d[-14:]))/14
        if atr<=0:return None
        field=3 if side==1 else 2
        pts=[(i,r[field]) for i,r in enumerate(d) if w<=i<n-w and
             all(side*(d[j][field]-r[field])>0 for j in range(i-w,i+w+1) if i!=j)]
        tol=.22*atr
        picked=None
        for idx,(a,v) in enumerate(pts[:-2]):
            for b,u in pts[idx+1:-1]:
                if b-a<4 or side*(u-v)<.25*atr:continue
                slope=(u-v)/(b-a)
                end=v+slope*(n-1-a)
                if end<=0 or side*(d[-1][4]-end)<0:continue
                hits=[a,b]
                for j,p in pts[idx+1:]:
                    if j-hits[-1]>=4 and abs(p-v-slope*(j-a))<=tol:hits.append(j)
                if len(hits)<3 or hits[-1]-a<min(n//3,8*w):continue
                if any(side*(d[j][4]-v-slope*(j-a)) < -tol for j in range(a+1,n)):continue
                rank=(len(hits),hits[-1]-a,hits[-1],-abs(end-d[-1][4]))
                if not picked or rank>picked[0]:picked=(rank,a,v,end,hits)
        return picked
    for title,size,w in (("Lokal",120,2),("Global",400,5)):
        d=rows[-size:]
        yield title,d,[best(d,w,1),best(d,w,-1)]

def line_label(line):
    return f"{line[3]:.2f} ({len(line[4])}x)" if line else "—"

def lines_panel(s,frames):
    out=["📐 XAUUSD · Trendline",market(s),"Tayanch / Qarshilik · (tegishlar)","— tasdiqlangan chiziq yo‘q"]
    for f in frames:
        feed=s.get("feeds",{}).get(f,{})
        out.extend(["",f+" · "+feed_label(s,f)])
        if not feed.get("rows"):continue
        if s.get("opened") and not feed.get("live"):out.append("⏳ Tarixiy ma’lumot")
        for name,d,pair_lines in trend_views(s,f):
            out.append(f"{name} {len(d)} · "+" / ".join(map(line_label,pair_lines)))
    keys=frame_buttons("/chart","trendline")
    if len(frames)==1:
        keys.insert(0,[button("📊 "+frames[0]+" grafigi","/chart "+frames[0]+" trendline")])
        keys.insert(1,[button("Barcha timeframe","/trendline")])
    return panel("\n".join(out+["","Grafik uchun timeframe tanlang."]),keys+[nav()])

def lines_image(s,f):
    from PIL import Image,ImageDraw,ImageFont
    feed=s.get("feeds",{}).get(f,{})
    if len(feed.get("rows",[]))<40:return None
    im=Image.new("RGB",(1000,1440),"#0c1523")
    g=ImageDraw.Draw(im)
    def label(x,y,t,c="#eef4fd",size=28):
        g.text((x,y),t,font=ImageFont.load_default(size=size),fill=c)
    label(32,20,"XAUUSD   /   "+f+"    TRENDLINE",size=39)
    label(32,78,f'{feed["rows"][-1][4]:.2f} USD    |    '+stamp(feed.get("end") or feed["rows"][-1][0])+"   Toshkent","#b3c6dd")
    for m,(name,d,lines) in enumerate(trend_views(s,f)):
        top=135+630*m
        label(32,top,f"{name}   /   {len(d)} sham",size=34)
        lo=min(r[3] for r in d);hi=max(r[2] for r in d)
        pad=max(.01,(hi-lo)*.06);hi+=pad;lo-=pad
        step=798/len(d)
        def x(i):return 35+(i+.5)*step
        def y(v):return top+490-420*(v-lo)/(hi-lo)
        for j in range(6):
            v=lo+j*(hi-lo)/5
            g.line((35,y(v),835,y(v)),"#293a52")
            label(845,y(v)-13,f"{v:.2f}","#afc3da",24)
        for i,(_,o,h,l,c) in enumerate(d):
            col="#369d93" if c>=o else "#bf606e"
            g.line((x(i),y(h),x(i),y(l)),col)
            g.line((x(i),y(o),x(i),y(c)),col,max(1,int(step*.68)))
        for j,(line,col,title) in enumerate(zip(lines,("#54ffd0","#ffb25e"),("Tayanch","Qarshilik"))):
            label(32+470*j,top+555,title+"   "+(line_label(line) if line else "tasdiq yo'q"),col)
            if not line:continue
            _,a,v,end,hits=line
            g.line((x(a),y(v),x(len(d)-1),y(end)),col,4)
            for i in hits:
                yy=y(v+(end-v)*(i-a)/(len(d)-1-a))
                g.ellipse((x(i)-5,yy-5,x(i)+5,yy+5),fill=col,outline="#0c1523")
        for i,xx in ((0,35),(len(d)//2,340),(-1,660)):
            label(xx,top+500,datetime.fromtimestamp(d[i][0],TZ).strftime("%d.%m.%y %H:%M"),"#9bb0cb",21)
    label(32,1390,"Yopilgan shamlar   /   Kamida 3 tegish   /   Entry signali emas","#b3c6dd",24)
    out=io.BytesIO();im.save(out,"PNG");return out.getvalue()

def strategy(s,f,k):
    zones,meta,status=research(s,f,k)
    lines=[f"📚 {f} · {NAMES[k]}",market(s,f),"",feed_label(s,f),"",pair(zones)]
    if not zones:lines.append(status_text(status))
    for side in ("BUY","SELL"):
        z=zones.get(side)
        if z:
            lines.extend(["",side+" dalili",z["label"],f'Baholash {z["quality"]:.0f}/100 • ehtimollik emas'])
    if k=="technical" and meta.get("rsi") is not None:
        lines.extend(["",f'RSI {meta["rsi"]:.1f} · ADX {meta["adx"]:.1f}'])
    if k=="trendline":
        lines.append("\nTayanch / Qarshilik · (tegishlar)")
        for name,d,ls in trend_views(s,f):
            lines.append(f"{name} {len(d)} · "+" / ".join(map(line_label,ls)))
    lines.extend(["","Faqat yopilgan shamlar. Entry tasdig‘i alohida."])
    return panel("\n".join(lines),[
        *([[button("📐 Barcha timeframe","/trendline")]] if k=="trendline" else []),
        [button("📊 Shu strategiya grafigi","/chart "+f+" "+k)],
        [button("📚 "+f+" strategiyalari","/strategies "+f)],
        *frame_buttons("/strategy",k),nav()])

def chart_menu(f=None):
    if not f:return panel("📊 XAUUSD grafik\n\nTimeframe tanlang.",frame_buttons("/chart")+[nav()])
    return panel(f"📊 XAUUSD · {f}\n\nGrafik turini tanlang.",[
        [button("XAU umumiy grafik","/chart "+f+" overview")],
        *strategy_buttons(f,"/chart"),*frame_buttons("/chart"),nav()])

def chart_nav(f,k):
    return [
        [button("📚 Strategiya tanlash","/chart "+f+" choose"),button("📝 Tahlil","/zones "+f if k=="overview" else "/strategy "+f+" "+k)],
        *frame_buttons("/chart",k),nav()]

def chart_image(s,f,k="overview",p=None):
    from PIL import Image,ImageDraw,ImageFont
    feed=s.get("feeds",{}).get(f,{})
    if k=="trendline" and not p:return lines_image(s,f)
    history=feed.get("rows",[]);d=history[-55:]
    if len(d)<15:return None
    if k=="overview":
        zones={} if p and p["id"].startswith("PRO") else s.get("levels",{}).get(f,{});meta={};status="OK"
    else:zones,meta,status=research(s,f,k)
    values=[x for r in d for x in r[2:4]]
    for z in zones.values():values.extend([z.get("lo",z.get("low")),z.get("hi",z.get("high"))])
    if p:values.extend([p["entry"],p["sl"],*p["tp"]])
    fib=meta.get("fibonacci",{})
    fib_levels=[(r,float(fib["fib_"+r])) for r in ("0.382","0.5","0.618","0.65") if "fib_"+r in fib]
    values.extend(v for _,v in fib_levels)
    trendline=meta.get("line")
    if trendline and trendline["end"]>trendline["start"]:
        t0=max(d[0][0],trendline["start"]);t1=trendline["end"]
        v0=trendline["price"]+(trendline["price2"]-trendline["price"])*(t0-trendline["start"])/(t1-trendline["start"])
        values.extend([v0,trendline["price2"]])
    else:trendline=None
    low,high=min(values),max(values);pad=max((high-low)*.06,.01);low-=pad;high+=pad
    W,H=850,1050
    im=Image.new("RGB",(W,H),"#101925");g=ImageDraw.Draw(im,"RGBA")
    fonts={}
    def put(x,y,text,size=25,color="#e9edf5"):
        font=fonts.setdefault(size,ImageFont.load_default(size=size))
        g.text((x,y),str(text).replace("–","-").replace("—","-").replace("→","to").replace("★","*"),font=font,fill=color)
    x0,x1,y0,y1=36,665,200,792
    def y(v):return y1-(v-low)/(high-low)*(y1-y0)
    step=(x1-x0)/len(d)
    def x(i):return x0+(i+.5)*step
    def xi(t):return min(range(len(d)),key=lambda i:abs(d[i][0]-t))
    put(35,20,"XAUUSD   "+f,48)
    put(36,86,("PRO PAPER PLAN" if p and p["id"].startswith("PRO") else "XAU OVERVIEW" if k=="overview" else NAMES[k].replace("–","-")),29,"#f6c76a")
    put(36,130,f'{d[-1][4]:.2f} USD  |  {stamp(feed.get("end") or d[-1][0])}',27)
    put(36,164,feed.get("source","—")+"  /  CLOSED BARS",22,"#a1b0c5")
    for j in range(6):
        v=low+(high-low)*j/5
        g.line((x0,y(v),x1,y(v)),fill="#354458",width=1)
        put(x1+9,y(v)-12,f"{v:.2f}",24,"#a1b0c5")
    for side,z in zones.items():
        col="#31d6a1" if side=="BUY" else "#ff7187";lo=z.get("lo",z.get("low"));hi=z.get("hi",z.get("high"))
        g.rectangle((x0,y(hi),x1,y(lo)),fill=col+"42",outline=col,width=2)
        if k!="overview" and d[0][0]<=z.get("time",0)<=d[-1][0]:
            pos=x(xi(z["time"]));g.line((pos,y(hi),pos,y(lo)),fill=col,width=5)
    for i,r in enumerate(d):
        _,o,h,l,c=r;col="#31d6a1" if c>=o else "#ff7187"
        g.line((x(i),y(h),x(i),y(l)),fill=col,width=2)
        g.rectangle((x(i)-step*.32,min(y(o),y(c)),x(i)+step*.32,max(y(o),y(c))+1),fill=col)
    last_y=y(d[-1][4]);g.line((x0,last_y,x1,last_y),fill="#ffd275",width=1)
    prev=None;offset=0
    for ratio,v in fib_levels:
        g.line((x0,y(v),x1,y(v)),fill="#ffd275",width=2)
        offset=offset+130 if prev is not None and abs(y(v)-prev)<24 else 0
        put(x0+3+offset,y(v)-23,"Fib "+ratio,20,"#ffd275");prev=y(v)
    if trendline:g.line((x(xi(t0)),y(v0),x(xi(t1)),y(trendline["price2"])),fill="#cfadff",width=4)
    if k=="technical":
        import analysis_terminal as a
        for n,col in ((20,"#6ac8ff"),(50,"#ffc467")):
            series=[a.core.technical_ema([r[4] for r in history[:i+1]],n) for i in range(len(history)-len(d),len(history))]
            points=[(x(i),y(v)) for i,v in enumerate(series) if v is not None and low<=v<=high]
            if len(points)>=2:g.line(points,fill=col,width=3)
        put(40,811,"EMA20 (blue)   EMA50 (gold)",22,"#a1b0c5")
    else:
        put(36,807,stamp(d[0][0])+"     →     "+stamp(d[-1][0]),22,"#a1b0c5")
    for i,side in enumerate(("BUY","SELL")):
        col="#31d6a1" if side=="BUY" else "#ff7187"
        put(36,854+i*56,side+"  "+fmt(zones.get(side)).replace("★ ",""),32,col)
    if p:
        for label,v in [("SL",p["sl"]),("ENTRY",p["entry"])]+[(f"TP{i+1}",v) for i,v in enumerate(p["tp"])]:
            g.line((x0,y(v),x1,y(v)),fill="#ffd275",width=2);put(x0+5,y(v)-21,label,19,"#ffd275")
    put(36,991,"HISTORICAL / RESEARCH" if not s.get("active") or not feed.get("live") else "CLOSED CANDLE RESEARCH",24,"#a1b0c5")
    out=io.BytesIO();im.save(out,"PNG");return out.getvalue()

async def send(bot,client,cid,result,callback=None):
    if not result:return
    if isinstance(result,Panel):
        payload={"chat_id":cid,"text":result.text[:3990],"reply_markup":result.keyboard}
        msg=callback.get("message",{}) if callback else {}
        if msg.get("text") and type(msg.get("message_id"))==int and not result.text.startswith("GPT uchun nusxa"):
            try:
                await bot.telegram(client,"editMessageText",{**payload,"message_id":msg["message_id"]})
                return
            except Exception:pass
        await bot.telegram(client,"sendMessage",payload)
    else:
        await bot.telegram(client,"sendMessage",{"chat_id":cid,"text":result[:3990],"reply_markup":keyrows(nav())})

async def send_chart(bot,client,cid,s,f,k,p=None):
    blob=await asyncio.to_thread(chart_image,s,f,k,p)
    if not blob:return False
    import json
    title="🔷 PRO" if p and p["id"].startswith("PRO") else "🟡 XAU"
    cap=title+" · "+f+"\n"+("Umumiy grafik" if k=="overview" else NAMES[k])+"\n"+market(s,f)
    keyboard=chart_nav(f,k)
    if k=="trendline":keyboard.insert(0,[button("📐 Barcha timeframe","/trendline")])
    if p:
        cap+="\nEntry "+f'{p["entry"]:.2f}'+"\nSL "+f'{p["sl"]:.2f}'+"\n"+"\n".join(f"TP{i+1}  {v:.2f}" for i,v in enumerate(p["tp"]))+"\nVirtual reja"
        if p["id"].startswith("PRO"):keyboard=[[button("🔷 PRO","/pro"),button("◀ Menyu","/menu")]]
    r=await client.post("https://api.telegram.org/bot"+bot.token+"/sendPhoto",data={"chat_id":str(cid),"caption":cap,
        "reply_markup":json.dumps({"inline_keyboard":keyboard})},files={"photo":("chart.png",blob,"image/png")},timeout=12)
    return r.status_code==200 and r.json().get("ok")

def pro_panel(pro,enabled,p=None):
    if p is None:
        return panel("🔷 SIGNALX PRO\n\nBildirishnomalar  "+("ON" if enabled else "OFF")+"\nOxirgi hisob  "+stamp(pro.get("at"))+" Toshkent\n\nXAUUSD’dan alohida tahlil.",[
            [button("PRO zonalari / signallar","/pro_details 1")],nav()])
    records=pro.get("snapshot",[]);pages=[records[i:i+4] for i in range(0,len(records),4)] or [[]]
    p=min(max(1,p),len(pages))
    title="🔷 PRO · "+str(p)+"/"+str(len(pages))+"\n"+stamp(pro.get("at"))+" Toshkent"
    if not enabled or pro.get("closed") or time.time()-pro.get("at",0)>420:title+="\nArxiv • yangi signal emas"
    return panel(title+"\n\n"+"\n\n".join(pages[p-1] or ["Hisoblash kutilmoqda."]),[
        [button("◀","/pro_details "+str(max(1,p-1))),button("▶","/pro_details "+str(min(len(pages),p+1)))],
        [button("🔷 PRO","/pro"),button("◀ Menyu","/menu")]])

def callback_args(callback):
    # Only read-only screens; the buttons can never activate purchases or notifications.
    d=callback.get("data") or ""
    if not d.startswith("sx:") or len(d.encode())>64:return None
    parts=d[3:].split()
    if not parts:return None
    cmd=parts[0];a=parts[1:]
    if cmd=="/trendline":return parts if not a else None
    if cmd in {"/xau","/menu","/pro","/trend","/entry","/master","/gpt","/gpt_status","/gpt_copy","/tv","/news","/stats","/status"}:
        return parts if not a else None
    if cmd in {"/zones","/buy","/sell","/strategies"}:return parts if not a or (len(a)==1 and a[0] in FRAMES) else None
    if cmd=="/strategy":return parts if len(a)==2 and a[0] in FRAMES and a[1] in NAMES else None
    if cmd=="/chart":return parts if (not a or (len(a) in (1,2) and a[0] in FRAMES and (len(a)==1 or a[1] in NAMES or a[1] in ("overview","choose")))) else None
    if cmd=="/pro_details":return parts if len(a)==1 and a[0].isdigit() and len(a[0])<=3 else None

async def dispatch(bot,client,cid,cmd,args,s,pro,state):
    if cmd=="/trendline":
        f=args[0].upper() if args else ""
        return await asyncio.to_thread(lines_panel,s,[f] if f in FRAMES else FRAMES)
    if cmd=="/menu":return menu()
    if cmd=="/trend":
        return panel("📈 XAUUSD · EMA 20/50\n"+market(s)+"\n\n"+"\n".join(f+"   "+s.get("trends",{}).get(f,"—") for f in FRAMES),frame_buttons("/zones")+[nav()])
    if cmd=="/pro_details":
        return pro_panel(pro,pro.get("_enabled"),int(args[0]) if args and args[0].isdigit() and len(args[0])<=3 else 1)
    if cmd=="/chart":
        if not args:return chart_menu()
        f=args[0].upper();k=args[1].lower() if len(args)>1 else "overview"
        if f not in FRAMES or k not in (*NAMES,"overview","choose"):return chart_menu()
        if k=="choose":return chart_menu(f)
        if s and await send_chart(bot,client,cid,s,f,k):return ""
        return panel(f"📊 {f}\nGrafik uchun yopilgan shamlar yetarli emas.",chart_nav(f,k))
    if cmd=="/strategies":
        f=args[0].upper() if args else None
        return strategy_list(s,f if f in FRAMES else None)
    if cmd=="/strategy":
        f=args[0].upper() if args else ""
        k=args[1].lower() if len(args)>1 else ""
        if f not in FRAMES:return strategy_list(s)
        if k not in NAMES:return strategy_list(s,f)
        if not s:return panel("Ma’lumot yuklanmoqda. Qayta urinib ko‘ring.",[nav()])
        return await asyncio.to_thread(strategy,s,f,k)
    if cmd in ("/zones","/buy","/sell"):
        f=args[0].upper() if args else None
        return zones_panel(s,f if f in FRAMES else None,None if cmd=="/zones" else cmd[1:].upper())
    if cmd=="/gpt_copy":
        import sx_links
        return panel("GPT uchun nusxa\n\n"+sx_links.prompt(s,pro,"") if s else "Ma’lumot yuklanmoqda.",[nav()])
    return None
