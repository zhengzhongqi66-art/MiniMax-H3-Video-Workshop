"""RH runtime helpers: annotated files, NFS pool, no default-executor disk I/O."""
from __future__ import annotations

import asyncio
import os
from concurrent.futures import ThreadPoolExecutor
from functools import partial

_POOL = ThreadPoolExecutor(max_workers=4, thread_name_prefix="h3wb-nfs")
_PREVIEW_POOL = ThreadPoolExecutor(max_workers=2, thread_name_prefix="h3wb-preview")


def is_rh_runtime() -> bool:
    return bool((os.environ.get("COMFYUI_TARGET") or "").strip())


async def run_nfs_io(func, *args, timeout=60):
    """Blocking input/output work. Timeout is not retried."""
    import server
    runner = getattr(server, "_run_nfs_io", None)
    if runner is not None:
        return await runner(func, *args, timeout=timeout)
    loop = asyncio.get_running_loop()
    return await asyncio.wait_for(loop.run_in_executor(_POOL, partial(func, *args)), timeout=timeout)


async def run_preview_io(func, *args, timeout=30):
    """Transcode preview. Dedicated pool, not the NFS pool and not the default pool."""
    loop = asyncio.get_running_loop()
    return await asyncio.wait_for(
        loop.run_in_executor(_PREVIEW_POOL, partial(func, *args)),
        timeout=timeout,
    )
