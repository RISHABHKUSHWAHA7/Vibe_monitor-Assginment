# Traffic simulator. Run inside docker Compose network via `docker-compose run --rm app python simulate.py`
import asyncio
import aiohttp
import random
import sys

DATA_ENDPOINT = "http://app:8000/api/data"
ERR = "http://app:8000/error"

async def hit(session, url, i):
    try:
        async with session.get(url, timeout=15) as resp:
            txt = await resp.text()
            print(f"[{i}] {url} -> {resp.status} len={len(txt)}")
    except Exception as e:
        print(f"[{i}] ERROR {url} -> {e}")

async def worker(name, queue, session):
    while not queue.empty():
        i, url = await queue.get()
        await hit(session, url, i)
        await asyncio.sleep(random.uniform(0.01, 0.12))
        queue.task_done()

async def main(concurrency=20, total=200):
    q = asyncio.Queue()
    for i in range(total):
        url = DATA_ENDPOINT if random.random() > 0.12 else ERR
        q.put_nowait((i, url))
    async with aiohttp.ClientSession() as session:
        workers = [asyncio.create_task(worker(f"w{i}", q, session)) for i in range(concurrency)]
        await q.join()
        for w in workers:
            w.cancel()

if __name__ == "__main__":
    concurrency = int(sys.argv[1]) if len(sys.argv) > 1 else 20
    total = int(sys.argv[2]) if len(sys.argv) > 2 else 400
    asyncio.run(main(concurrency, total))
