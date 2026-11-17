import hashlib
import importlib.util
from pathlib import Path

import httpx
import pytest

spec=importlib.util.spec_from_file_location("public_acquisition",Path(__file__).resolve().parents[2]/"scripts/acquire_public_benchmarks.py")
module=importlib.util.module_from_spec(spec);spec.loader.exec_module(module)


def test_interrupted_download_resumes_and_verifies_publisher_hash(tmp_path):
    data=b"publisher payload"
    (tmp_path/"images.zip.part").write_bytes(data[:4])
    item={"path":"images.zip","size":len(data),"lfs":{"oid":hashlib.sha256(data).hexdigest()}}
    def reply(request):
        assert request.headers["Range"]=="bytes=4-"
        return httpx.Response(206,content=data[4:],headers={"content-range":f"bytes 4-{len(data)-1}/{len(data)}"})
    with httpx.Client(transport=httpx.MockTransport(reply)) as client:
        result=module.download(client,tmp_path,"https://publisher.example/images.zip",item)
    assert (tmp_path/"images.zip").read_bytes()==data
    assert result["sha256"]==item["lfs"]["oid"]


def test_corrupt_download_never_becomes_verified_cache(tmp_path):
    item={"path":"images.zip","size":3,"lfs":{"oid":"0"*64}}
    with httpx.Client(transport=httpx.MockTransport(lambda request:httpx.Response(200,content=b"bad"))) as client:
        with pytest.raises(ValueError,match="checksum"):
            module.download(client,tmp_path,"https://publisher.example/images.zip",item)
    assert not (tmp_path/"images.zip").exists()
    assert (tmp_path/"images.zip.part").exists()
