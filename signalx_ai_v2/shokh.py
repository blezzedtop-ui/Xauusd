"""Standalone Shokh Ai UI sharing the host's authenticated free provider pool."""
import asyncio, base64, json, os, time, httpx
from starlette.responses import Response, HTMLResponse, JSONResponse as J
icon=base64.b64decode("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")
lock=asyncio.Lock()
last=0
from datetime import datetime,timezone
import re
locks={}
errors={}
cache={}
frames=('1min','5min','15min','30min','1h','4h','1day')
async def feed(tf):
    async with locks.setdefault(tf,asyncio.Lock()):
        now=time.monotonic()
        until,result=cache.get(tf,(0,None))
        if until>now:return result
        result={}
        code=0
        async with httpx.AsyncClient(timeout=7) as client:
            try:
                if tf=='gold':
                    r=await client.get('https://api.gold-api.com/price/XAU')
                    code=r.status_code;d=r.json()
                    price=float(d['price'])
                    if not 0<price<1e7:raise ValueError()
                    result=dict(price=price,stamp=d.get('updatedAt') or '',source='Gold API')
                else:
                    r=await client.get('https://api.twelvedata.com/time_series',params=dict(symbol='XAU/USD',interval=tf,timezone='UTC',outputsize=51,apikey=os.environ['TWELVE_DATA_API_KEY'].strip()))
                    code=r.status_code;payload=r.json()
                    if isinstance(payload.get('code'),int):code=payload['code']
                    bars=payload['values'][:51]
                    if len(bars)<3:raise ValueError()
                    rows=[]
                    for b in bars:
                        row={k:float(b[k]) for k in ('open','high','low','close')}
                        if not all(0<v<1e7 for v in row.values()):raise ValueError()
                        rows.append(dict(row,datetime=str(b['datetime'])))
                    result=dict(price=rows[0]['close'],stamp=rows[0]['datetime']+' UTC',source='Twelve Data',bars=rows)
            except Exception as exc:
                errors[tf]={401:'Kalit rad etildi',403:'Tarif ruxsat bermadi',429:'So‘rov limiti'}.get(code,'Javob olinmadi')
                print('SHOKH_FEED',tf,code,type(exc).__name__,flush=True)
            if result:
                errors.pop(tf,None)
                print('SHOKH_FEED',tf,code,len(result.get('bars',[])),result['price'],result['stamp'],flush=True)
        cache[tf]=(now+(60 if result else 25),result)
        return result

def eligible(a):
    return sorted((m for m in a.unique_free() if m.endswith(':free') and a.COOLDOWN.get(m,0)<=time.time() and 'decision' not in m.lower()),key=lambda m:('reason' in m.lower() or 'deepseek' in m.lower(),m))

async def pair(tf):
    td,gold=await asyncio.gather(feed(tf),feed('gold'))
    return dict(td or gold,td=td.get('price'),gold=gold.get('price'),goldTime=gold.get('stamp'),tdError=errors.get(tf),goldError=errors.get('gold'))

async def inspect_exp(a):
    await pair('15min')
    try:
        async with httpx.AsyncClient() as c:
            await a.refresh_catalog(c)
            q=await a.refresh_free_quota(c)
            print('SHOKH_EXP diagnostics',len(eligible(a)),bool(a.CATALOG['error']),q.get('available'),bool(q.get('remaining',0)>8300),a.AI_SETTINGS['free'],flush=True)
    except Exception as e:print('SHOKH_EXP',type(e).__name__,flush=True)

