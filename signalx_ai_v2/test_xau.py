import xau_alerts as x
t=int(x.dt.datetime(2026,12,28,10,tzinfo=x.dt.timezone.utc).timestamp())
s={}
assert not x.evaluate(s,(t-600,3636,3640,3630,3637))
assert "sinovda" in x.evaluate(s,(t-300,3670,3681,3667,3679))[0]
assert "bajarildi" in x.evaluate(s,(t,3679,3681,3670,3673))[0]
assert not x.evaluate(s,(t,3679,3681,3670,3673))
assert not x.evaluate(s,(t+300,3679,3681,3670,3673))
assert "bekor" in x.evaluate(s,(t+7200,3690,3710,3690,3705))[0]
assert "bajarildi" in x.evaluate({},(t,3613,3622,3607,3620))[0]
assert not x.evaluate({},(x.END,3613,3622,3607,3620))
v=dict(datetime="2026-12-28 10:00:00",low=3607,high=3622,open=3613,close=3620)
assert not x.closed([v],t+299)
assert len(x.closed([v,v],t+300))==1
assert not x.closed([dict(v,datetime="2026-12-26 10:00:00")],t)
print('Passed')
