import asyncio,time,datetime as dt
from unittest.mock import AsyncMock, patch, Mock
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
    with patch.object(l,"tv",AsyncMock(return_value="TV_SELL")),patch.dict(sx.CAL,dict(at=now,source="mock",events=[])):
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
    print("SX links tests passed")
if __name__=="__main__":asyncio.run(run())
