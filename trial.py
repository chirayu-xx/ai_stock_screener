import json,os,re,sys,tempfile
from pathlib import Path
from concurrent.futures import ThreadPoolExecutor
import pymupdf,requests
from screener.nse_archive import download
from tools.reel_reading import reader
from workers.announcement_details import credentials
rows=json.load(open("trial_rows.json"))[int(os.environ["FROM"]):int(os.environ["TO"])]; use=[]
def go(r):
    s=requests.Session(); s.hooks["response"]=lambda x,*a,**k: use.append((x.json().get("result") or {}).get("usage") if x.ok else x.status_code)
    try:
        with tempfile.TemporaryDirectory() as d, pymupdf.open(download(r["url"],Path(d))) as doc: t=re.sub(r"\s+"," "," ".join(p.get_text() for p in doc))
    except Exception as e: return {**r,"error":repr(e)[:120]}
    return {**r,"reply":reader(s,credentials())(r["line"],t)}
with ThreadPoolExecutor(3) as ex: out=list(ex.map(go,rows))
print("USE",json.dumps(use)); 
for o in out: print("ANS",json.dumps(o,ensure_ascii=False))
