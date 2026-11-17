"""Bounded map transport probe using the application's actual identifying headers."""
import argparse
import asyncio
import json
import socket
import time
from datetime import datetime,timezone
from pathlib import Path
import httpx

IDENTITY={'User-Agent':'SatQuery-AI/0.1 (local interactive research tool)','Accept':'application/json'}
QUERY='[out:json][timeout:5][maxsize:8388608];node["amenity"="hospital"](23.02,72.57,23.04,72.59);out body 20;'

async def main(output):
    rows=[]
    # No concurrent jobs, no retries after refusal. Each provider receives one tiny query.
    providers=('https://overpass-api.de/api/interpreter','https://overpass.private.coffee/api/interpreter','https://maps.mail.ru/osm/tools/overpass/api/interpreter')
    async with httpx.AsyncClient(headers=IDENTITY,timeout=httpx.Timeout(15,connect=5)) as client:
        for url in providers:
            started=time.monotonic();row={'provider':url,'request_identity':IDENTITY}
            try:
                response=await client.post(url,data={'data':QUERY});row.update(status=response.status_code,http_version=response.http_version,headers=dict(response.headers),bytes=len(response.content))
                if response.is_success:
                    data=response.json();row.update(count=len(data.get('elements',[])),remark=data.get('remark'),source_updated_at=data.get('osm3s',{}).get('timestamp_osm_base'),elements=data.get('elements',[])[:3])
                else:row['response']=response.text[:1000]
            except (httpx.HTTPError,ValueError) as exc:row.update(error=type(exc).__name__,cause=str(exc)[:200])
            row['seconds']=time.monotonic()-started;rows.append(row)
            output.write_text(json.dumps({'at':datetime.now(timezone.utc).isoformat(),'checks':rows},indent=2)+'\n');print(json.dumps(row),flush=True)

if __name__=='__main__':
    p=argparse.ArgumentParser(description=__doc__);p.add_argument('--output',type=Path,required=True);args=p.parse_args();args.output.parent.mkdir(parents=True,exist_ok=True);asyncio.run(main(args.output))