probe=None
async def handle(request):
    global probe
    import app as a
    p=a.pro_pilot
    path=request.url.path
    method=request.method
    if method=='GET':
        if path=='/shokh/gold':return J(await feed('gold'))
        if path in ('/shokh','/shokh/'):
            if probe is None and a.EXPLABS:probe=asyncio.create_task(inspect_exp(a))
            return HTMLResponse(page)
        if path=='/shokh/icon.png':return Response(icon,media_type='image/png')
        if path=='/shokh/app.webmanifest':
            return J(dict(name='Shokh Ai',short_name='Shokh Ai',start_url='/shokh/',scope='/shokh/',display='standalone',background_color='#060d1b',theme_color='#060d1b',icons=[dict(src='/shokh/icon.png',sizes='180x180',type='image/png')]),media_type='application/manifest+json')
    elif method!='POST' or request.headers.get('origin')!='https://'+request.headers.get('host','') or not request.headers.get('content-type','').startswith('application/json'):
        return J({},403)
    data={}
    if method=='POST':
        try:
            if not 0<int(request.headers.get('content-length','0'))<=40000:return J({},413)
            data=await request.json()
            if not isinstance(data,dict):return J({},400)
        except Exception:return J({},400)
        if path=='/shokh/login':
            try:return await a.login(a.LoginBody(**data))
            except a.HTTPException as e:return J(dict(detail=e.detail),e.status_code)
            except Exception:return J({},503)
    try:valid=await asyncio.to_thread(a.session_valid,request.cookies.get(a.SESSION_COOKIE,''))
    except Exception:return J({},503)
    if not valid:return J({},401)
    if method=='POST' and path=='/shokh/logout':return await a.logout(request)
    if method=='GET' and path=='/shokh/status':
        async with httpx.AsyncClient() as c:
            q=await a.refresh_free_quota(c) if a.EXPLABS else {}
        rows=p.quota_rows()
        choices=[dict(id=r['id'],label=r['label'],status=r['display_status'],enabled=r['enabled'] and a.AI_SETTINGS['free'],retry=r['retry_seconds'],group=p.usage_group(r['id'])) for r in p.providers() if r['configured']]
        return J(dict(exp=q if q.get('available') else None,expon=bool(a.EXPLABS and a.AI_SETTINGS['free']),rows=rows['rows'],day=rows['day'],choices=choices))
    if method=='GET' and path=='/shokh/feed':
        frame=request.query_params.get('tf')
        if frame not in frames:return J({},400)
        return J(await pair(frame))
    if method!='POST' or path!='/shokh/chat':return J({},404)
    global last
    if lock.locked() or time.monotonic()-last<3:return J(dict(detail='Biroz kutib qayta urinib ko‘ring.'),429)
    if not a.AI_SETTINGS['free']:return J(dict(detail='Bepul AI o‘chirilgan.'),503)
    text=data.get('text')
    if not isinstance(text,str) or not 0<len(text.strip())<=3500:return J({},400)
    async with lock,httpx.AsyncClient(timeout=14) as c:
        last=time.monotonic()
        msgs=[dict(role='system',content='Siz Shokh Ai yordamchisisiz. O‘zbekcha javob bering. Real vaqt ma’lumoti berilmasa narx, signal va test natijalarini o‘ylab topmang.')]
        history=data.get('history')
        if isinstance(history,list):
            for item in history[-4:]:
                if isinstance(item,dict) and item.get('role') in ('user','assistant') and isinstance(item.get('content'),str):
                    msgs.append(dict(role=item['role'],content=item['content'][:900]))
        tf=data.get('tf')
        stamp=''
        if tf in frames or re.search(r'xau|oltin|gold|twelve|analiz|tahlil|narx|trend|signal|grafik|торгов|золот',text,re.I):
            aliases=dict(zip(('m1','m5','m15','m30','h1','h4','d1'),frames))
            hit=re.search(r'(?<![a-z])(?:m15|m30|m1|m5|h1|h4|d1)(?![0-9])',text.lower())
            tf=tf if tf in frames else aliases[hit[0]] if hit else data.get('frame','15min')
            if tf not in frames:tf='15min'
            market=await pair(tf)
            if not market.get('price'):return J(dict(detail='Twelve Data: '+str(market['tdError'])+' · Gold API: '+str(market['goldError'])),502)
            parts=['XAU/USD']
            bars=market.get('bars',[])[1:]
            if bars:parts.append('Twelve Data '+tf+' '+str(market['td'])+' (sham boshi '+market['stamp']+')')
            else:parts.append('Twelve Data: '+str(market['tdError']))
            if market['gold']:parts.append('Gold API '+str(market['gold'])+' '+str(market['goldTime']))
            else:parts.append('Gold API: '+str(market['goldError']))
            stamp=' · '.join(parts)
            context=stamp+' Server vaqti '+datetime.now(timezone.utc).isoformat()+'. Narxlar kechikishi mumkin. Manbalarni ajrat. '
            if bars:context+='Twelve Data OHLC eski → yangi, eng yangi sham chiqarilgan: '+json.dumps([[b[k] for k in ('open','high','low','close')] for b in bars[::-1]])
            else:context+='Faqat narx bor. Sham, yo‘nalish va signalni taxmin qilma.'
            msgs[0]['content']+=' '+context
        msgs.append(dict(role='user',content=text))
        pid=data.get('id','auto')
        if pid in ('auto','exp'):
            reason='Bepul xizmat vaqtincha cheklangan'
            if a.EXPLABS and a.EXPLABS_RETRY_UNTIL<=time.time():
                try:
                    await a.refresh_catalog(c)
                    models=eligible(a)
                    reason='Model katalogi olinmadi' if a.CATALOG['error'] else 'Faol bepul matn modeli topilmadi'
                    for model in models[:3]:
                        q=await a.refresh_free_quota(c,force=True)
                        if not q.get('available'):
                            reason='Token qoldig‘i tasdiqlanmadi'
                            break
                        if q['remaining']<=len(json.dumps(msgs).encode())+8192:
                            reason='So‘rov uchun bepul token zaxirasi yetarli emas'
                            break
                        try:
                            r=await c.post('https://api.experientiallabs.ai/v1/chat/completions',headers={'Authorization':'Bearer '+a.EXPLABS},json=dict(model=model,messages=msgs,max_tokens=1200))
                            print('SHOKH_EXP chat HTTP',r.status_code,flush=True)
                            if r.status_code!=200:
                                reason={401:'API kaliti qabul qilinmadi',402:'Tarif cheklovi',403:'Ruxsat berilmadi',429:'So‘rov limiti'}.get(r.status_code,'Model xatosi')+' (HTTP '+str(r.status_code)+')'
                                if r.status_code in (401,402,403,429):break
                                continue
                            answer=r.json()['choices'][0]['message']['content']
                            if isinstance(answer,str) and answer.strip():
                                a.FREE_QUOTA['updated']=0
                                return J(dict(text=answer,source='Experiential · '+model,stamp=stamp))
                            reason='Model bo‘sh javob qaytardi'
                        except httpx.TimeoutException:
                            reason='Javob kutish vaqti tugadi'
                        except Exception:
                            reason='Model javobini o‘qib bo‘lmadi'
                except Exception:
                    reason='Model yoki limit tekshiruvida xato'
            if pid=='exp':return J(dict(detail='Experiential · '+reason),503)
        tries=0
        for row in p.providers():
            key=row['id']
            if pid not in ('auto',key) or not row['enabled'] or p.route_block(key):continue
            try:
                tries+=1
                result=await p.external_raw(c,key,msgs,max_tokens=1200,timeout=12)
                if result and result.get('text'):return J(dict(text=result['text'],source=row['label']+' · '+row['model'],stamp=stamp))
            except Exception:pass
            if tries>=3:break
        return J(dict(detail='Bepul model javob bermadi. Limitlarni tekshiring yoki boshqa modelni tanlang.'),503)
