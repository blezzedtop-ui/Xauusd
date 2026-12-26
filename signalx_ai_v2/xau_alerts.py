"""Dynamic XAU and separate SignalX PRO."""
import asyncio, datetime as dt, time
from zoneinfo import ZoneInfo
import xau_dynamic
import sx_research as sx
import sx_mobile as mobile

async def each_chat(fn,bot,client):
    shared={}
    for slot in (1,2):
        try:await fn(bot,client,slot,shared)
        except Exception as exc:
            print("Telegram delivery",fn.__name__,slot,type(exc).__name__,flush=True)

SECOND_HASH="3307feedc8e2887e307451a41b4de5f2d0689e46f48453ee88e226502074f642"
PAIR_HASH="41e35cb7814864b188bf4257df1dd100442f3dc86e1639b72b0d9bb24dc27206"
TABLE="CREATE TABLE IF NOT EXISTS sx_xau_dec26 (id int primary key, recipient bigint, state jsonb not null)"

async def verified(bot,client):
    me=await bot.telegram(client,"getMe",{})
    return me.get("username","").lower()=="iajavob_bot"

async def command(bot,update):
    import hashlib, hmac
    callback=update.get("callback_query")
    if callback:
        if not isinstance(callback,dict):return True
        parts=mobile.callback_args(callback)
        if not parts:return True
        msg=callback.get("message") or {}
        m={"chat":msg.get("chat"),"from":callback.get("from") or {}}
    else:
        m=update.get("message") or {}
        parts=str(m.get("text") or "").split()
    if not parts:return False
    cmd,_,mention=parts[0].lower().partition("@")
    if mention and mention!="iajavob_bot":return False
    if cmd=="/xau" and len(parts)>1 and parts[1].upper() in mobile.FRAMES:cmd="/zones"
    arg=parts[1] if len(parts)==2 else ""
    pairing=cmd in ("/start","/xau") and arg.startswith("xau_")
    if not pairing and cmd not in sx.CMDS and cmd not in ("/xau","/xau_on","/xau_stop","/pro","/pro_on","/pro_stop"):return False
    chat=m.get("chat") or {}
    cid=chat.get("id")
    if (chat.get("type")!="private" or type(cid)!=int or cid<=0 or
        m.get("from",{}).get("id")!=cid or m.get("from",{}).get("is_bot") or
        m.get("business_connection_id") or m.get("forward_origin")):return True
    digest=hashlib.sha256(arg[4:].encode()).hexdigest()
    invite=2 if hmac.compare_digest(digest,SECOND_HASH) else 1 if hmac.compare_digest(digest,PAIR_HASH) else 0
    valid=pairing and bool(invite)
    import httpx, psycopg
    from psycopg.types.json import Jsonb
    from app import db_url
    async with httpx.AsyncClient(timeout=12) as client:
        if not await verified(bot,client):return True
        async def explain():
            await bot.telegram(client,"sendMessage",{"chat_id":cid,"text":(
                "XAUUSD uchun bu chat ulanmagan yoki ulanish kodi yaroqsiz. "
                "ChatGPT bergan shaxsiy havolani ochib START ni bosing. "
                "Havola ishlamasa, /start xau_ bilan boshlanadigan to‘liq buyruqni shu yerga yuboring. "
                "So‘ng /xau ni bosing.")})
            print("XAU_ALERT private activation instructions sent",flush=True)
            return True
        if pairing and not valid:return await explain()
        async with await psycopg.AsyncConnection.connect(db_url(),connect_timeout=8) as conn:
            await conn.execute(TABLE)
            await conn.execute("INSERT INTO sx_xau_dec26 VALUES(1,NULL,'{}'),(2,NULL,'{}') ON CONFLICT DO NOTHING")
            rows=await (await conn.execute("SELECT id,recipient,state FROM sx_xau_dec26 WHERE id IN (1,2) ORDER BY id FOR UPDATE")).fetchall()
            linked=next((i for i,c,_ in rows if c and abs(c)==cid),None)
            if valid and linked and linked!=invite:
                await bot.telegram(client,"sendMessage",{"chat_id":cid,"text":"Bu hisob allaqachon ulangan. Havolani boshqa Telegram hisobingizdan oching."})
                return True
            slot=linked or (invite if valid else None)
            if not slot:return await explain()
            owner,state=next((c,d) for i,c,d in rows if i==slot)
            first_link=owner is None
            if owner is None and not valid:return await explain()
            if owner is not None and abs(owner)!=cid:
                if valid:
                    await bot.telegram(client,"sendMessage",{"chat_id":cid,"text":"Bu havola boshqa chatga bog‘langan. Asl chatdan foydalaning."})
                    print("XAU_ALERT link already bound",flush=True)
                    return True
                return await explain()
            if callback:
                try:await bot.telegram(client,"answerCallbackQuery",{"callback_query_id":callback["id"]})
                except Exception:pass
            if cmd in sx.CMDS:
                if state.get("last_tool")==update["update_id"]:return True
                row=await pro_row(conn,owner,slot)
                if not row or row[0]!=cid:return True
                pro=dict(row[2],_enabled=row[1])
                state["_xau_enabled"]=owner>0
                state["_uid"]=update["update_id"]
                # Free journal locks before remote calls and CPU-intensive reports.
                await conn.commit()
                try:
                    reply=await asyncio.wait_for(sx.handle(bot,client,cid,cmd,parts[1:],state,pro),20)
                except Exception as exc:
                    print("SX tool",cmd,type(exc).__name__,flush=True)
                    reply="So‘rovni yakunlab bo‘lmadi. /status orqali tekshiring."
                if reply:await mobile.send(bot,client,cid,reply,callback)
                from psycopg.types.json import Jsonb
                patch={"last_tool":update["update_id"]}
                if cmd=="/cost":patch["config"]=state["config"]
                await conn.execute("UPDATE sx_xau_dec26 SET state=state || %s WHERE id=%s AND abs(recipient)=%s",(Jsonb(patch),slot,cid))
                print("SX completed",cmd,flush=True)
                return True
            if cmd in ("/pro","/pro_on","/pro_stop"):
                await pro_command(conn,bot,client,cid,cmd,update["update_id"],owner,slot,callback)
                return True
            if update["update_id"]==state.get("cmd"):return True
            if cmd=="/xau_stop":
                owner=-cid
                state.pop("dynamic",None)
                reply="XAU xabarlari o‘chirildi. Qayta yoqish: /xau_on"
            else:
                if pairing or cmd=="/xau_on":owner=cid
                reply=xau_dynamic.view(state.get("dynamic",{}),owner==cid)
                if not xau_dynamic.LATEST:xau_dynamic.WAKE.set()
            if first_link and valid:
                owner=cid
                reply="✅ Telegram hisobi ulandi. /pro — SignalX PRO, /pro_stop — PRO xabarlarini to‘xtatish.\n"+reply
                print("XAU_ALERT pairing accepted slot",slot,flush=True)
            state["cmd"]=update["update_id"]
            await conn.execute("UPDATE sx_xau_dec26 SET recipient=%s,state=%s WHERE id=%s",(owner,Jsonb(state),slot))
            result=mobile.summary(sx.BOARD.get("scan",{}),owner==cid)
            result.text=reply
            await mobile.send(bot,client,cid,result,callback)
    print("XAU_ALERT private command completed",flush=True)
    return True

