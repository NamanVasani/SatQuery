"""Small real-provider image audit; preserves individual source PNGs and metadata."""
import asyncio
import json
from pathlib import Path
from time import perf_counter

import httpx
from rasterio.io import MemoryFile


async def main():
    output = Path('qa-output/varied-scenes-expanded-20261116-v2')
    output.mkdir(parents=True, exist_ok=True)
    cases = {
        'Gir vegetation': (70.80, 21.10, 70.81, 21.11, 0, '2025-01-01', '2025-03-31'),
        'Mumbai monsoon': (72.87, 19.07, 72.88, 19.08, -1, '2025-07-01', '2025-07-31'),
        'Coastal water': (72.80, 18.90, 72.81, 18.91, 0, '2025-01-01', '2025-03-31'),
    }
    rows = []
    async with httpx.AsyncClient(base_url='http://127.0.0.1:8004', timeout=120, trust_env=False) as client:
        for name, (west, south, east, north, scene_position, date_from, date_to) in cases.items():
            body = dict(west=west, south=south, east=east, north=north, date_from=date_from, date_to=date_to, max_cloud_cover=100)
            row = {'place': name}
            started = perf_counter()
            try:
                search = await client.post('/api/satellite/search', json=body)
                search.raise_for_status()
                scenes = search.json()
                if not scenes:
                    row['error'] = 'No scene in date window'
                else:
                    scene = scenes[scene_position]
                    row.update(scene=scene['id'], cloud_cover=scene['cloud_cover'])
                    response = await client.post('/api/satellite/image', json={**body, 'width': 512, 'height': 512, 'scene_id': scene['id']})
                    response.raise_for_status()
                    with MemoryFile(response.content) as memory, memory.open() as raster:
                        alpha = raster.read(4)
                        row.update(width=raster.width, height=raster.height, bands=raster.count, valid_fraction=round(float((alpha > 0).mean()), 4))
                    (output / f'{name.lower().replace(" ", "-")}.png').write_bytes(response.content)
                    row.update(scene=scene['id'], cloud_cover=scene['cloud_cover'], provenance=json.loads(response.headers['X-SatQuery-Provenance'])['raster_sha256'])
            except (httpx.HTTPError, ValueError, KeyError) as exc:
                row['error'] = type(exc).__name__
                if isinstance(exc, httpx.HTTPStatusError):
                    row.update(status=exc.response.status_code, detail=exc.response.json().get('detail'))
            row['seconds'] = round(perf_counter()-started, 2)
            rows.append(row)
            (output / 'report.json').write_text(json.dumps(rows, indent=2))
            print(row, flush=True)


if __name__ == '__main__':
    asyncio.run(main())
