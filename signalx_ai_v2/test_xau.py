import xau_dynamic as x

def check(buy):
    side="BUY" if buy else "SELL"
    z=dict(lo=95,hi=97,atr=2,frame="H1",side=side,last=0,stage=0)
    if not buy:z.update(lo=103,hi=105)
    def bar(t,o,h,l,c):
        return [t,o,h,l,c] if buy else [t,200-o,200-l,200-h,200-c]
    bars=[bar(i*300,99,h,98,99) for i,h in enumerate([100,101,108,101,100,104,102,100])]
    bars[-1]=bar(2100,99,100,96,98)
    z["last"]=2100
    assert "sinovda" in x.advance(z,bars,[])
    bars.append(bar(2400,99,106,98,105))
    assert z["stage"]==1 and x.advance(z,bars,[]) and z["stage"]==2
    bars.append(bar(2700,98,100,96,99))
    assert x.advance(z,bars,[]) is None and z["stage"]==2
    bars.append(bar(3000,99,100,97,99))
    x.advance(z,bars,[])
    bars.append(bar(3300,99,102,98,101))
    assert x.advance(z,bars,[bar(2700,98,102,96,101)]) and z["stage"]==3
    bars.append(bar(3600,98,102,96,101))
    assert "✅" in x.advance(z,bars,[])
    assert not x.advance(z,bars,[])
    scan=dict(at=4000,body="",active=True,feeds={"M5":{"rows":bars},"H1":{"rows":[bar(0,98,99,93,94)]}},levels={"H1":{}})
    data={"watch":{"H1"+side:z}}
    assert "⛔" in x.transition(data,scan)[0] and not data["watch"]
    assert not x.transition(data,scan)

for direction in (True,False):check(direction)
b=dict(openTime="2026-12-24T10:00:00Z",open=1,high=2,low=1,close=2,isOpen=True)
payload=dict(symbol="XAUUSD",interval="1m",bars=[b])
assert not x.parse(payload,"XAUUSD","M1",2000000000)
b["isOpen"]=False
assert len(x.parse(payload,"XAUUSD","M1",2000000000))==1
assert not x.parse(payload,"XAUUSD","M1",1)
print("Dynamic XAU passed")

import sx_research as r
def plan():
    return r.make('XAU','H1','BUY',0,100,99,[101,102,103,104],'SNR')
p=plan()
r.paper_step(p,[0,100,105,98,104])
assert p['status']=='SL' and p['net']==-1
p=plan()
r.paper_step(p,[0,100,102,99.5,101])
assert p['hits']==0
r.paper_step(p,[300,101,102,100,101])
assert p['hits']==2
r.paper_step(p,[600,101,104,99,103],cost=.1)
assert p['status']=='BE' and p['net']==.65
p=plan()
for i in range(12):r.paper_step(p,[i*300,102,103,101,102])
assert p['status']=='EXPIRED'
assert r.gate(1)
r.CAL.update(at=1900000000,events=[(1900000000,"Test")])
assert r.gate(1900000001)=="Test" and not r.gate(1900002000)
r.CAL.clear()
assert '0.010000' in r.risk('1000 1 3600 3590 100 0.01'.split())
assert r.grade(dict(side='BUY',stage=4,touches=3,src=['snr','fibonacci','ict','trendline','smt']),dict(H1='BUY',D1='BUY'))==100
from math import sin
bars=[[1700000000+300*i,100+sin(i),102+sin(i),99+sin(i),101+sin(i)] for i in range(90)]
sample=dict(feeds=dict(H1=dict(rows=bars,source='test')),levels={},trends={})
assert r.chart(sample,'H1',plan()).startswith(b'\x89PNG')
assert r.correlation({i:i+10 for i in range(35)},{i:i+10 for i in range(35)}).startswith('+1.00')
print('SX research tests passed')
