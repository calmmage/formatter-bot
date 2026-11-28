"""Frame a Telegram video note (кружок) before publishing it.

The frame itself is app/renderers/circle_frame.py, a Pillow + ffmpeg port of the Apple Photos
export overlay (video-circles/border-overlay.swift). It is run as a script, exactly the way it
was checked against the original: `python circle_frame.py in.mp4 out.mp4`.
"""

import asyncio
import hashlib
import subprocess
import sys
import tempfile
from collections import OrderedDict
from pathlib import Path
from typing import Optional

from loguru import logger

FRAME_SCRIPT = Path(__file__).with_name("circle_frame.py")
_cache: "OrderedDict[str, bytes]" = OrderedDict()  # source sha256 -> framed mp4, small LRU
_CACHE_SIZE = 16


def _frame_sync(data: bytes, timeout: int) -> Optional[bytes]:
    with tempfile.TemporaryDirectory(prefix="circle-") as tmp:
        src, dst = Path(tmp) / "in.mp4", Path(tmp) / "out.mp4"
        src.write_bytes(data)
        r = subprocess.run([sys.executable, str(FRAME_SCRIPT), str(src), str(dst)],
                           capture_output=True, text=True, timeout=timeout)
        if r.returncode != 0 or not dst.exists() or dst.stat().st_size == 0:
            logger.warning(f"circle frame failed (exit {r.returncode}): {r.stderr[-400:]}")
            return None
        return dst.read_bytes()


async def frame_video_note(data: bytes, timeout: int = 180) -> bytes:
    """Return the framed video note, or the original bytes if framing is unavailable or fails."""
    if not FRAME_SCRIPT.exists():
        logger.warning("circle_frame.py missing: publishing the video note unframed")
        return data
    sha = hashlib.sha256(data).hexdigest()
    if sha in _cache:
        _cache.move_to_end(sha)
        return _cache[sha]
    try:
        framed = await asyncio.to_thread(_frame_sync, data, timeout)
    except Exception as e:
        logger.warning(f"circle frame error: {type(e).__name__}: {e}")
        framed = None
    if not framed:
        return data
    _cache[sha] = framed
    while len(_cache) > _CACHE_SIZE:
        _cache.popitem(last=False)
    return framed