async def run(bot):
    import httpx, psycopg
    from app import db_url
    if not bot.enabled:return
    while True:
        try:
            async with httpx.AsyncClient(timeout=12) as client:
                if not await verified(bot,client):
                    print("XAU_ALERT wrong bot, disabled",flush=True)
                    return
            async with await psycopg.AsyncConnection.connect(db_url(),connect_timeout=8) as conn:
                await conn.execute(TABLE)
            print("XAU_ALERT iajavob_bot verified, storage ready",flush=True)
            await asyncio.gather(xau_dynamic.worker(bot),pro_loop(bot),sx.register_menu(bot))
            return
        except Exception as exc:
            print("XAU_ALERT initialization:",type(exc).__name__,flush=True)
            await asyncio.sleep(60)

# PRO is independent of the dated plan. Only the paired chat identity is shared.
PRO="🔷 SIGNALX PRO • XAU/USD"
SYMBOL="XAU/USD"
PRO_TABLE="""CREATE TABLE IF NOT EXISTS sx_pro_notify
(id int primary key, recipient bigint not null, enabled boolean not null, data jsonb not null)"""
def localstamp(t):
    return dt.datetime.fromtimestamp(t,ZoneInfo("Asia/Tashkent")).strftime("%d.%m %H:%M")

async def pro_row(conn,owner,slot):
    await conn.execute(PRO_TABLE)
    if owner:
        await conn.execute("INSERT INTO sx_pro_notify VALUES(%s,%s,%s,'{}') ON CONFLICT DO NOTHING",(slot,abs(owner),True))
    return await (await conn.execute("SELECT recipient,enabled,data FROM sx_pro_notify WHERE id=%s FOR UPDATE",(slot,))).fetchone()

