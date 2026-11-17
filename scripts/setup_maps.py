"""Build a dated, local OSM street-feature index from a public regional extract.

No download occurs on API requests. Existing indexes and extracts are preserved.
Default source covers Ahmedabad and India's Western Zone; coverage is explicit.
"""
import argparse
import asyncio
import hashlib
import json
import os
import resource
import sqlite3
import sys
import time
from datetime import datetime,timezone
from pathlib import Path
import httpx

ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT/'backend'))
from app.local_osm import APPLICATION_ID,MAP_INDEX_PATH,parse_poly,covers_bbox

DEFAULT_URL='https://download.geofabrik.de/asia/india/western-zone-261103.osm.pbf'
DEFAULT_POLY='https://download.geofabrik.de/asia/india/western-zone.poly'

def source_path(cache,url):
    # Keep the already installed default sources; other regions/URLs must not
    # reuse their coverage polygon or collide on a shared basename.
    if url==DEFAULT_URL:return cache/Path(url).name
    if url==DEFAULT_POLY:return cache/'coverage.poly'
    return cache/(hashlib.sha256(url.encode()).hexdigest()[:20]+'-'+Path(url).name)

async def download(url,path,limit):
    if not url.startswith('https://download.geofabrik.de/'):raise ValueError('Only public Geofabrik HTTPS extracts are supported by this installer')
    async with httpx.AsyncClient(timeout=httpx.Timeout(30,connect=10),headers={'User-Agent':'SatQuery-AI/0.1 (local regional map installer)'}) as client:
        if path.exists():
            print('Reusing local source',path,flush=True);return
        partial=path.with_suffix(path.suffix+'.download')
        async with asyncio.timeout(300),client.stream('GET',url) as response:
            response.raise_for_status()
            if int(response.headers.get('content-length',0))>limit:raise ValueError('Extract exceeds download budget')
            count=0;next_log=16*1024*1024
            with partial.open('wb') as stream:
                async for chunk in response.aiter_bytes(1024*1024):
                    count+=len(chunk)
                    if count>limit:raise ValueError('Extract exceeds download budget')
                    stream.write(chunk)
                    if count>=next_log:print('Downloaded',round(count/1024**2),'MiB',flush=True);next_log+=16*1024*1024
        partial.replace(path)

