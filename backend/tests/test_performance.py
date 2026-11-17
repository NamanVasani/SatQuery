import asyncio
from app.performance import count_processing_call, processing_calls, peak_rss_mib


def test_concurrent_requests_have_independent_raster_counts():
    async def run(n):
        counter = {"raster":0}
        token = processing_calls.set(counter)
        try:
            for _ in range(n):
                count_processing_call()
                await asyncio.sleep(0)
            return counter["raster"]
        finally:
            processing_calls.reset(token)
    async def check():
        assert await asyncio.gather(run(2), run(5)) == [2, 5]
    asyncio.run(check())
    assert peak_rss_mib() > 0
