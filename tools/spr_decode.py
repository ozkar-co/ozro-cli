#!/usr/bin/env python3
"""Decompile a Ragnarok .spr into an editable workdir (+ optional .act copy).

Layout:
  <out>/
    spr.json          metadata for spr_encode.py
    palette.json      256 RGBA entries (index 0 = transparent)
    palette.png       16×16 swatch
    frames/000.png …  indexed PNG (mode P; index 0 = transparent)
    source.spr        original bytes (reference)
    source.act        optional donor ACT (unchanged on encode)

Does NOT touch any GRF. Recompile with tools/spr_encode.py.
"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

from PIL import Image

sys.path.insert(0, str(Path(__file__).resolve().parent))
from atlas.spr import parse_spr  # noqa: E402

WORKDIR_FORMAT = "ozro-spr-workdir"
WORKDIR_VERSION = 1


def _stem_of(path: Path) -> str:
    name = path.name
    if name.lower().endswith(".spr"):
        return name[:-4]
    return path.stem


def decode(
    spr_path: Path,
    out_dir: Path,
    *,
    act_path: Path | None = None,
    suggested_stem: str | None = None,
) -> Path:
    data = spr_path.read_bytes()
    spr = parse_spr(data)

    if spr.rgba_count:
        print(
            f"warning: source has {spr.rgba_count} RGBA image frame(s); "
            "encode currently supports indexed frames only",
            file=sys.stderr,
        )

    out_dir.mkdir(parents=True, exist_ok=True)
    frames_dir = out_dir / "frames"
    frames_dir.mkdir(exist_ok=True)

    (out_dir / "source.spr").write_bytes(data)

    if act_path is None:
        sibling = spr_path.with_suffix(".act")
        if sibling.is_file():
            act_path = sibling
    if act_path is not None:
        if not act_path.is_file():
            raise FileNotFoundError(f"ACT not found: {act_path}")
        (out_dir / "source.act").write_bytes(act_path.read_bytes())

    palette_json = [
        {"index": i, "rgba": [r, g, b, a]}
        for i, (r, g, b, a) in enumerate(spr.palette)
    ]
    (out_dir / "palette.json").write_text(
        json.dumps(palette_json, indent=2) + "\n", encoding="utf-8"
    )

    swatch = Image.new("RGBA", (16 * 8, 16 * 8))
    for i, (r, g, b, a) in enumerate(spr.palette):
        x, y = (i % 16) * 8, (i // 16) * 8
        color = (r, g, b, 0 if i == 0 else (a or 255))
        for dy in range(8):
            for dx in range(8):
                swatch.putpixel((x + dx, y + dy), color)
    swatch.save(out_dir / "palette.png")

    # Canonical editables are indexed (mode P) PNGs so recompile is lossless
    # even when several palette slots share the same RGB.
    pal_bytes = bytearray()
    for r, g, b, _a in spr.palette:
        pal_bytes.extend((r, g, b))

    frame_meta = []
    for i, frame in enumerate(spr.frames):
        rel = f"frames/{i:03d}.png"
        indexed = Image.frombytes("P", (frame.width, frame.height), frame.indices)
        indexed.putpalette(bytes(pal_bytes))
        # Keep index 0 visually empty in editors that respect transparency.
        indexed.info["transparency"] = 0
        indexed.save(out_dir / rel)
        frame_meta.append(
            {
                "index": i,
                "file": rel,
                "width": frame.width,
                "height": frame.height,
            }
        )

    stem = _stem_of(spr_path)
    out_stem = suggested_stem or f"ozro_{stem}"
    meta = {
        "format": WORKDIR_FORMAT,
        "version": WORKDIR_VERSION,
        "source": {
            "spr": str(spr_path.resolve()),
            "act": str(act_path.resolve()) if act_path else None,
            "stem": stem,
        },
        "spr": {
            "version": spr.version,
            "version_hex": f"0x{spr.version:04x}",
            "indexed_frame_count": len(spr.frames),
            "rgba_frame_count": spr.rgba_count,
            "frames": frame_meta,
        },
        "palette": {
            "file": "palette.json",
            "swatch": "palette.png",
            "transparent_index": 0,
            "size": 256,
        },
        "artifacts": {
            "source_spr": "source.spr",
            "source_act": "source.act" if act_path else None,
        },
        "output": {
            "suggested_stem": out_stem,
            "suggested_spr": f"{out_stem}.spr",
            "suggested_act": f"{out_stem}.act",
        },
        "validation": {
            "require_exact_frame_size": True,
            "require_palette_match": True,
            "transparent_index": 0,
            "alpha_transparent_max": 16,
            "reject_unknown_rgb": True,
        },
        "edit_hints": [
            "Edit frames/NNN.png in GIMP as INDEXED (mode P).",
            "Keep Image → Mode → Indexed when saving; do not convert to RGB.",
            "Index 0 is transparent. Recolor by swapping palette colors or painting with existing indices.",
            "Do not resize frames; width/height are locked in spr.json.",
            "Keep the same frame count and order.",
            "palette.json is the palette authority (encode checks mode-P indices against it).",
            "Recompile: python3 tools/spr_encode.py --work <dir> --out <new.spr> [--copy-act]",
            "GRF overwrite/append is a separate step (grf_pack / merge).",
        ],
    }
    (out_dir / "spr.json").write_text(
        json.dumps(meta, indent=2) + "\n", encoding="utf-8"
    )
    return out_dir


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--spr", type=Path, required=True, help="source .spr file")
    ap.add_argument(
        "--act",
        type=Path,
        default=None,
        help="optional .act donor (default: sibling of --spr if present)",
    )
    ap.add_argument(
        "--out",
        type=Path,
        default=None,
        help="workdir path (default: tmp/spr_work/<stem>)",
    )
    ap.add_argument(
        "--suggested-stem",
        default=None,
        help="suggested output stem stored in spr.json (e.g. ozro_liora)",
    )
    args = ap.parse_args()

    if not args.spr.is_file():
        print(f"error: SPR not found: {args.spr}", file=sys.stderr)
        return 1

    out = args.out
    if out is None:
        root = Path(__file__).resolve().parents[1]
        out = root / "tmp" / "spr_work" / _stem_of(args.spr)

    try:
        path = decode(
            args.spr,
            out,
            act_path=args.act,
            suggested_stem=args.suggested_stem,
        )
    except Exception as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 1

    print(f"workdir: {path}")
    print(f"meta:    {path / 'spr.json'}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