def build(args,pbf,poly):
    try:import osmium
    except ImportError as exc:raise RuntimeError('Install backend/requirements-maps.txt before building the optional map index') from exc
    started=time.monotonic()
    with pbf.open('rb') as source:digest=hashlib.file_digest(source,'sha256').hexdigest()
    coverage=parse_poly(poly.read_text())
    with osmium.io.Reader(str(pbf)) as reader:
        header=reader.header();stamp=header.get('osmosis_replication_timestamp')
    if not stamp:raise ValueError('OSM extract has no dataset update timestamp')
    date=datetime.fromisoformat(stamp.replace('Z','+00:00'))
    if date.tzinfo is None or date>datetime.now(timezone.utc):raise ValueError('Invalid extract timestamp')
    target=args.output;target.parent.mkdir(parents=True,exist_ok=True)
    temporary=target.with_suffix('.building-'+datetime.now().strftime('%Y%m%dT%H%M%S%f')+'.sqlite')
    db=sqlite3.connect(temporary)
    db.executescript(f'pragma application_id={APPLICATION_ID}; pragma journal_mode=OFF; create table metadata(key text primary key,value text not null); create table elements(id integer primary key,payload text not null); create virtual table feature_bounds using rtree(id,min_lon,max_lon,min_lat,max_lat);')
    factory=osmium.geom.GeoJSONFactory();counts={'nodes':0,'ways':0,'relations':0,'invalid_geometries':0};rowid=0
    def tags_of(obj):return {tag.k:tag.v for tag in obj.tags}
    def wanted(tags,way=False):return bool(tags.get('building') not in (None,'no') or any(key in tags for key in ('shop','amenity','healthcare')) or way and 'highway' in tags)
    def insert(element,points):
        nonlocal rowid
        if not points:return
        xs=[p[0] for p in points];ys=[p[1] for p in points];rowid+=1
        db.execute('insert into elements values(?,?)',(rowid,json.dumps(element,separators=(',',':'))));db.execute('insert into feature_bounds values(?,?,?,?,?)',(rowid,min(xs),max(xs),min(ys),max(ys)))
        if rowid%10000==0:db.commit();print('Indexed',rowid,'features',flush=True)
    class Handler(osmium.SimpleHandler):
        def node(self,n):
            tags=tags_of(n)
            if wanted(tags) and n.location.valid():
                insert({'type':'node','id':n.id,'lat':n.location.lat,'lon':n.location.lon,'tags':tags},[[n.location.lon,n.location.lat]]);counts['nodes']+=1
        def way(self,w):
            tags=tags_of(w)
            if not wanted(tags,way=True):return
            try:
                coordinates=json.loads(factory.create_linestring(w))['coordinates']
                insert({'type':'way','id':w.id,'tags':tags,'geometry':[{'lon':lon,'lat':lat} for lon,lat in coordinates]},coordinates);counts['ways']+=1
            except (RuntimeError,ValueError):counts['invalid_geometries']+=1
        def area(self,a):
            if a.from_way():return
            tags=tags_of(a)
            if not wanted(tags):return
            try:
                geometry=json.loads(factory.create_multipolygon(a));points=[]
                def walk(value):
                    if len(value)>=2 and isinstance(value[0],(int,float)):points.append(value)
                    else:
                        for item in value:walk(item)
                walk(geometry['coordinates'])
                lon=(min(p[0] for p in points)+max(p[0] for p in points))/2;lat=(min(p[1] for p in points)+max(p[1] for p in points))/2
                insert({'type':'relation','id':a.orig_id(),'tags':tags,'center':{'lon':lon,'lat':lat}},points);counts['relations']+=1
            except (RuntimeError,ValueError):counts['invalid_geometries']+=1
    location_index=temporary.with_suffix('.node-locations.tmp')
    try:
        Handler().apply_file(str(pbf),locations=True,idx='sparse_file_array,'+str(location_index))
        metadata={'format_version':1,'name':args.name,'source_url':args.pbf_url,'source_sha256':digest,'source_updated_at':stamp,'coverage':coverage,'coverage_poly_sha256':hashlib.sha256(poly.read_bytes()).hexdigest(),'license':'ODbL-1.0','attribution':'© OpenStreetMap contributors; extract by Geofabrik','built_at':datetime.now(timezone.utc).isoformat(),'counts':counts}
        db.executemany('insert into metadata values(?,?)',[(k,json.dumps(v)) for k,v in metadata.items()]);db.commit()
        if db.execute('pragma integrity_check').fetchone()[0]!='ok':raise ValueError('Index integrity check failed')
        db.close()
        if target.exists():os.link(target,target.with_suffix('.previous-'+datetime.now().strftime('%Y%m%dT%H%M%S%f')+'.sqlite'))
        temporary.replace(target)
    finally:
        db.close()
        if location_index.exists():location_index.unlink() # disposable index created by this invocation
    with target.open('rb') as source:index_sha=hashlib.file_digest(source,'sha256').hexdigest()
    report={**metadata,'index_sha256':index_sha,'index_bytes':target.stat().st_size,'build_seconds':time.monotonic()-started,'peak_process_rss_mib':resource.getrusage(resource.RUSAGE_SELF).ru_maxrss/(1024**2 if sys.platform=='darwin' else 1024),'coverage_examples':{'Ahmedabad':covers_bbox(coverage,[72.57,23.02,72.58,23.03]),'London':covers_bbox(coverage,[-.13,51.5,-.12,51.51])}}
    args.report.parent.mkdir(parents=True,exist_ok=True);args.report.write_text(json.dumps(report,indent=2)+'\n');print(json.dumps({k:v for k,v in report.items() if k!='coverage'},indent=2))

async def main(args):
    cache=args.output.parent/'sources';cache.mkdir(parents=True,exist_ok=True)
    pbf=source_path(cache,args.pbf_url);poly=source_path(cache,args.poly_url)
    await download(args.pbf_url,pbf,512*1024*1024);await download(args.poly_url,poly,2*1024*1024)
    build(args,pbf,poly)

if __name__=='__main__':
    p=argparse.ArgumentParser(description=__doc__);p.add_argument('--pbf-url',default=DEFAULT_URL);p.add_argument('--poly-url',default=DEFAULT_POLY);p.add_argument('--name',default='Western Zone, India — Geofabrik OSM snapshot');p.add_argument('--output',type=Path,default=MAP_INDEX_PATH);p.add_argument('--report',type=Path,required=True);asyncio.run(main(p.parse_args()))
