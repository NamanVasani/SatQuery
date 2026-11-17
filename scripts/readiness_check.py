"""Read-only local/runtime and public-provider transport diagnostics; no secrets printed."""
import argparse
import asyncio
import hashlib
import json
import sys
import time
from datetime import datetime,timezone
from pathlib import Path
import httpx

ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT/'backend'))
from app.config import Settings
from app.landcover import MODEL_PATH,MODEL_SHA256
from app.cdse import CDSEClient

async def main(output,authenticate=False):
    config=Settings(_env_file=ROOT/'backend/.env')
    checks=[]
    async with httpx.AsyncClient(timeout=httpx.Timeout(10,connect=5)) as client:
        for name,url in [('api','http://127.0.0.1:8004/health'),('frontend','http://127.0.0.1:3000/'),('ollama','http://127.0.0.1:11434/api/tags'),('cdse_stac',config.stac_url+'/collections/sentinel-2-l2a'),('cdse_auth_transport',config.token_url)]:
            start=time.monotonic();row={'component':name}
            try:
                r=await client.get(url)
                row.update(http_status=r.status_code,bytes=len(r.content))
                if name=='api':row['liveness']=r.json()
                if name=='ollama':row['configured_model_installed']=any(m['name']==config.llm_model for m in r.json().get('models',[]))
            except httpx.HTTPError as exc:
                row['error']=type(exc).__name__
                row['cause']=str(exc)[:300]
            row['seconds']=round(time.monotonic()-start,3);checks.append(row);print(row,flush=True)
        if authenticate:
            row={'component':'cdse_client_credentials'}
            try:
                token=await CDSEClient(config).token(client)
                row['passed']=bool(token)
            except Exception as exc:
                row['passed']=False;row['error']=type(exc).__name__;row['detail']=getattr(exc,'detail','Authentication transport failed')
            checks.append(row);print(row,flush=True)
    digest=hashlib.sha256(MODEL_PATH.read_bytes()).hexdigest() if MODEL_PATH.exists() else None
    report={'at':datetime.now(timezone.utc).isoformat(),'credentials_configured':bool(config.cdse_client_id and config.cdse_client_secret),'model_integrity':digest==MODEL_SHA256,'model_sha256':digest,'checks':checks,'scope':'GET transport and local model installation/integrity checks. Auth transport HTTP200/405 is not a successful client-credentials exchange; health is not provider readiness.'}
    output.write_text(json.dumps(report,indent=2)+'\n')

if __name__=='__main__':
    parser=argparse.ArgumentParser(description=__doc__);parser.add_argument('--output',type=Path,required=True);parser.add_argument('--authenticate',action='store_true');args=parser.parse_args();asyncio.run(main(args.output,args.authenticate))
