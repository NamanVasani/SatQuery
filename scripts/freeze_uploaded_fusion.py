"""Freeze local predictions and source hashes; never open reference labels or submit remotely."""
import argparse
import base64
import hashlib
import json
from datetime import datetime, timezone
from pathlib import Path

import httpx


def main(args):
    optical=args.optical.read_bytes();sar=args.sar.read_bytes();metadata=args.metadata.read_text()
    assert len(optical)+len(sar)<=50*1024*1024,"Combined source limit is 50 MiB"
    sources={"optical_sha256":hashlib.sha256(optical).hexdigest(),"sar_sha256":hashlib.sha256(sar).hexdigest()}
    args.output.mkdir(parents=True,exist_ok=False)
    protocol={"created_at":datetime.now(timezone.utc).isoformat(),"input_sources":sources,
        "metadata_sha256":hashlib.sha256(metadata.encode()).hexdigest(),"script_sha256":hashlib.sha256(Path(__file__).read_bytes()).hexdigest(),
        "reference_labels_opened":False,"submission_status":"Local frozen bundle only; organizer format/authorization and independent scoring still required"}
    (args.output/"protocol.json").write_text(json.dumps(protocol,indent=2))
    with httpx.Client(timeout=150,trust_env=False) as client:
        response=client.post("http://127.0.0.1:8004/api/uploads/geotiff/optical-sar",data={"metadata":metadata},files={
            "optical":(args.optical.name,optical,"image/tiff"),"sar":(args.sar.name,sar,"image/tiff")})
    if response.is_error:
        (args.output/"failure.json").write_text(json.dumps({"status":response.status_code,"detail":response.json()},indent=2))
        response.raise_for_status()
    report=response.json()
    assert report["sources"]==sources,"API input hashes differ from frozen sources"
    raw=base64.b64decode(report["joint_signal_tiff"].split(",",1)[1])
    assert hashlib.sha256(raw).hexdigest()==report["joint_signal_tiff_sha256"]
    (args.output/"prediction.json").write_text(json.dumps(report,indent=2))
    (args.output/"joint-signal.tif").write_bytes(raw)
    manifest={"status":"predictions_frozen_not_accuracy_validated", "method_sha256":report["method_sha256"],
        "files":{p.name:hashlib.sha256(p.read_bytes()).hexdigest() for p in sorted(args.output.iterdir()) if p.is_file()},
        "reference_labels_opened":False,"accuracy":"Unverified; only organizers with hidden references can supply private-set scores"}
    (args.output/"manifest.json").write_text(json.dumps(manifest,indent=2))
    print(json.dumps({"output":str(args.output),"status":manifest["status"],"prediction_sha256":manifest["files"]["prediction.json"]}))


if __name__=="__main__":
    parser=argparse.ArgumentParser(description=__doc__)
    for name in ("optical","sar","metadata","output"):parser.add_argument("--"+name,type=Path,required=True)
    main(parser.parse_args())