page=r"""
<!doctype html><html lang="uz"><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1,viewport-fit=cover">
<title>Shokh Ai</title><link rel="manifest" href="/shokh/app.webmanifest"><link rel="apple-touch-icon" sizes="180x180" href="/shokh/icon.png"><link rel="icon" href="/shokh/icon.png"><meta name="apple-mobile-web-app-capable" content="yes"><meta name="apple-mobile-web-app-title" content="Shokh Ai"><meta name="theme-color" content="#060d1b">
<style>
*{box-sizing:border-box}body{margin:auto;background:radial-gradient(ellipse at 55% 0,#102749,transparent 58%),#060d1b;color:#ecf5ff;font:16px/1.5 system-ui;max-width:720px;padding:calc(14px + env(safe-area-inset-top)) 17px calc(18px + env(safe-area-inset-bottom));min-height:100dvh}header,nav,.line,form{display:flex;align-items:center;gap:9px}header{font-size:21px;letter-spacing:-.6px;margin-bottom:22px}img{border-radius:25%}header button{margin-left:auto}button,textarea,input,select,a{font:inherit;color:inherit;background:#111f35;border:1px solid #293c56;border-radius:15px;padding:11px;min-width:0}button,a{font-size:14px;cursor:pointer;font-weight:600}nav{background:#071324;padding:5px;border-radius:18px}nav button{flex:1;background:none;border:0}button.active,.go{background:#2462e6;color:white}button:disabled{opacity:.55}article,#login,.box{background:#0e1c31;border:1px solid #243954;border-radius:22px;margin:14px 0;padding:18px;overflow-wrap:anywhere}#login{margin:9vh auto 0;max-width:380px;text-align:center;padding:32px 20px;background:linear-gradient(160deg,#142d50,#091629)}#login form{flex-direction:column}#login input,#login button,select,progress{width:100%}h1,h2,h3,p{margin:9px 0}h1{letter-spacing:-1px}p,small{color:#a9bed7;font-size:14px}small{display:block}strong{color:#63e3f6;font-size:27px;letter-spacing:-.6px}.line{justify-content:space-between;flex-wrap:wrap;margin:15px 0}select{flex:1;text-overflow:ellipsis}textarea{flex:1;resize:vertical;width:100%}#talk{position:sticky;bottom:0;background:#060d1b;padding:12px 0 calc(10px + env(safe-area-inset-bottom))}article{white-space:pre-wrap}article.user{background:#173973;margin-left:15%}#err{color:#ffb7ac}a{display:inline-block;text-decoration:none;color:#69defc;margin:10px 0}progress{accent-color:#35d5ed;height:9px}#welcome{text-align:center;padding:6vh 0}#welcome button{margin:5px}#quota article:first-child{background:linear-gradient(115deg,#153a65,#0d203a)}[hidden]{display:none!important}
html{background:#051021;color-scheme:dark}body{font-family:-apple-system,BlinkMacSystemFont,system-ui,sans-serif;background:none;padding-bottom:calc(118px + env(safe-area-inset-bottom));isolation:isolate}
#sky{position:fixed;inset:0;z-index:-2;background:radial-gradient(ellipse at 4% 28%,#17637988,transparent 55%),radial-gradient(ellipse at 94% 64%,#aa6e305c,transparent 48%),linear-gradient(145deg,#091933,#061322 62%,#070e1e);overflow:hidden}
#sky svg{position:absolute;top:8%;height:80%;width:100%;opacity:.56}
#sky span{position:absolute;top:9%;right:4%;font-size:clamp(48px,14vw,130px);letter-spacing:-.06em;font-weight:800;color:#ffedc615}
nav,#login,article,#talk,.box,#welcome,.ticker,button,select,a{background:linear-gradient(135deg,#ffffff19,#ffffff04 65%,#ffffff0d),#07172b99;border:1px solid #e5f6ff38;box-shadow:inset 0 1px 1px #ffffff29,0 10px 30px #02081233;-webkit-backdrop-filter:blur(23px) saturate(170%);backdrop-filter:blur(23px) saturate(170%);border-radius:26px}
nav{position:fixed;z-index:5;bottom:calc(10px + env(safe-area-inset-bottom));left:50%;transform:translateX(-50%);width:min(95%,660px);border-radius:42px;gap:3px;padding:6px;background-color:#0a192de0}
button,select,a{border-radius:19px;min-height:44px;font-weight:550;padding:11px 14px;transition:transform .17s}button:active{transform:scale(.95)}
nav button{font-size:12px;display:grid;justify-items:center;gap:3px;padding:8px 2px;background:transparent;box-shadow:none;border:none;border-radius:34px;backdrop-filter:none;-webkit-backdrop-filter:none;color:#d2deed}
button.active{background:linear-gradient(135deg,#7fe9ff42,#c9e8ff15);box-shadow:inset 0 1px 2px #e2faff70;color:#96f6ff}
.ico{width:21px;height:21px;vertical-align:middle;margin-right:6px}nav .ico{margin:0;width:23px;height:23px}
.go{background:linear-gradient(145deg,#99f5ff,#5fbbff);color:#05203b;font-weight:700}
#login{margin-top:14vh;padding:30px 22px;border-radius:34px}#login p{margin:12px 0 22px}#login img,#welcome img{box-shadow:0 8px 35px #009cff45;border:1px solid #ffffff35}
input,textarea{background:#05122494;border:1px solid #ffffff29;border-radius:18px;padding:14px}
#talk{padding:7px;bottom:calc(99px + env(safe-area-inset-bottom));margin-top:18px;background-color:#0b1b30e6}textarea{background:none;border:none;resize:none}#send{border-radius:50%;width:46px;padding:0}#send svg{margin:0}
#welcome{padding:26px 8px;margin-top:20px}#welcome button{margin:4px;padding:10px;font-size:13px}
.ticker{padding:15px 19px;margin:12px 0;display:flex;align-items:center;justify-content:space-between;gap:8px}.ticker strong,#price{color:#ffdb91;font-variant-numeric:tabular-nums;letter-spacing:-.03em}.ticker small{font-size:11px}
#chart{width:100%;display:block;margin:12px auto}#market .box{padding:16px}#market h2{margin-bottom:0}h2{letter-spacing:-.7px}p,small{color:#c5d6e9}article.user{background:#154d79d9}#messages{overflow-wrap:anywhere}#err:not(:empty){background:#441d29e6;padding:12px;border-radius:18px}#err:empty{display:none}
@media(prefers-reduced-transparency:reduce){nav,article,#login,.box,#welcome,#talk{background:#10243a}}
</style><div id="sky" aria-hidden="true"><span>XAU/USD</span><svg viewBox="0 0 420 400" preserveAspectRatio="none"><g id="art"/></svg></div>
<header><img width="43" src="/shokh/icon.png"><b>Shokh Ai</b><button id="exit" hidden>Chiqish</button></header>
<section id="login" hidden><img width="92" src="/shokh/icon.png"><h1>Shokh Ai</h1><p>Shaxsiy AI yordamchingiz</p><small id="spot" style="margin-bottom:15px;color:#ffe5ab"></small><form id="enter"><input aria-label="Parol" type="password" id="pw" required autocomplete="current-password" placeholder="SignalX paroli"><button class="go">Kirish</button></form><p>iPhone’da Safari → Ulashish → Bosh ekranga qo‘shish</p></section>
<div id="main" hidden><nav><button class="active">Suhbat</button><button>Limitlar</button><button>XAU/USD</button></nav>
<section id="chat"><div class="line"><select aria-label="AI modeli" id="model"><option value="auto">Avto · bepul modellar</option></select><button id="clear">Yangi chat</button></div>
<div class="ticker"><div><b>XAU/USD</b><small id="source">Narx olinmoqda…</small></div><strong id="mini">—</strong></div><div id="welcome"><img src="/shokh/icon.png" width="76"><h2>Salom, Shohruh!</h2><p>Bugun nimani o‘rganamiz?</p><button id="gold">Oltinni tahlil qilish</button><button id="usage">Token qoldig‘i</button></div>
<div id="messages"></div><small id="pending"></small><form id="talk"><textarea id="query" rows="2" maxlength="3500" placeholder="Savol yozing…" required></textarea><button class="go" id="send" aria-label="Yuborish">Yuborish</button></form></section>
<section hidden id="limits"><div class="line"><h2>AI limitlari</h2><button id="refresh">Yangilash</button></div><small id="updated"></small><div id="quota"></div></section>
<section hidden id="market"><div class="box"><div class="line"><h2>XAU/USD</h2><button id="reload">Yangilash</button></div><strong id="price">—</strong><small id="origin"></small><p id="both"></p><svg id="chart" viewBox="0 0 360 168"></svg><small id="range"></small><small>Oltin rang — o‘sish, ko‘k — pasayish. Narx kechikishi mumkin.</small></div><a target="_blank" rel="noopener noreferrer" href="https://www.tradingview.com/chart/?symbol=OANDA%3AXAUUSD">TradingView grafigini ochish ↗</a><div class="box"><b>Shamlar tahlili</b><p>Twelve Data’dan 50 tagacha sham olinadi. Eng yangi sham chiqarib tashlanadi. TradingView narxi farq qilishi mumkin.</p><div class="line"><select aria-label="Vaqt oralig‘i" id="tf"><option>1min</option><option>5min</option><option selected>15min</option><option>30min</option><option>1h</option><option>4h</option><option>1day</option></select><button class="go" id="analyse">Tahlil qilish</button></div><small>Suhbatda tanlangan AI ishlaydi. Avtosavdo yo‘q.</small></div></section></div>
<p id="err" role="alert">Ulanmoqda…</p>
<script>
const $=id=>document.getElementById(id),fmt=n=>n==null?'—':n.toLocaleString('fr-FR'),add=(e,t,s)=>{let n=document.createElement(t);n.textContent=s;e.append(n);return n};
const paths=['M21 11a9 9 0 0 1-13 8l-5 2 1.5-5A9 9 0 1 1 21 11 M8 10h8 M8 14h5','M12 3a9 9 0 1 0 9 9h-9z M16 2v6h6a8 8 0 0 0-6-6','M5 3v4m0 10v4M3 7h4v10H3zM12 1v3m0 9v5M10 4h4v9h-4zM19 6v4m0 9v3M17 10h4v9h-4z','M12 5v14M5 12h14','M12 20V4M5 11l7-7 7 7','M20 9a8 8 0 1 0-1 8M20 3v6h-6','M10 4H4v16h6M9 12h12m-5-5 5 5-5 5']
function iconize(el,i){el.insertAdjacentHTML('afterbegin','<svg class="ico" aria-hidden="true" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round"><path d="'+paths[i]+'"/></svg>')}
document.querySelectorAll('nav button').forEach((b,i)=>iconize(b,i))
$('send').textContent='';$('clear').textContent='Yangi';$('gold').textContent='Oltin';$('usage').textContent='Limitlar'
Object.entries({clear:3,send:4,refresh:5,exit:6,gold:2,usage:1}).forEach(([k,i])=>iconize($(k),i))
function candles(b,w,h){
let min=Math.min(...b.map(x=>x.low)),max=Math.max(...b.map(x=>x.high)),y=n=>12+(max-n)/(max-min||1)*(h-24),step=w/b.length;
return b.map((v,i)=>{let x=(i+.5)*step,c=v.close>=v.open?'#ffda89':'#67c8ec';return '<path stroke="'+c+'" stroke-width="1.4" d="M'+x+' '+y(v.high)+'V'+y(v.low)+'"/><rect x="'+(x-step*.31)+'" y="'+y(Math.max(v.open,v.close))+'" width="'+step*.62+'" height="'+Math.max(1,Math.abs(y(v.open)-y(v.close)))+'" rx="1" fill="'+c+'"/>'}).join('')
}
let decor=Array.from({length:33},(_,i)=>{let o=i+4*Math.sin(i*.52)+2*Math.cos(i*1.8),c=o+1+3*Math.sin(i*2);return {open:o,close:c,high:Math.max(o,c)+1.8,low:Math.min(o,c)-2}})
$('art').innerHTML=candles(decor,420,400)
let serial=0;
async function quote(){
if($('main').hidden||document.hidden)return
let id=++serial,tf=$('tf').value
try{let d=await api('feed?tf='+tf);if(id!==serial)return
let b=(d.bars||[]).slice().reverse()
$('price').textContent=$('mini').textContent=d.price?'$'+d.price.toFixed(2):'—'
$('origin').textContent=d.source?d.source+' · '+(b.length?tf+' · sham boshlanishi ':'')+d.stamp:'Narx olinmadi'
$('source').textContent=d.source?(b.length?'Twelve Data · '+tf:'Gold API · zaxira'):'Manba javob bermadi'
$('both').textContent='Twelve Data · '+(d.td?'$'+d.td.toFixed(2):d.tdError)+' / Gold API · '+(d.gold?'$'+d.gold.toFixed(2)+' '+d.goldTime:d.goldError)
$('chart').style.display=b.length?'block':'none'
$('chart').innerHTML=b.length?candles(b,360,168):''
$('range').textContent=b.length?'Past '+Math.min(...b.map(x=>x.low)).toFixed(2)+'  ·  Yuqori '+Math.max(...b.map(x=>x.high)).toFixed(2):'Shamlar mavjud emas. Tahlil uchun Twelve Data kerak.'
if(b.length)$('art').innerHTML=candles(b.slice(-32),420,400)
}catch(e){if(id===serial){$('source').textContent=$('both').textContent='Yangilanmadi';$('price').textContent=$('mini').textContent='—';$('chart').replaceChildren();$('range').textContent=$('origin').textContent=''}}}
$('tf').onchange=quote;$('reload').onclick=quote;iconize($('reload'),5)
document.addEventListener('visibilitychange',quote);setInterval(quote,120000)

let historyList=[],busy=false;
function tab(i){['chat','limits','market'].forEach((n,j)=>{$(n).hidden=i!==j;document.querySelectorAll('nav button')[j].classList.toggle('active',i===j)});if(i===1)statusAI();if(i===2)quote();scrollTo(0,0)}
document.querySelectorAll('nav button').forEach((b,i)=>b.onclick=()=>tab(i));
$('gold').onclick=()=>tab(2);$('usage').onclick=()=>tab(1)
async function api(path,body){
let r=await fetch('/shokh/'+path,body?{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify(body)}:{cache:'no-store'});
let d=await r.json().catch(()=>({}));
if(r.status===401){$('main').hidden=$('exit').hidden=true;$('login').hidden=false;if(path==='status'){fetch('/shokh/gold').then(r=>r.json()).then(x=>{if(x.price)$('spot').textContent='XAU/USD · $'+x.price.toFixed(2)+' · Gold API '+x.stamp}).catch(()=>{});return null}}
if(!r.ok)throw Error(d.detail||'Serverga ulanib bo‘lmadi.');return d}
function note(e){$('err').textContent=e?e.message:''}
$('enter').onsubmit=async e=>{e.preventDefault();try{await api('login',{password:$('pw').value});await statusAI()}catch(e){note(e)}finally{$('pw').value=''}}
$('exit').onclick=async()=>{try{await api('logout',{});location.reload()}catch(e){note(e)}}
async function statusAI(){
try{note();let d=await api('status');if(!d)return;
$('login').hidden=true;$('main').hidden=$('exit').hidden=false;quote();
let m=$('model'),old=m.value;m.length=1;if(d.expon)m.add(new Option('Experiential','exp'));for(let r of d.choices)if(r.enabled)m.add(new Option(r.label,r.id));m.value=[...m.options].some(o=>o.value===old)?old:'auto';
let root=$('quota');root.replaceChildren();let card=add(root,'article',''),q=d.exp;add(card,'b','Experiential · bepul tarif');
if(q){add(card,'div','').append(add(document.createDocumentFragment(),'strong',fmt(q.remaining)+' token'));add(card,'small','Qoldiq · provayder ma’lumoti');let bar=add(card,'progress','');bar.max=q.limit;bar.value=q.used;add(card,'p','Sarf '+fmt(q.used)+' / '+fmt(q.limit));add(card,'small','Yangilanadi · '+new Date(q.reset).toLocaleString())}else add(card,'p','Qoldiq tasdiqlanmadi');
let rows=d.rows.filter(r=>r.local),sum=k=>rows.reduce((v,r)=>v+r.local[k],0);
add(root,'h3','Boshqa AI xizmatlari');add(root,'p',d.day+' · Server qayd etgan sarf, bot bilan birga. Tarif limitlari taxminiy.');if(rows.length)add(root,'b',fmt(sum('requests'))+' so‘rov · '+fmt(sum('tokens'))+' qayd etilgan token');
let units={tokens_day:'token/kun',requests_day:'so‘rov/kun',requests_day_base:'asosiy so‘rov/kun',requests_5h:'so‘rov/5 soat',tokens_minute:'token/daq',requests_minute:'so‘rov/daq',request_credits_day:'kredit/kun'};
for(let r of d.rows){let c=add(root,'article','');add(c,'b',r.label);let l=r.local;
add(c,'p',l?fmt(l.requests)+' so‘rov · '+fmt(l.tokens)+' token'+(l.missing_tokens?' · '+l.missing_tokens+' ta sarf noma’lum':''):'Sarf mavjud emas');
add(c,'small',Object.entries(r.limits).map(([k,v])=>fmt(v)+' '+(units[k]||k)).join(' · ')||'Limit noma’lum');
for(let x of d.choices.filter(x=>x.group===r.id))add(c,'small',x.label+' · '+x.status+(x.retry?' · '+x.retry+' s':''))}
$('updated').textContent='Oxirgi tekshiruv · '+new Date().toLocaleTimeString()
}catch(e){note(e);$('login').hidden=!$('main').hidden}}
$('refresh').onclick=statusAI;setInterval(()=>{if(!document.hidden&&!$('main').hidden&&!$('limits').hidden)statusAI()},65000)
$('clear').onclick=()=>{if(busy)return;historyList=[];$('messages').replaceChildren();$('welcome').hidden=false;note()}
async function ask(text,tf){if(busy||!text.trim())return;busy=true;note();tab(0);$('welcome').hidden=true;$('send').disabled=$('analyse').disabled=true;
add($('messages'),'article',text).className='user';$('pending').textContent='Javob tayyorlanmoqda…';scrollTo(0,document.body.scrollHeight);
try{let d=await api('chat',{id:$('model').value,text,tf,frame:$('tf').value,history:tf?[]:historyList.slice(-4)});let c=add($('messages'),'article','');add(c,'small',d.source);if(d.stamp)add(c,'small',d.stamp);add(c,'div',d.text);historyList.push({role:'user',content:text},{role:'assistant',content:d.text});if(!tf&&$('query').value===text)$('query').value='';c.scrollIntoView({block:'start'})}catch(e){note(e)}finally{busy=false;$('pending').textContent='';$('send').disabled=$('analyse').disabled=false}}
$('talk').onsubmit=e=>{e.preventDefault();ask($('query').value)}
$('analyse').onclick=()=>ask('XAU/USD '+$('tf').value+' shamlarida trend, tayanch, qarshilik va qaytish alomatlarini tahlil qil. Noaniqlikni ko‘rsat.',$('tf').value);statusAI()
</script></html>
"""
