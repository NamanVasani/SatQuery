"""Read bounded public dataset catalogues, not raster outcomes or credentials."""
import argparse
import asyncio
import json
import xml.etree.ElementTree as ET
from datetime import datetime,timezone
from pathlib import Path
import httpx

async def main(output,prefix='spacenet/SN7_buildings/',spacenet_only=False):
    checks=[]
    urls=[('spacenet7','https://spacenet-dataset.s3.amazonaws.com/',{'list-type':'2','prefix':prefix,'delimiter':'/','max-keys':'100'}),
          ('geofabrik','https://download.geofabrik.de/index-v1-nogeom.json',None)]
    if spacenet_only:urls=urls[:1]
    async with httpx.AsyncClient(timeout=20,headers={'User-Agent':'SatQuery-AI/0.1 (local research data catalogue)'}) as client:
        for name,url,params in urls:
            row={'name':name,'url':url}
            try:
                r=await client.get(url,params=params);row.update(status=r.status_code,bytes=len(r.content))
                if len(r.content)>8*1024*1024:raise ValueError('Catalogue exceeds byte budget')
                if name=='spacenet7' and r.is_success:
                    tree=ET.fromstring(r.content);ns={'s':'http://s3.amazonaws.com/doc/2006-03-01/'}
                    row.update(prefixes=[x.text for x in tree.findall('.//s:CommonPrefixes/s:Prefix',ns)],files=[{'key':x.findtext('s:Key',namespaces=ns),'size':x.findtext('s:Size',namespaces=ns)} for x in tree.findall('s:Contents',ns)])
                elif name=='geofabrik' and r.is_success:
                    data=r.json();row['features']=[f for f in data.get('features',[]) if any(t in str(f.get('properties',{})).lower() for t in ['india','gujarat','western-zone'])]
                else:row['response']=r.text[:500]
            except (httpx.HTTPError,ValueError,ET.ParseError) as exc:row.update(error=type(exc).__name__,detail=str(exc)[:200])
            checks.append(row);print(json.dumps(row),flush=True)
    output.write_text(json.dumps({'at':datetime.now(timezone.utc).isoformat(),'checks':checks},indent=2)+'\n')

if __name__=='__main__':
    p=argparse.ArgumentParser(description=__doc__);p.add_argument('--output',type=Path,required=True);p.add_argument('--prefix',default='spacenet/SN7_buildings/');p.add_argument('--spacenet-only',action='store_true');args=p.parse_args();asyncio.run(main(args.output,args.prefix,args.spacenet_only))
