"""Repository inventory and observable completion gates (no secrets read)."""
import argparse
import ast
import json
from pathlib import Path

ROOT=Path(__file__).resolve().parents[1]
CHECKS={
 'home':'Bundled texture/boundaries align; no external calls before consent; consent accept/reject; drag/touch/keyboard/zoom; country/state/city invalid/ambiguous/load error; date line/poles; separate AOI/viewport; eight responsive sizes; attribution/tile failures.',
 'map_details':'Street17+, <=.04deg, date-line split/dedup; real nonempty provider; geometry/categories/escaped popups/source/time/cap5000; cache/retry/cancel; changed location cannot silently reuse old features.',
 'planner':'Fixed local GGUF and no proxy/cloud; DLP secrets/ids/contacts/coords; validated structured output/tools; measured representative routing/year evaluation; ambiguous/adversarial/malformed/unavailable/timeouts; no imagery/uploads/AOI fields; direct tools work independently.',
 'optical':'Real search and selected scene; dates/cloud/size; truecolour NDVI/NDWI/NDBI threshold units; grid, nodata/nonfinite/undefined ratios; valid denominator; SCL4/5/6/7 preserved; no-clear failure; actual contributing mosaic sources separate from catalogue.',
 'change':'Ordered windows, both search/raster pairs; aligned common-valid masks; thresholds/gain/loss/stable/km2; before/after sources; seasons; no overlap/partial failure; complete annual optional ohsome, true zero distinct from missing, mapping date caveat.',
 'radar':'S1GRD IW dualVV/VH in search and process; terrain gamma0; positive linear inputs to10log10; valid masks/render match; source metadata; no scenes/provider failure; direct/planned; threshold proxies only.',
 'landcover':'Real SHA256-pinned ONNX; RGB8 /255 bilinear512; alpha/nodata; classes/valid fractions/alignment; corrupt/missing artifact; off-loop bounded concurrency; licenses; new geographic frozen train/val/test and baselines/candidates; independent-scene uncertainty; preserve weights unless qualified.',
 'uploads':'Local TIFF extension/signature/50MiB; CRS/nonsingular finite transform; bounded dimensions/bands/dtypes/decompression; nodata/alpha/all-invalid; validation+analysis; concurrent/retry/reupload; shared preprocessing; hash/metadata export without plan/satellite contamination.',
 'reports':'Empty/success/failure/partial/crossmode; original AOI/question/settings/start/end; own plan; model/source hash, masks, limitations, trace; analysis vs rendered sources; five actual JSON downloads; immutable result; image failure/objectURL cleanup; singlelatestmemory resets on refresh.',
 'shared':'All8URLs and legacyredirect; history/back/forward/refresh; retained area/settings; busy/duplicate/ref guard; cancel/timeout/late-response; failure->success; repeated tools; fresh session; result module match; a11y/focus/labels/errors/reducedmotion; responsive layouts.',
 'operations_security':'Loopback/hosts/CORS/origin/multipart; securityheaders on errors; malformed provider payloads; exact cache keys/TTL; token expiry+401; size/rate/inference bounds; startup/occupiedport/shutdown/restart; readiness distinct health; fresh npm/Python advisories with exposure; live latency/RSS; no deploy or DB claim.'
}

def inventory():
    routes=[]
    for path in sorted((ROOT/'backend/app').glob('*.py')):
        for node in ast.walk(ast.parse(path.read_text())):
            if not isinstance(node,(ast.FunctionDef,ast.AsyncFunctionDef)):continue
            for d in node.decorator_list:
                if isinstance(d,ast.Call) and isinstance(d.func,ast.Attribute) and d.func.attr in ('get','post') and d.args and isinstance(d.args[0],ast.Constant):routes.append({'method':d.func.attr.upper(),'path':d.args[0].value,'file':str(path.relative_to(ROOT)),'function':node.name})
    files=lambda p:[str(f.relative_to(ROOT)) for f in sorted(ROOT.glob(p)) if f.is_file()]
    return {'pages':files('app/**/page.tsx'),'api':routes,'components':files('components/*.tsx'),'shared_ui':files('components/ui/*.tsx'),'libraries':files('lib/*.ts'),'pipelines':files('backend/app/*.py'),'scripts':files('scripts/*.*'),'providers':['NASA historical Blue Marble; Natural Earth bundled','OSM tiles/Overpass explicit consent; optional Geofabrik ODbL dated regional SQLite/RTree cache','ohsome optional mapping history','CDSE STAC/OAuth/Process','Ollama downloaded local GGUF fixed11434 optional','Deepness ONNX CPU, LandCover.ai licensing'],'dependencies':['Node>=22.13 Vinext/Vite/React/Leaflet/D3; frontend strict3000','Python3.11 FastAPI/httpx/rasterio/NumPy/ONNX; API loopback8004','Optional map builder pyosmium, no runtime downloads, explicit coverage/source date/hash','Model SHA256/integrity installer; no request downloads','CDSE configured credentials, public quota/service availability','In-memory singlelatest session and JSON export; no persistent history','D1/R2 config placeholders; no implemented database']}

if __name__=='__main__':
    parser=argparse.ArgumentParser(description=__doc__);parser.add_argument('--output',type=Path,required=True);args=parser.parse_args();args.output.mkdir(parents=True,exist_ok=True)
    (args.output/'inventory.json').write_text(json.dumps(inventory(),indent=2)+'\n')
    requirements=args.output/'requirements.json'
    if not requirements.exists():requirements.write_text(json.dumps({k:{'acceptance':v,'status':'pending','evidence':[]} for k,v in CHECKS.items()},indent=2)+'\n')
