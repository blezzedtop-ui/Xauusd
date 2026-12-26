import asyncio,time,datetime as dt
from unittest.mock import AsyncMock, patch, Mock
from types import SimpleNamespace
import sx_links as l
import sx_research as sx

async def run():
    now=int(time.time())
    data=dict(channel='f'*48,ticker='XAUUSD',tf='15',event='SELL',close='1234.00',ts=dt.datetime.fromtimestamp(now,dt.timezone.utc).strftime('%Y-%m-%dT%H:%M:%SZ'))
    assert l.decode(data,now)==l.decode(data,now+1)
    for delta in [dict(channel='bad'),dict(ticker='EURUSD'),dict(ts='2000-01-01T00:00:00Z'),dict(close='NaN'),dict(extra='unexpected')]:
        try:l.decode(data|delta,now)
        except ValueError:continue
        raise AssertionError()
    req=Mock(headers={})
    req.client.host="127.0.0.1"
    assert (await l.webhook(req)).status_code==403
    s=dict(active=True,opened=True,at=now,trends=dict.fromkeys("D1 H4 H1 M30 M15 M5".split(),"BUY"),body="XAU sample")
    book={"p":dict(at=now,status="OPEN",side="BUY")}
    pro=dict(book=book,at=now,_enabled=True)
    client=AsyncMock()
    async def call(cmd):return await l.handle(client,1,cmd,[],2,s,pro,dict(book=book))
    with patch.object(l,"tv",AsyncMock(return_value="TV_SELL")),patch.dict(sx.CAL,dict(at=now,source="mock",events=[])),patch.object(l,"exp_key",return_value=""):
        with patch.object(l,"key",return_value=""):
            assert "XAU sample" in await call("/gpt")
            result=await call("/master")
            assert "TV_SELL" in result and "Umumiy xulosa • WAIT" in result
            client.post.assert_not_called()
        with patch.object(l,"key",return_value="mock"),patch.object(l,"reserve",AsyncMock(return_value=True)):
            response=Mock(status_code=200)
            response.json.return_value=dict(status="completed",output=[dict(type="message",content=[dict(type="output_text",text="BUY")])])
            client.post.return_value=response
            assert "Umumiy xulosa • BUY" in await call("/master")
            assert "TV_SELL" not in str(client.post.call_args)
            book["p"]["status"]="WAIT"
            assert "Umumiy xulosa • WAIT" in await call("/master")
            s["at"]-=500
            client.post.reset_mock()
            assert "Umumiy xulosa • WAIT" in await call("/master")
            client.post.assert_not_called()
    s["at"]=now;book["p"]["status"]="OPEN"
    exp=SimpleNamespace(AI_SETTINGS={"free":True},EXPLABS_RETRY_UNTIL=0,COOLDOWN={},
        unique_free=lambda:["gpt-6-luna:free","gpt-6-luna","openai/gpt-6-luna-decisions:free","other/free:free"],
        exp_model_key=lambda m:m.removesuffix(":free").split("/")[-1],
        refresh_catalog=AsyncMock(),refresh_free_quota=AsyncMock(return_value={"available":True,"remaining":100000}),
        exp_diag_result=Mock(),pro_pilot=SimpleNamespace(diagnostic_reason=lambda status:"ERROR"))
    with patch.dict("sys.modules",{"app":exp}),patch.object(l,"tv",AsyncMock(return_value="TV_SELL")),patch.dict(sx.CAL,dict(at=now,source="mock",events=[])),patch.object(l,"reserve",AsyncMock(return_value=True)),patch.object(l,"exp_key",return_value="exp-test"),patch.object(l,"key",return_value=""):
        response=Mock(status_code=200);response.json.return_value={"choices":[{"message":{"content":"BUY\nTest"}}]}
        client.post.reset_mock();client.post.return_value=response
        result=await call("/master")
        assert "Experiential GPT" in result and "Umumiy xulosa • BUY" in result
        args=client.post.call_args;assert "api.experientiallabs.ai" in args.args[0]
        assert args.kwargs["json"]["model"]=="gpt-6-luna:free"
        assert args.kwargs["headers"]["Authorization"]=="Bearer exp-test"
        assert "TV_SELL" not in str(args)
        s["opened"]=False
        result=await call("/gpt")
        assert "arxiv" in result and "WAIT" in result and "AI yo‘nalishi qo‘llanilmadi" in result
        s["opened"]=True
        # Unverified or exhausted free quota cannot make a completion call.
        exp.refresh_free_quota.return_value={"available":False}
        client.post.reset_mock()
        result=await call("/gpt")
        assert "GPT javob bermadi" in result
        client.post.assert_not_called()
        exp.refresh_free_quota.return_value={"available":True,"remaining":100000}
        # Official API first, and use the existing Experiential key only for its own endpoint.
        with patch.object(l,"key",return_value="openai-test"):
            failed=Mock(status_code=401)
            client.post.side_effect=[failed,response]
            result=await call("/gpt")
            assert "Experiential GPT" in result
            calls=client.post.call_args_list
            assert "api.openai.com" in calls[-2].args[0] and calls[-2].kwargs["headers"]["Authorization"]=="Bearer openai-test"
            assert "api.experientiallabs.ai" in calls[-1].args[0] and calls[-1].kwargs["headers"]["Authorization"]=="Bearer exp-test"
    assert not l.allowed_exp_model("gpt-6-luna")
    assert not l.allowed_exp_model("openai/gpt-6-luna-decisions:free")
    print("SX links tests passed; direct API and free GPT fallback checked")
if __name__=="__main__":asyncio.run(run())
