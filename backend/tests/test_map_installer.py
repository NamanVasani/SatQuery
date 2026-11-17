"""Optional real PBF->SQLite builder checks; no network or operator cache."""
import hashlib
import importlib.util
import json
from pathlib import Path
from types import SimpleNamespace
import pytest
from app import local_osm
from app.models import InfrastructureFeaturesRequest

ROOT=Path(__file__).resolve().parents[2]
spec=importlib.util.spec_from_file_location('map_setup',ROOT/'scripts/setup_maps.py')
setup=importlib.util.module_from_spec(spec);spec.loader.exec_module(setup)

def test_source_urls_cannot_share_an_unrelated_coverage_cache(tmp_path):
    first='https://download.geofabrik.de/asia/example.poly'
    second='https://download.geofabrik.de/europe/example.poly'
    assert setup.source_path(tmp_path,first)!=setup.source_path(tmp_path,second)
    assert setup.source_path(tmp_path,setup.DEFAULT_POLY)==tmp_path/'coverage.poly'

def test_real_pbf_builder_query_and_preserved_atomic_replacement(tmp_path,monkeypatch):
    osmium=pytest.importorskip('osmium',reason='Optional builder needs requirements-maps.txt')
    pbf=tmp_path/'sample.osm.pbf';header=osmium.io.Header();header.set('osmosis_replication_timestamp','2026-11-03T21:24:23Z')
    with osmium.SimpleWriter(pbf,header=header) as writer:
        writer.add_node(osmium.osm.mutable.Node(id=1,location=(72.555,23.025),tags={'amenity':'hospital','name':'Real parser fixture'}))
        writer.add_node(osmium.osm.mutable.Node(id=2,location=(72.554,23.024)))
        writer.add_node(osmium.osm.mutable.Node(id=3,location=(72.556,23.024)))
        writer.add_node(osmium.osm.mutable.Node(id=4,location=(72.556,23.026)))
        writer.add_way(osmium.osm.mutable.Way(id=5,nodes=[2,3,4,2],tags={'building':'yes'}))
    poly=tmp_path/'sample.poly';poly.write_text('sample\n1\n70 20\n75 20\n75 25\n70 25\n70 20\nEND\nEND\n')
    target=tmp_path/'streets.sqlite';args=SimpleNamespace(output=target,report=tmp_path/'build.json',name='Parser test snapshot',pbf_url='https://download.geofabrik.de/test.osm.pbf')
    setup.build(args,pbf,poly)
    report=json.loads(args.report.read_text());assert report['counts']['nodes']==1 and report['counts']['ways']==1
    assert report['source_sha256']==hashlib.sha256(pbf.read_bytes()).hexdigest()
    monkeypatch.setattr(local_osm,'MAP_INDEX_PATH',target)
    payload,metadata=local_osm.local_elements(InfrastructureFeaturesRequest(west=72.55,south=23.02,east=72.56,north=23.03))
    assert {e['type'] for e in payload['elements']}=={'node','way'}
    original=target.read_bytes();args.name='Replacement test snapshot';setup.build(args,pbf,poly)
    backups=list(tmp_path.glob('streets.previous-*.sqlite'))
    assert len(backups)==1 and backups[0].read_bytes()==original
    assert local_osm.local_elements(InfrastructureFeaturesRequest(west=72.55,south=23.02,east=72.56,north=23.03))[1]['name']==args.name
    assert not list(tmp_path.glob('*.node-locations.tmp'))