async def pro_command(conn,bot,client,cid,cmd,uid,owner,slot,callback=None):
    from psycopg.types.json import Jsonb
    row=await pro_row(conn,owner,slot)
    if not row or row[0]!=cid:return
    _,enabled,data=row
    if data.get("cmd")==uid:return
    if cmd!="/pro":
        enabled=cmd=="/pro_on"
        if enabled:data.pop("seen",None)
    data["cmd"]=uid
    await conn.execute("UPDATE sx_pro_notify SET enabled=%s,data=%s WHERE id=%s",(enabled,Jsonb(data),slot))
    await mobile.send(bot,client,cid,mobile.pro_panel(data,enabled),callback)
    print("SXPRO private command sent",flush=True)

def plan_text(plan):
    return " • ".join(f"{name} {plan[key]:.2f}" for key,name in
        (("entry","Entry"),("sl","SL"),("tp1","TP1"),("tp2","TP2")) if isinstance(plan.get(key),(float,int)))

def render_zone(result,close,fresh):
    z=result.get("zone")
    if not z:return None
    frame=result["frame"]
    signal=fresh and result["signal"] in ("BUY","SELL")
    title="✅ SIGNAL" if signal else "👁 ZONA"
    prices=f'{z["low"]:.2f}–{z["high"]:.2f}'
    line=f'{frame} • {title} {z["side"]} {prices}\n{z["label"]} • {localstamp(close)}'
    if signal:line+="\nSham zonadan qaytib yopildi\n"+plan_text(result["plan"])+" (1.5R / 2.5R)"
    return line, f'{z["side"]}:{prices}',signal

