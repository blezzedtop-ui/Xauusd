"""Standalone Shokh Ai UI sharing the host's authenticated free provider pool."""
import asyncio, base64, json, os, time, httpx
from starlette.responses import Response, HTMLResponse, JSONResponse as J
icon=base64.b64decode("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")
lock=asyncio.Lock()
last=0
async def handle(request):
    import app as a
    p=a.pro_pilot
    path=request.url.path
    method=request.method
    if method=='GET':
        if path in ('/shokh','/shokh/'):return HTMLResponse(page)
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
        if tf in ('1min','5min','15min','30min','1h','4h','1day'):
            try:
                r=await c.get('https://api.twelvedata.com/time_series',params=dict(symbol='XAU/USD',interval=tf,timezone='UTC',outputsize=51,apikey=os.environ['TWELVE_DATA_API_KEY']))
                bars=r.json()['values'][1:51]
                stamp='Twelve Data · XAU/USD · '+tf+' · '+bars[0]['datetime']+' UTC'
                msgs.append(dict(role='system',content=stamp+' (oxirgi sham boshlanishi). So‘nggi qator chiqarib tashlandi. Ma’lumot eskirgan bo‘lishi mumkin. Faqat tarixiy kuzatuv sifatida sharhla. OHLC eski → yangi: '+json.dumps([[b[k] for k in ('open','high','low','close')] for b in bars[::-1]])))
            except Exception:return J(dict(detail='Twelve Data shamlarini olib bo‘lmadi. Tahlil yuborilmadi.'),502)
        msgs.append(dict(role='user',content=text))
        pid=data.get('id','auto')
        if pid in ('auto','exp') and a.EXPLABS and a.EXPLABS_RETRY_UNTIL<=time.time():
            try:
                await a.refresh_catalog(c)
                models=[m for m in a.unique_free() if m.endswith(':free') and a.COOLDOWN.get(m,0)<=time.time() and 'decision' not in m.lower()]
                if models:
                    q=await a.refresh_free_quota(c,force=True)
                    if q.get('available') and q['remaining']>len(json.dumps(msgs).encode())+8192:
                        r=await c.post('https://api.experientiallabs.ai/v1/chat/completions',headers={'Authorization':'Bearer '+a.EXPLABS},json=dict(model=models[0],messages=msgs,max_tokens=1200))
                        answer=r.json()['choices'][0]['message']['content']
                        if isinstance(answer,str) and answer.strip():
                            a.FREE_QUOTA['updated']=0
                            return J(dict(text=answer,source='Experiential · '+models[0],stamp=stamp))
            except Exception:pass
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
</style>
<header><img width="43" src="/shokh/icon.png"><b>Shokh Ai</b><button id="exit" hidden>Chiqish</button></header>
<section id="login" hidden><img width="92" src="/shokh/icon.png"><h1>Shokh Ai</h1><p>Shaxsiy AI yordamchingiz</p><form id="enter"><input aria-label="Parol" type="password" id="pw" required autocomplete="current-password" placeholder="SignalX paroli"><button class="go">Kirish</button></form><p>iPhone’da Safari → Ulashish → Bosh ekranga qo‘shish</p></section>
<div id="main" hidden><nav><button class="active">Suhbat</button><button>Limitlar</button><button>XAU/USD</button></nav>
<section id="chat"><div class="line"><select aria-label="AI modeli" id="model"><option value="auto">Avto · bepul modellar</option></select><button id="clear">Yangi chat</button></div>
<div id="welcome"><img src="/shokh/icon.png" width="76"><h2>Salom, Shoh Ruh!</h2><p>Bugun nimani o‘rganamiz?</p><button id="gold">Oltinni tahlil qilish</button><button id="usage">Token qoldig‘i</button></div>
<div id="messages"></div><small id="pending"></small><form id="talk"><textarea id="query" rows="2" maxlength="3500" placeholder="Savol yozing…" required></textarea><button class="go" id="send" aria-label="Yuborish">Yuborish</button></form></section>
<section hidden id="limits"><div class="line"><h2>AI limitlari</h2><button id="refresh">Yangilash</button></div><small id="updated"></small><div id="quota"></div></section>
<section hidden id="market"><h2>XAU/USD</h2><a target="_blank" rel="noopener noreferrer" href="https://www.tradingview.com/chart/?symbol=OANDA%3AXAUUSD">TradingView grafigini ochish ↗</a><div class="box"><b>Shamlar tahlili</b><p>Twelve Data’dan 50 tagacha sham olinadi. Eng yangi sham chiqarib tashlanadi. TradingView narxi farq qilishi mumkin.</p><div class="line"><select aria-label="Vaqt oralig‘i" id="tf"><option>1min</option><option>5min</option><option selected>15min</option><option>30min</option><option>1h</option><option>4h</option><option>1day</option></select><button class="go" id="analyse">Tahlil qilish</button></div><small>Suhbatda tanlangan AI ishlaydi. Avtosavdo yo‘q.</small></div></section></div>
<p id="err" role="alert">Ulanmoqda…</p>
<script>
const $=id=>document.getElementById(id),fmt=n=>n==null?'—':n.toLocaleString('fr-FR'),add=(e,t,s)=>{let n=document.createElement(t);n.textContent=s;e.append(n);return n};
let historyList=[],busy=false;
function tab(i){['chat','limits','market'].forEach((n,j)=>{$(n).hidden=i!==j;document.querySelectorAll('nav button')[j].classList.toggle('active',i===j)});if(i===1)statusAI();scrollTo(0,0)}
document.querySelectorAll('nav button').forEach((b,i)=>b.onclick=()=>tab(i));
$('gold').onclick=()=>tab(2);$('usage').onclick=()=>tab(1)
async function api(path,body){
let r=await fetch('/shokh/'+path,body?{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify(body)}:{cache:'no-store'});
let d=await r.json().catch(()=>({}));
if(r.status===401){$('main').hidden=$('exit').hidden=true;$('login').hidden=false;if(path==='status')return null}
if(!r.ok)throw Error(d.detail||'Serverga ulanib bo‘lmadi.');return d}
function note(e){$('err').textContent=e?e.message:''}
$('enter').onsubmit=async e=>{e.preventDefault();try{await api('login',{password:$('pw').value});await statusAI()}catch(e){note(e)}finally{$('pw').value=''}}
$('exit').onclick=async()=>{try{await api('logout',{});location.reload()}catch(e){note(e)}}
async function statusAI(){
try{note();let d=await api('status');if(!d)return;
$('login').hidden=true;$('main').hidden=$('exit').hidden=false;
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
try{let d=await api('chat',{id:$('model').value,text,tf,history:tf?[]:historyList.slice(-4)});let c=add($('messages'),'article','');add(c,'small',d.source);if(d.stamp)add(c,'small',d.stamp);add(c,'div',d.text);historyList.push({role:'user',content:text},{role:'assistant',content:d.text});if(!tf&&$('query').value===text)$('query').value='';c.scrollIntoView({block:'start'})}catch(e){note(e)}finally{busy=false;$('pending').textContent='';$('send').disabled=$('analyse').disabled=false}}
$('talk').onsubmit=e=>{e.preventDefault();ask($('query').value)}
$('analyse').onclick=()=>ask('XAU/USD '+$('tf').value+' shamlarida trend, tayanch, qarshilik va qaytish alomatlarini tahlil qil. Noaniqlikni ko‘rsat.',$('tf').value);statusAI()
</script></html>
"""
