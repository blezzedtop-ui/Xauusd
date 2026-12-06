"""Fetch the pinned chart library from its official npm package at build time."""
import base64
import hashlib
import io
import json
from pathlib import Path
import tarfile
from urllib.request import urlopen

version="5.0.9"
base="https://registry.npmjs.org/lightweight-charts"
with urlopen(base+"/"+version,timeout=45) as response:
    meta=json.load(response)
assert meta["name"]=="lightweight-charts" and meta["version"]==version
url=base+"/-/lightweight-charts-"+version+".tgz"
assert meta["dist"]["tarball"]==url
with urlopen(url,timeout=45) as response:
    data=response.read(10_000_001)
assert len(data)<=10_000_000
digest="sha512-"+base64.b64encode(hashlib.sha512(data).digest()).decode()
assert digest in meta["dist"]["integrity"].split()
out=Path("vendor");out.mkdir(exist_ok=True)
with tarfile.open(fileobj=io.BytesIO(data),mode="r:gz") as package:
    files={"dist/lightweight-charts.standalone.production.js":"lightweight-charts.standalone.production.js",
           "LICENSE":"LICENSE"}
    for source,destination in files.items():
        member=package.getmember("package/"+source)
        assert member.isfile() and member.size<=5_000_000
        (out/destination).write_bytes(package.extractfile(member).read())
# Official v5.0.9 NOTICE (the npm package may omit this repository file).
(out/"NOTICE").write_text("TradingView Lightweight Charts™\nCopyright (с) 2025 TradingView, Inc. https://www.tradingview.com/\n",encoding="utf-8")
print("Pinned Lightweight Charts",version,"verified and vendored.")

# SignalX AI native chart. Keep Lightweight Charts available for Technical Views.
name="klinecharts"
version="9.8.12"
base="https://registry.npmjs.org/"+name
with urlopen(base+"/"+version,timeout=45) as response:
    meta=json.load(response)
assert meta["name"]==name and meta["version"]==version
url=base+"/-/"+name+"-"+version+".tgz"
assert meta["dist"]["tarball"]==url
with urlopen(url,timeout=45) as response:
    data=response.read(10_000_001)
assert len(data)<=10_000_000
digest="sha512-"+base64.b64encode(hashlib.sha512(data).digest()).decode()
assert digest in meta["dist"]["integrity"].split()
with tarfile.open(fileobj=io.BytesIO(data),mode="r:gz") as package:
    candidates=["package/dist/umd/klinecharts.min.js","package/dist/klinecharts.min.js"]
    script=next((x for x in candidates if x in package.getnames()),None)
    assert script is not None,"KLineChart UMD asset missing"
    licenses=["package/LICENSE","package/LICENSE.md","package/LICENSE.txt"]
    license_file=next((x for x in licenses if x in package.getnames()),None)
    assert license_file is not None,"KLineChart license missing"
    for source,destination in [(script,"klinecharts.min.js"),(license_file,"KLINECHARTS_LICENSE")]:
        member=package.getmember(source)
        assert member.isfile() and member.size<=5_000_000
        (out/destination).write_bytes(package.extractfile(member).read())
print("Pinned KLineChart",version,"verified and vendored.")
