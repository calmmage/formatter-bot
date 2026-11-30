"""The Telegram-circle frame, ported from the Apple Photos export (Pillow, runs in the container).

Source of truth: projects/p-automations/jobs/video-circles/border-overlay.swift (AppKit, Mac only).
Same geometry: dark diagonal gradient outside a circle of radius 0.497, a paper plane in the lower
left corner, «TELEGRAM» on an arc in the lower right. The circle stays transparent, so the video
underneath is untouched. `frame_video` puts it on a square video note with ffmpeg.
"""

from __future__ import annotations

import math
import subprocess
from pathlib import Path

from PIL import Image, ImageChops, ImageDraw, ImageFilter, ImageFont

TOP_LEFT = (41, 48, 51)  # calibrated (0.12, 0.14, 0.15), measured on the Swift PNG
BOTTOM_RIGHT = (4, 6, 10)  # calibrated (0.025, 0.032, 0.04)
FONTS = (
    "/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf",
    "/System/Library/Fonts/Supplemental/Arial Black.ttf",
    "/System/Library/Fonts/Supplemental/Arial Bold.ttf",
)
# Paper plane in a 24-unit box, y up; ("q", control, end) is a quadratic curve.
PLANE = [(1, 12), (22, 21), ("q", (24, 22), (23, 20)), (19, 2), ("q", (19, 0), (17, 1)),
         (11, 6), (8, 3), (8, 9), (18, 17), (6, 10), (1, 11)]


def _font(px: int) -> ImageFont.FreeTypeFont:
    for path in FONTS:
        if Path(path).exists():
            return ImageFont.truetype(path, px)
    return ImageFont.load_default(px)


def _plane_points(size: int) -> list[tuple[float, float]]:
    k, ox, oy = size * 0.09 / 24, size * 0.047, size * 0.05
    pts, last = [], None
    for p in PLANE:
        if p[0] == "q":
            (cx, cy), (ex, ey) = p[1], p[2]
            for i in range(1, 9):
                t = i / 8
                pts.append(((1 - t) ** 2 * last[0] + 2 * (1 - t) * t * cx + t * t * ex,
                            (1 - t) ** 2 * last[1] + 2 * (1 - t) * t * cy + t * t * ey))
            last = (ex, ey)
        else:
            pts.append(p)
            last = p
    return [(ox + x * k, size - (oy + y * k)) for x, y in pts]


def overlay(size: int) -> Image.Image:
    """RGBA frame of size×size; transparent inside the circle."""
    s = size
    # Gradient along the top-left → bottom-right diagonal.
    down = Image.linear_gradient("L").resize((s, s))
    ramp = ImageChops.add(down, down.transpose(Image.TRANSPOSE), scale=2)
    img = Image.composite(Image.new("RGBA", (s, s), BOTTOM_RIGHT + (255,)),
                          Image.new("RGBA", (s, s), TOP_LEFT + (255,)), ramp)
    hole = Image.new("L", (s * 4, s * 4), 255)
    r = s * 0.497 * 4
    ImageDraw.Draw(hole).ellipse((s * 2 - r, s * 2 - r, s * 2 + r, s * 2 + r), fill=0)
    img.putalpha(hole.resize((s, s), Image.LANCZOS))

    # Plane with a soft black shadow.
    pts = _plane_points(s)
    shadow = Image.new("L", (s, s), 0)
    ImageDraw.Draw(shadow).polygon(pts, fill=255)
    shadow = shadow.filter(ImageFilter.GaussianBlur(max(1, s * 0.012 / 2)))
    black = Image.new("L", (s, s), 0)
    img.alpha_composite(Image.merge("RGBA", (black, black, black, shadow)))
    ImageDraw.Draw(img).polygon(pts, fill=(255, 255, 255, 255))

    # «TELEGRAM» on the arc, baseline outside, letter tops toward the centre.
    font = _font(max(6, round(s * 0.033)))
    box = max(8, round(s * 0.1))
    for i, letter in enumerate("TELEGRAM"):
        a = math.radians(-64.0 + i * 5.4)
        glyph = Image.new("RGBA", (box, box), (0, 0, 0, 0))
        ImageDraw.Draw(glyph).text((box / 2, box / 2), letter, font=font, fill="white", anchor="ms")
        glyph = glyph.rotate(math.degrees(a) + 90, resample=Image.BICUBIC)
        x = s / 2 + s * 0.537 * math.cos(a)
        y = s / 2 - s * 0.537 * math.sin(a)
        img.alpha_composite(glyph, (round(x - box / 2), round(y - box / 2)))
    return img


def frame_video(source: Path, output: Path, *, size: int | None = None) -> Path:
    """Overlay the frame on a square video note; keeps audio, faststart mp4."""
    if size is None:
        size = int(subprocess.check_output(
            ["ffprobe", "-v", "error", "-select_streams", "v:0", "-show_entries", "stream=width",
             "-of", "csv=p=0", str(source)], text=True).strip())
    png = output.with_suffix(".frame.png")
    overlay(size).save(png)
    subprocess.run(
        ["ffmpeg", "-hide_banner", "-loglevel", "error", "-y", "-i", str(source), "-i", str(png),
         "-filter_complex", f"[0:v]scale={size}:{size}[b];[b][1:v]overlay=0:0:format=auto,format=yuv420p[v]",
         "-map", "[v]", "-map", "0:a?", "-c:v", "libx264", "-preset", "veryfast", "-crf", "20",
         "-c:a", "aac", "-movflags", "+faststart", str(output)],
        check=True, timeout=600)
    png.unlink(missing_ok=True)
    return output


if __name__ == "__main__":
    import sys

    if len(sys.argv) == 3 and sys.argv[1].isdigit():
        overlay(int(sys.argv[1])).save(sys.argv[2])
    else:
        frame_video(Path(sys.argv[1]), Path(sys.argv[2]))
