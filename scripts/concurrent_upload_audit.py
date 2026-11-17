"""Bounded real local API concurrency check using an existing georeferenced fixture."""
import asyncio
import hashlib
import json
import time
from pathlib import Path
import httpx

async def main():
    source = Path('qa-output/live-audit-final-20261115/source.tif').read_bytes()
    async with httpx.AsyncClient(base_url='http://127.0.0.1:8004', timeout=30, trust_env=False) as client:
        async def one(index):
            start = time.perf_counter()
            response = await client.post('/api/uploads/geotiff/analyze', files={'file': ('source.tif', source, 'image/tiff')})
            row = {'request': index, 'status': response.status_code, 'seconds': round(time.perf_counter()-start, 3)}
            if response.is_success:
                result = response.json()
                row['source_sha256'] = result['source_sha256']
                row['fractions'] = [item['fraction'] for item in result['classes']]
            return row
        rows = await asyncio.gather(*(one(i) for i in range(5)))
    assert all(row['status'] == 200 and row['source_sha256'] == hashlib.sha256(source).hexdigest() for row in rows), rows
    assert all(row['fractions'] == rows[0]['fractions'] for row in rows), rows
    path = Path('qa-output/concurrent-upload-20261116.json')
    path.write_text(json.dumps({'scope': 'Five concurrent local GeoTIFF uploads using one source; no satellite-provider load claim', 'requests': rows}, indent=2))
    print(json.dumps(rows))

if __name__ == '__main__':
    asyncio.run(main())