async def pro_scan(client):
    import app, analysis_terminal as terminal
    now=int(time.time())
    active=app.gold_session_open(now)
    if not app.analysis_enabled(SYMBOL):return ["Tahlil o‘chirilgan."],{}
    frames=("M5","M15","M30","H1","H4","D1","M1")
    if app.BOT_ONLY:
        try:
            rows=await app.twelve_candles(client,SYMBOL)
            app.BASE_CACHE[SYMBOL]=(now//300,rows)
        except Exception as e:print("SXPRO M5",type(e).__name__,flush=True)
        for frame in ("H4","D1","M1"):
            src=app.display_source(SYMBOL,frame)
            if len(src.get("bars",[]))>=400 and (not active or now-src["close"]<app.TIMEFRAMES[frame][1]):continue
            try:await app.native_bars(client,SYMBOL,frame,5000 if frame=="M1" else 400,priority=True)
            except Exception as e:print("SXPRO",frame,type(e).__name__,flush=True)
    snapshot=[];events={};missing=[];plans={}
    await sx.calendar(client)
    if not active:snapshot.append("Bozor yopiq • tarixiy zonalar, signal yo‘q.")
    for frame in frames:
        try:
            feed=app.display_source(SYMBOL,frame)
            close=feed.get("close",0)
            fresh=active and app.terminal_freshness(frame,feed)=="FRESH" and 0<=time.time()-close<app.TIMEFRAMES[frame][1]
            if len(feed.get("bars",[]))<40 or (active and not fresh):
                missing.append(frame);continue
            paired=await app.terminal_peer(frame,False)
            result=await asyncio.to_thread(terminal.analyze,"multi",feed["bars"],frame,paired)
            if not 0<=time.time()-close<300 or sx.gate(now) or sx.gate(close):
                result["signal"]="WAIT"
            item=render_zone(result,close,fresh)
            if not item:continue
            line,key,signal=item
            snapshot.append(line)
            if fresh:
                events[frame]=(key,line)
                if signal and time.time()-close<300:
                    q=result["plan"]
                    p=sx.make("PRO",frame,result["signal"],close,q["entry"],q["sl"],[q["tp1"],q["tp2"]],"+".join(result["zone"].get("sources",["multi"])),math.ceil(time.time()/300)*300)
                    if p:
                        plans[frame+"!"]=p
                        line+=" #"+p["id"]
                        events[frame]=(key,line)
                        events[frame+"!"]=(str(close),line)
        except Exception as exc:
            missing.append(frame)
            print("SXPRO calc",frame,type(exc).__name__,flush=True)
    if active:
        for name,group in app.STATES[SYMBOL].get("strategy_signal_history",{}).items():
            for frame,history in group.items():
                for s in history[-6:]:
                    close=s.get("candle_close") or 0
                    if not 0<=time.time()-close<300 or sx.gate(now) or sx.gate(close):continue
                    line=f'✅ SIGNAL • {name.upper()} {frame} {s["side"]} • {localstamp(close)}\n{s["signal_origin"]} {s["trade_scope"]}\n'+plan_text(s["levels"])
                    tag="engine:"+name+frame+s["trade_scope"]
                    lv=s["levels"]
                    p=sx.make("PRO",frame,s["side"],close,lv["entry"],lv["sl"],[lv["tp1"],lv["tp2"]],name+"-"+s["trade_scope"],math.ceil(time.time()/300)*300)
                    if p:
                        plans[tag]=p
                        line+=" #"+p["id"]
                    events[tag]=(s["id"],line)
                    snapshot.append(line)
    if not events and active and not snapshot:snapshot.append("Hozircha tasdiqlangan signal yoki umumiy zona yo‘q.")
    if missing:snapshot.append("Ma’lumot yetarli emas: "+", ".join(missing))
    if sx.gate(now):snapshot.append("Entry pauzada • "+sx.gate(now))
    return snapshot,events,plans,app.display_source(SYMBOL,"M5").get("bars",[])

def pro_changes(data,events):
    seen=data.setdefault("seen",{})
    notes=[]
    for key,(identity,line) in events.items():
        if seen.get(key)!=identity and line not in notes:notes.append(line)
        seen[key]=identity
    return notes

async def pro_one(bot,client,slot,shared):
    import app, psycopg
    from psycopg.types.json import Jsonb
    async def db():return await psycopg.AsyncConnection.connect(app.db_url(),connect_timeout=8)
    async with await db() as conn:
        await conn.execute(TABLE)
        auth=await (await conn.execute("SELECT recipient,state FROM sx_xau_dec26 WHERE id=%s",(slot,))).fetchone()
        if not auth or not auth[0]:
            if slot==1:print("SXPRO awaiting linked chat",flush=True)
            return
        cid,enabled,data=await pro_row(conn,auth[0],slot)
        if cid!=abs(auth[0]):
            print("SXPRO recipient mismatch",flush=True)
            return
        if not enabled and not data:
            await conn.execute("UPDATE sx_pro_notify SET enabled=true WHERE id=%s",(slot,))
        elif not enabled:
            print("SXPRO paused by command",flush=True)
            return
        print("SXPRO verified subscription",flush=True)
        if not app.gold_session_open(time.time()) and data.get("closed") and not any("Ma’lumot yetarli emas" in s for s in data.get("snapshot",[])) and time.time()-data.get("at",0)<3600:return
    if "scan" not in shared:shared["scan"]=await pro_scan(client)
    snapshot,events,plans,bars=shared["scan"]
    print("SXPRO calculated",len(snapshot),len(events),flush=True)
    async with await db() as conn:
        row=await pro_row(conn,None,slot)
        if not row or row[0]!=cid or not row[1]:return
        data=row[2]
        book=data.setdefault("book",{})
        results=sx.settle(book,bars)
        fresh=[v for k,v in plans.items() if data.get("seen",{}).get(k)!=events[k][0]]
        added=sx.record(book,fresh,sx.cost_of(auth[1].get("config",{})))
        notes=results+pro_changes(data,events)
        data.update(snapshot=snapshot,at=int(time.time()),closed=not app.gold_session_open(time.time()))
        if not data.get("started"):
            notes=["PRO xabarlari ulandi • /pro • /pro_stop"]+snapshot
            data["started"]=True
        if notes:
            msg=PRO+"\nToshkent • "+localstamp(data["at"])+"\n\n"+"\n\n".join(notes)
            await bot.telegram(client,"sendMessage",{"chat_id":cid,"text":msg[:4000]})
        await conn.execute("UPDATE sx_pro_notify SET data=%s WHERE id=%s",(Jsonb(data),slot))
        print("SXPRO scan complete",len(events),"events",len(notes),"sent",flush=True)

    for plan in added:
        try:await sx.photo(bot,client,cid,sx.BOARD.get("scan",{}),plan["frame"],plan)
        except Exception as e:print("SX PRO chart",type(e).__name__,flush=True)

async def pro_loop(bot):
    import httpx
    async with httpx.AsyncClient(timeout=15) as client:
        while True:
            try:await each_chat(pro_one,bot,client)
            except Exception as e:print("SXPRO error",type(e).__name__,flush=True)
            await asyncio.sleep(300-(time.time()-14)%300)
