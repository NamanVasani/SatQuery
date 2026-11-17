"""Audit installed Python package name/version pairs against public OSV; no code or env uploaded."""
import argparse
import asyncio
import importlib.metadata
import json
from datetime import datetime,timezone
from pathlib import Path
import httpx

async def main(output):
    packages=sorted({(d.metadata['Name'],d.version) for d in importlib.metadata.distributions()})
    queries=[{'package':{'name':name,'ecosystem':'PyPI'},'version':version} for name,version in packages]
    report={'at':datetime.now(timezone.utc).isoformat(),'scope':'Installed backend environment; public OSV name/version query, not a source-code audit','packages':packages}
    try:
        async with httpx.AsyncClient(timeout=30) as client:
            r=await client.post('https://api.osv.dev/v1/querybatch',json={'queries':queries});r.raise_for_status();results=r.json()['results']
            if len(results)!=len(packages):raise ValueError('Incomplete OSV audit')
            report['findings']=[{'name':n,'version':v,'vulnerabilities':x['vulns']} for (n,v),x in zip(packages,results) if x.get('vulns')]
            report['advisories']={}
            for finding in report['findings']:
                for vuln in finding['vulnerabilities']:
                    detail=await client.get('https://api.osv.dev/v1/vulns/'+vuln['id']);detail.raise_for_status()
                    report['advisories'][vuln['id']]=detail.json()
            report['vulnerable_packages']=len(report['findings'])
    except (httpx.HTTPError,ValueError,KeyError) as exc:
        report['error']=type(exc).__name__
        output.write_text(json.dumps(report,indent=2));raise
    output.write_text(json.dumps(report,indent=2)+'\n');print(json.dumps({'packages':len(packages),'vulnerable_packages':report['vulnerable_packages']}))

if __name__=='__main__':
    parser=argparse.ArgumentParser(description=__doc__);parser.add_argument('--output',type=Path,required=True);asyncio.run(main(parser.parse_args().output))
