"""Ragnarok SPR codec (indexed palette frames).

Decode is a port of tools/grf/lib/spr.js / ozro-webcli Sprite loader.
Encode writes SPR v2.1 (0x201) indexed frames + 256-color palette.
RGBA image frames (rare) are detected on decode but not rewritten yet.
"""

from __future__ import annotations

from dataclasses import dataclass


@dataclass(frozen=True)
class SprFrame:
    width: int
    height: int
    indices: bytes


@dataclass(frozen=True)
class Spr:
    version: int
    frames: list[SprFrame]
    palette: list[tuple[int, int, int, int]]  # RGBA
    rgba_count: int = 0


def parse_spr(data: bytes) -> Spr:
    if len(data) < 6 or data[0:2] != b"SP":
        raise ValueError("Invalid SPR signature")

    version = int.from_bytes(data[2:4], "little")
    offset = 4
    indexed_count = int.from_bytes(data[offset : offset + 2], "little")
    offset += 2
    rgba_count = 0
    if version >= 0x200:
        rgba_count = int.from_bytes(data[offset : offset + 2], "little")
        offset += 2

    frames: list[SprFrame] = []
    for _ in range(indexed_count):
        width = int.from_bytes(data[offset : offset + 2], "little")
        offset += 2
        height = int.from_bytes(data[offset : offset + 2], "little")
        offset += 2
        indices = bytearray(width * height)

        if version >= 0x201:
            size = int.from_bytes(data[offset : offset + 2], "little")
            offset += 2
            end = offset + size
            p = 0
            while offset < end and p < len(indices):
                c = data[offset]
                offset += 1
                if c == 0x00:
                    run = data[offset]
                    offset += 1
                    for _ in range(run):
                        if p >= len(indices):
                            break
                        indices[p] = 0
                        p += 1
                else:
                    indices[p] = c
                    p += 1
        else:
            chunk = data[offset : offset + width * height]
            indices[: len(chunk)] = chunk
            offset += width * height

        frames.append(SprFrame(width, height, bytes(indices)))

    # Skip RGBA image frames if present (not used by NPC palette workflow).
    if rgba_count:
        for _ in range(rgba_count):
            if offset + 4 > len(data) - 1024:
                break
            width = int.from_bytes(data[offset : offset + 2], "little")
            height = int.from_bytes(data[offset + 2 : offset + 4], "little")
            offset += 4
            offset += width * height * 4

    pal_off = len(data) - 1024
    palette: list[tuple[int, int, int, int]] = []
    for i in range(256):
        o = pal_off + i * 4
        r, g, b, a = data[o], data[o + 1], data[o + 2], data[o + 3]
        palette.append((r, g, b, a))

    return Spr(version=version, frames=frames, palette=palette, rgba_count=rgba_count)


def encode_rle(indices: bytes) -> bytes:
    """SPR v2.1 RLE: 0x00 + count for transparent runs; other bytes literal."""
    out = bytearray()
    i = 0
    n = len(indices)
    while i < n:
        c = indices[i]
        if c == 0:
            count = 0
            while i < n and indices[i] == 0 and count < 255:
                count += 1
                i += 1
            out.append(0)
            out.append(count)
        else:
            out.append(c)
            i += 1
    return bytes(out)


def build_spr(
    frames: list[SprFrame],
    palette: list[tuple[int, int, int, int]],
    *,
    version: int = 0x201,
) -> bytes:
    """Build an indexed-only SPR (rgba_count = 0)."""
    if version < 0x201:
        raise ValueError("encode only supports SPR >= 0x201")
    if len(palette) != 256:
        raise ValueError(f"palette must have 256 entries, got {len(palette)}")
    if not frames:
        raise ValueError("SPR needs at least one indexed frame")

    for i, frame in enumerate(frames):
        expected = frame.width * frame.height
        if len(frame.indices) != expected:
            raise ValueError(
                f"frame {i}: indices length {len(frame.indices)} != {expected}"
            )
        if frame.width <= 0 or frame.height <= 0:
            raise ValueError(f"frame {i}: invalid size {frame.width}x{frame.height}")
        if any(b > 255 for b in frame.indices):
            raise ValueError(f"frame {i}: index out of range")

    rle_frames = [(f.width, f.height, encode_rle(f.indices)) for f in frames]
    # Header: SP + ver + indexed_count + rgba_count
    size = 8
    for _w, _h, rle in rle_frames:
        size += 6 + len(rle)
    size += 1024

    out = bytearray(size)
    out[0:2] = b"SP"
    out[2] = version & 0xFF
    out[3] = (version >> 8) & 0xFF
    out[4:6] = len(frames).to_bytes(2, "little")
    out[6:8] = (0).to_bytes(2, "little")  # rgba_count

    offset = 8
    for width, height, rle in rle_frames:
        if len(rle) > 0xFFFF:
            raise ValueError(f"RLE frame too large ({len(rle)} bytes)")
        out[offset : offset + 2] = width.to_bytes(2, "little")
        out[offset + 2 : offset + 4] = height.to_bytes(2, "little")
        out[offset + 4 : offset + 6] = len(rle).to_bytes(2, "little")
        offset += 6
        out[offset : offset + len(rle)] = rle
        offset += len(rle)

    pal_off = size - 1024
    for i, (r, g, b, a) in enumerate(palette):
        o = pal_off + i * 4
        out[o] = r & 0xFF
        out[o + 1] = g & 0xFF
        out[o + 2] = b & 0xFF
        out[o + 3] = a & 0xFF

    return bytes(out)


def frame_to_rgba(frame: SprFrame, palette: list[tuple[int, int, int, int]]) -> bytes:
    out = bytearray(frame.width * frame.height * 4)
    for i, idx in enumerate(frame.indices):
        r, g, b, a = palette[idx]
        o = i * 4
        out[o] = r
        out[o + 1] = g
        out[o + 2] = b
        out[o + 3] = 0 if idx == 0 else (a or 255)
    return bytes(out)


def pick_preview_frame(spr: Spr) -> SprFrame | None:
    """Same rule as the old builder: prefer frame 0, else first non-empty."""
    if not spr.frames:
        return None
    frame = spr.frames[0]
    if frame.width > 0 and frame.height > 0:
        return frame
    for candidate in spr.frames:
        if candidate.width > 0 and candidate.height > 0:
            return candidate
    return None
