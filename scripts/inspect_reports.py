"""Inspect actual downloaded JSON/PNG evidence without additional provider work."""
import argparse,base64,hashlib,json,struct
from pathlib import Path

def sha(data):return hashlib.sha256(data).hexdigest()
def inspect(source,output):
    checks=[]
    for mode in ('current','change','sar','landcover','uploads'):
        path=source/(mode+'-report.json');report=json.loads(path.read_text())
        assert report['started_at']<=report['completed_at']<=report['generated_at']
        assert report['execution_trace'] and report['query']
        images={}
        for name,uri in report['rendered_images'].items():
            assert uri.startswith('data:image/png;base64,')
            data=base64.b64decode(uri.split(',',1)[1],validate=True)
            assert data[:8]==b'\x89PNG\r\n\x1a\n'
            width,height=struct.unpack('>II',data[16:24]);assert width>0 and height>0
            images[name]=dict(sha256=sha(data),bytes=len(data),width=width,height=height)
            (output/(mode+'-'+name+'.png')).write_bytes(data)
        if mode in ('landcover','uploads'):
            model=report['model_landcover_analysis']
            assert model['model_sha256']=='3c82806dfe6a582ba26642427ef5533595981ec2bb6d4d3a3c4a3f06ac4753c4'
            assert images['image']['sha256']==model['preview_sha256'] and images['evidence']['sha256']==model['mask_sha256']
            assert report['rendered_images']['image']==model['preview_png'] and report['rendered_images']['evidence']==model['mask_png']
            assert abs(sum(c['fraction'] for c in model['classes'])-1)<.001
            assert model['limitations'] and 'confidence' not in model
            if mode=='uploads':
                assert model['source_sha256']==sha((source/'source.tif').read_bytes())
                assert report['scene'] is None and not report['rendered_image_sources'] and report['question_plan'] is None
            else:
                raw=report['rendered_image_sources']['Image']
                assert raw['raster_sha256']==model['source_sha256'] and raw['sources']
                assert 'raw RGB input' in raw['description']
        else:
            for name,provenance in report['rendered_image_sources'].items():
                key='image' if name=='Radar' else name.lower()
                assert provenance['sources'] and provenance['raster_sha256']==images[key]['sha256']
            fields={'current':'verified_analysis','change':'verified_change_analysis','sar':'verified_sar_analysis'}
            assert report[fields[mode]]['limitations']
        if mode!='current':assert report['question_plan'] is None
        checks.append(dict(mode=mode,status='passed',report_sha256=sha(path.read_bytes()),images=images))
    output.joinpath('inspection.json').write_text(json.dumps({'scope':'Fresh actual UI downloads; decoded PNGs and source/derived hashes, metadata, plans and model fractions','checks':checks},indent=2)+'\n')
    print(json.dumps(checks,indent=2))

if __name__=='__main__':
    p=argparse.ArgumentParser(description=__doc__);p.add_argument('--source',type=Path,required=True);p.add_argument('--output',type=Path,required=True);args=p.parse_args();args.output.mkdir(parents=True,exist_ok=True);inspect(args.source,args.output)
