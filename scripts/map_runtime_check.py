"""Bounded real local map/error response diagnostics; no mocked data."""
import argparse,asyncio,json,time
from datetime import datetime,timezone
from pathlib import Path
import httpx

async def run(output):
    checks=[]
    async with httpx.AsyncClient(base_url='http://127.0.0.1:8004',timeout=35,trust_env=False) as client:
        for name,path,body in [('health','/health',None),('local','/api/infrastructure/features',dict(west=72.575,south=23.03,east=72.58,north=23.035)),('outside','/api/infrastructure/features',dict(west=-.121,south=51.501,east=-.117,north=51.503)),('outside_retry','/api/infrastructure/features',dict(west=-.121,south=51.501,east=-.117,north=51.503))]:
            start=time.monotonic();row={'check':name}
            try:
                r=await client.post(path,json=body) if body else await client.get(path)
                data=r.json();row.update(status=r.status_code,headers=dict(r.headers),data={k:v for k,v in data.items() if k!='features'})
            except (httpx.HTTPError,ValueError) as exc:row.update(error=type(exc).__name__,detail=str(exc))
            row['seconds']=time.monotonic()-start;checks.append(row);print(json.dumps(row),flush=True)
            output.write_text(json.dumps({'at':datetime.now(timezone.utc).isoformat(),'checks':checks},indent=2)+'\n')

if __name__=='__main__':
    p=argparse.ArgumentParser(description=__doc__);p.add_argument('--output',type=Path,required=True);asyncio.run(run(p.parse_args().output))
