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
    assert x.advance(z,bars,[]) is None and z["stage"]==2
    bars.append(bar(2700,98,100,96,99))
    assert x.advance(z,bars,[]) is None and z["stage"]==2
    bars.append(bar(3000,99,100,97,99))
    x.advance(z,bars,[])
    bars.append(bar(3300,99,102,98,101))
    assert x.advance(z,bars,[bar(2700,98,102,96,101)]) is None and z["stage"]==3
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
