#!/usr/bin/env python3
"""Recompile an edited SPR workdir into a NEW .spr (optional .act copy).

Reads spr.json + frames/*.png + palette.json produced by spr_decode.py.
Validates palette, transparency, frame sizes and unknown RGB before writing.

Does NOT modify GRFs. Output is always a new file path you choose; packing
into ozro.grf (overwrite vs append) is a separate flow.
"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

from PIL import Image

sys.path.insert(0, str(Path(__file__).resolve().parent))
from atlas.spr import SprFrame, build_spr, parse_spr  # noqa: E402

WORKDIR_FORMAT = "ozro-spr-workdir"


class ValidationError(Exception):
    pass


def _load_palette(work: Path, meta: dict) -> list[tuple[int, int, int, int]]:
    pal_rel = meta.get("palette", {}).get("file", "palette.json")
    pal_path = work / pal_rel
    if not pal_path.is_file():
        raise ValidationError(f"missing palette file: {pal_path}")
    raw = json.loads(pal_path.read_text(encoding="utf-8"))
    if not isinstance(raw, list) or len(raw) != 256:
        raise ValidationError(f"palette.json must list exactly 256 entries, got {len(raw) if isinstance(raw, list) else type(raw)}")

    palette: list[tuple[int, int, int, int]] = [(0, 0, 0, 0)] * 256
    for entry in raw:
        if not isinstance(entry, dict) or "index" not in entry or "rgba" not in entry:
            raise ValidationError("palette entries need {index, rgba:[r,g,b,a]}")
        idx = int(entry["index"])
        rgba = entry["rgba"]
        if idx < 0 or idx > 255:
            raise ValidationError(f"palette index out of range: {idx}")
        if not (isinstance(rgba, list) and len(rgba) == 4):
            raise ValidationError(f"palette[{idx}].rgba must be [r,g,b,a]")
        r, g, b, a = (int(x) & 0xFF for x in rgba)
        palette[idx] = (r, g, b, a)
    return palette


def _rgb_to_index(
    rgb: tuple[int, int, int],
    palette: list[tuple[int, int, int, int]],
    *,
    color_to_index: dict[tuple[int, int, int], int],
) -> int | None:
    """Map opaque RGB to a non-zero palette index. Index 0 is reserved for transparency."""
    if rgb in color_to_index:
        return color_to_index[rgb]
    # Exact match against palette[1..]
    for i in range(1, 256):
        r, g, b, _a = palette[i]
        if (r, g, b) == rgb:
            color_to_index[rgb] = i
            return i
    return None


def _png_to_indices(
    img: Image.Image,
    *,
    width: int,
    height: int,
    palette: list[tuple[int, int, int, int]],
    transparent_index: int,
    alpha_transparent_max: int,
    reject_unknown_rgb: bool,
    require_palette_match: bool,
    frame_label: str,
) -> bytes:
    if img.size != (width, height):
        raise ValidationError(
            f"{frame_label}: size {img.size[0]}x{img.size[1]} != expected {width}x{height}"
        )

    # Canonical path: indexed PNG from spr_decode (lossless; handles duplicate RGBs).
    if img.mode == "P":
        flat = getattr(img, "get_flattened_data", None)
        raw = list(flat()) if callable(flat) else list(img.getdata())
        if len(raw) != width * height:
            raise ValidationError(f"{frame_label}: pixel count mismatch in mode P")
        indices = bytearray()
        for i, idx in enumerate(raw):
            idx = int(idx)
            if idx < 0 or idx > 255:
                raise ValidationError(f"{frame_label}: bad index {idx} at pixel {i}")
            indices.append(idx)

        # If the PNG embeds a palette, RGB for used indices must match palette.json.
        embedded = img.getpalette()
        if embedded is not None and require_palette_match:
            mismatches = []
            used = sorted(set(indices))
            for idx in used:
                if idx == transparent_index:
                    continue
                er, eg, eb = embedded[idx * 3 : idx * 3 + 3]
                pr, pg, pb, _pa = palette[idx]
                if (er, eg, eb) != (pr, pg, pb):
                    mismatches.append(
                        f"idx {idx}: png rgb({er},{eg},{eb}) != palette.json rgb({pr},{pg},{pb})"
                    )
            if mismatches:
                raise ValidationError(
                    f"{frame_label}: palette mismatch vs palette.json "
                    f"({len(mismatches)} index(es)). "
                    + "; ".join(mismatches[:6])
                    + (" …" if len(mismatches) > 6 else "")
                    + ". Edit palette.json too, or restore indexed colors."
                )
        return bytes(indices)

    # RGB/RGBA fallback (lossy if palette has duplicate RGBs). Prefer mode P.
    rgba = img.convert("RGBA")
    flat = getattr(rgba, "get_flattened_data", None)
    pixels = list(flat()) if callable(flat) else list(rgba.getdata())
    if len(pixels) != width * height:
        raise ValidationError(f"{frame_label}: pixel count mismatch")

    color_to_index: dict[tuple[int, int, int], int] = {}
    for i in range(1, 256):
        r, g, b, _a = palette[i]
        color_to_index.setdefault((r, g, b), i)

    out = bytearray(width * height)
    unknown: dict[tuple[int, int, int], int] = {}
    painted_with_trans_color = 0
    trans_rgb = palette[transparent_index][:3]

    for i, (r, g, b, a) in enumerate(pixels):
        if a <= alpha_transparent_max:
            out[i] = transparent_index
            continue
        rgb = (r, g, b)
        if rgb == trans_rgb and transparent_index == 0:
            painted_with_trans_color += 1
        idx = _rgb_to_index(rgb, palette, color_to_index=color_to_index)
        if idx is None:
            unknown[rgb] = unknown.get(rgb, 0) + 1
            continue
        out[i] = idx

    if painted_with_trans_color:
        raise ValidationError(
            f"{frame_label}: {painted_with_trans_color} opaque pixel(s) use palette"
            f"[{transparent_index}] RGB {trans_rgb}; that index is reserved for transparency. "
            "Prefer editing the indexed frames/NNN.png (mode P)."
        )
    if unknown and reject_unknown_rgb:
        samples = ", ".join(
            f"rgb{rgb}×{count}"
            for rgb, count in sorted(unknown.items(), key=lambda x: -x[1])[:8]
        )
        raise ValidationError(
            f"{frame_label}: {sum(unknown.values())} pixel(s) not in palette "
            f"({len(unknown)} unique). Examples: {samples}. "
            "Prefer indexed frames/NNN.png, or recolor using palette colors only."
        )
    if unknown:
        raise ValidationError(f"{frame_label}: unresolved palette pixels remain")
    return bytes(out)


def encode_workdir(
    work: Path,
    out_spr: Path,
    *,
    copy_act: bool = False,
    out_act: Path | None = None,
) -> tuple[Path, Path | None]:
    meta_path = work / "spr.json"
    if not meta_path.is_file():
        raise ValidationError(f"missing spr.json in {work}")

    meta = json.loads(meta_path.read_text(encoding="utf-8"))
    if meta.get("format") != WORKDIR_FORMAT:
        raise ValidationError(f"unsupported workdir format: {meta.get('format')}")

    spr_meta = meta.get("spr") or {}
    frames_meta = spr_meta.get("frames") or []
    expected_count = int(spr_meta.get("indexed_frame_count") or len(frames_meta))
    if len(frames_meta) != expected_count:
        raise ValidationError(
            f"spr.json frames ({len(frames_meta)}) != indexed_frame_count ({expected_count})"
        )
    if spr_meta.get("rgba_frame_count", 0):
        # Source had RGBA images; we only rewrite indexed. Fail loud.
        raise ValidationError(
            "source SPR had RGBA image frames; this encoder only writes indexed SPR"
        )

    validation = meta.get("validation") or {}
    transparent_index = int(validation.get("transparent_index", 0))
    alpha_transparent_max = int(validation.get("alpha_transparent_max", 16))
    reject_unknown_rgb = bool(validation.get("reject_unknown_rgb", True))
    require_exact = bool(validation.get("require_exact_frame_size", True))
    require_palette_match = bool(validation.get("require_palette_match", True))
    if transparent_index != 0:
        raise ValidationError("only transparent_index=0 is supported")

    palette = _load_palette(work, meta)

    frames: list[SprFrame] = []
    errors: list[str] = []
    for entry in frames_meta:
        idx = int(entry["index"])
        rel = entry["file"]
        width = int(entry["width"])
        height = int(entry["height"])
        png_path = work / rel
        label = f"frame {idx:03d} ({rel})"
        if not png_path.is_file():
            errors.append(f"{label}: missing file")
            continue
        try:
            img = Image.open(png_path)
            if not require_exact:
                width, height = img.size
            indices = _png_to_indices(
                img,
                width=width,
                height=height,
                palette=palette,
                transparent_index=transparent_index,
                alpha_transparent_max=alpha_transparent_max,
                reject_unknown_rgb=reject_unknown_rgb,
                require_palette_match=require_palette_match,
                frame_label=label,
            )
            frames.append(SprFrame(width=width, height=height, indices=indices))
        except ValidationError as exc:
            errors.append(str(exc))
        except Exception as exc:
            errors.append(f"{label}: {exc}")

    if errors:
        raise ValidationError("validation failed:\n  - " + "\n  - ".join(errors))

    if len(frames) != expected_count:
        raise ValidationError(
            f"assembled {len(frames)} frames, expected {expected_count}"
        )

    version = int(spr_meta.get("version") or 0x201)
    if version < 0x201:
        version = 0x201

    blob = build_spr(frames, palette, version=version)

    # Round-trip sanity.
    parsed = parse_spr(blob)
    if len(parsed.frames) != len(frames):
        raise ValidationError("round-trip frame count mismatch")
    for i, (a, b) in enumerate(zip(frames, parsed.frames)):
        if a.width != b.width or a.height != b.height:
            raise ValidationError(f"round-trip size mismatch on frame {i}")
        if a.indices != b.indices:
            raise ValidationError(f"round-trip index mismatch on frame {i}")

    out_spr.parent.mkdir(parents=True, exist_ok=True)
    if out_spr.exists():
        # Still allow overwrite of the *output path* the user named — that is
        # intentional local recompile, not GRF mutation.
        pass
    out_spr.write_bytes(blob)

    act_written: Path | None = None
    if copy_act:
        src_act = work / (meta.get("artifacts", {}).get("source_act") or "source.act")
        if not src_act.is_file():
            raise ValidationError(f"--copy-act requested but missing {src_act}")
        act_written = out_act or out_spr.with_suffix(".act")
        act_written.write_bytes(src_act.read_bytes())

    return out_spr, act_written


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--work", type=Path, required=True, help="workdir from spr_decode")
    ap.add_argument(
        "--out",
        type=Path,
        required=True,
        help="new .spr path (not a GRF). Parent dirs are created.",
    )
    ap.add_argument(
        "--copy-act",
        action="store_true",
        help="also write donor source.act next to --out (or --out-act)",
    )
    ap.add_argument(
        "--out-act",
        type=Path,
        default=None,
        help="optional explicit .act output path",
    )
    args = ap.parse_args()

    if not args.work.is_dir():
        print(f"error: workdir not found: {args.work}", file=sys.stderr)
        return 1

    try:
        spr_path, act_path = encode_workdir(
            args.work,
            args.out,
            copy_act=args.copy_act,
            out_act=args.out_act,
        )
    except ValidationError as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 2
    except Exception as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 1

    print(f"wrote {spr_path} ({spr_path.stat().st_size} bytes)")
    if act_path:
        print(f"wrote {act_path} ({act_path.stat().st_size} bytes)")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
