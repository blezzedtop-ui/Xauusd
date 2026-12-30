import asyncio,io,math,time
from unittest.mock import AsyncMock
from PIL import Image
import analysis_terminal as terminal
import sx_mobile as m
import sx_research as sx
import sx_links

def build():
    now=int(time.time())
    frames={}
    for f,sec in zip(m.FRAMES,(2678400,604800,86400,14400,3600,1800,900,300,60)):
        bars=[]
        for i in range(130):
            o=3600+math.sin(i/4)*15+i*.15
            c=o+math.sin(i/2)*2
            bars.append([now-(130-i)*sec,o,max(o,c)+1,min(o,c)-1,c])
        frames[f]=dict(rows=bars,peer=bars,source="test",end=now,live=False)
    return dict(at=now,feeds=frames,levels={},trends=dict.fromkeys(m.FRAMES,"NEUTRAL"),opened=False,active=False,body="test")

def validate(panel):
    assert isinstance(panel,m.Panel)
    assert 0<len(panel.text)<4000
    for row in panel.keyboard["inline_keyboard"]:
        assert 1<=len(row)<=3
        for b in row:assert m.callback_args({"data":b["callback_data"]}),b

def main():
    s=build()
    assert set(terminal.NAMES)==set(m.NAMES)
    validate(m.lines_panel(s,m.FRAMES))
    assert "/trendline" in sx.CMDS
    validate(m.menu());validate(m.summary(s,False));validate(m.chart_menu())
    for f in m.FRAMES:
        validate(m.zones_panel(s,f));validate(m.strategy_list(s,f));validate(m.chart_menu(f))
        for k in m.NAMES:
            z,meta,status=m.research(s,f,k)
            assert status!="ERROR",(f,k,status)
            validate(m.strategy(s,f,k))
            img=m.chart_image(s,f,k)
            assert img and Image.open(io.BytesIO(img)).size==((1000,1440) if k=="trendline" else (850,1050))
        assert m.chart_image(s,f)
    assert not m.callback_args({"data":"sx:/xau_on"})
    assert not m.callback_args({"data":"sx:/tv_setup"})
    assert not m.callback_args({"data":"sx:/chart H9"})
    assert not m.callback_args({"data":"sx:/strategy H1 unknown"})
    validate(m.pro_panel({},False,1))
    print("SX mobile: 99 strategy/TF views, 108 charts and navigation passed",flush=True)
async def async_main():
    s=build();sx.BOARD["scan"]=s
    bot=AsyncMock();client=AsyncMock()
    original=sx_links.key;original_exp=sx_links.exp_key;sx_links.key=lambda:"";sx_links.exp_key=lambda:""
    try:
        g=await sx.handle(bot,client,1,"/gpt",[],{"_uid":1},{})
        assert isinstance(g,m.Panel) and "API ulanmagan" in g.text and "test" not in g.text
        validate(g)
        copy=await m.dispatch(bot,client,1,"/gpt_copy",[],s,{}, {})
        assert copy.text.startswith("GPT uchun nusxa") and "test" in copy.text
        p=m.zones_panel(s,"H1")
        await m.send(bot,client,1,p,{"message":{"text":"old menu","message_id":1}})
        assert bot.telegram.call_args.args[1]=="editMessageText"
    finally:sx_links.key=original;sx_links.exp_key=original_exp
if __name__=="__main__":
    main();asyncio.run(async_main())
