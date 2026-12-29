#!/usr/bin/env python3
"""Build stylist cloth/hair palettes for OzRo.

Keeps official data.grf palettes. Regenerates broken ozro-only dyes and fills
every known variant through color index MAX_COLOR (default 15 = 16 colors).

Does not touch GRF files. Writes a tree under --out that grf_pack.py can pack.
"""

from __future__ import annotations

import argparse
import colorsys
import re
import sys
from collections import defaultdict
from dataclasses import dataclass
from pathlib import Path

from PIL import Image

TOOLS = Path(__file__).resolve().parent
sys.path.insert(0, str(TOOLS))

from atlas.spr import parse_spr  # noqa: E402
from grf import Grf, GrfError  # noqa: E402

MAX_COLOR_DEFAULT = 15

# Shared dye targets for generated slots. Official files stay untouched.
CLOTH_TARGETS: list[tuple[int, int, int] | None] = [
    None,  # 0 original
    (196, 48, 48),  # 1 crimson
    (48, 84, 196),  # 2 royal blue
    (46, 140, 72),  # 3 green
    (148, 64, 176),  # 4 purple
    (212, 168, 48),  # 5 gold
    (36, 156, 164),  # 6 teal
    (214, 92, 140),  # 7 pink
    (220, 112, 40),  # 8 orange
    (36, 52, 96),  # 9 navy
    (120, 78, 48),  # 10 brown
    (92, 168, 56),  # 11 lime
    (88, 92, 104),  # 12 slate
    (232, 232, 228),  # 13 ivory
    (28, 28, 32),  # 14 black
    (64, 196, 196),  # 15 aqua
]

HAIR_TARGETS: list[tuple[int, int, int] | None] = [
    None,  # 0 original
    (232, 208, 96),  # 1 yellow
    (156, 96, 176),  # 2 purple
    (176, 48, 64),  # 3 crimson
    (72, 156, 80),  # 4 green
    (72, 112, 196),  # 5 blue
    (228, 228, 224),  # 6 white
    (36, 32, 32),  # 7 black
    (196, 40, 40),  # 8 red
    (232, 120, 168),  # 9 pink
    (64, 188, 196),  # 10 cyan
    (220, 124, 48),  # 11 orange
    (156, 204, 64),  # 12 lime
    (168, 140, 212),  # 13 lavender
    (212, 176, 72),  # 14 gold
    (140, 168, 196),  # 15 steel
]

SPRITE_ALIASES = {
    "hanbok": "한복",
    "summer": "여름",
    "summer2": "여름2",
    "santa": "산타",
    "oktoberfest": "옥토버패스트",
    "묘족": "summoner",
    "고양이카트": "cart_summoner",
    "검사페코": "페코검사",
    "크루": "크루세이더",
    "페코팔라": "페코팔라딘",
    "페코로나": "페코페코_기사",
    "페코페코_크루": "신페코크루세이더",
    "하이프리스트": "하이프리",
    "어새신": "어세신",
    "어세신크로스": "어쌔신크로스",
    "레인저": "레인져",
    "울프레인저": "레인져늑대",
    "룬드래곤": "룬나이트",
    "미케닉_마도기어": "마도기어",
    "미케닉_마도아머": "마도아머",
    "댄서": "무희",
    "로얄가드": "가드",
    "그리폰로얄": "그리폰가드",
    "크라운": "클라운",
    "dancer_b_riding": "타조무희",
    "로보": "마도기어",
}

COSTUME_RE = re.compile(
    r"^data/palette/몸/(costume_\d+)/(.+)_(남|여)_(\d+)_(\d+)\.pal$", re.I
)
TAL_RE = re.compile(r"^data/palette/몸/(.+)_(남|여)_탈것_(\d+)\.pal$", re.I)
BODY_RE = re.compile(r"^data/palette/몸/(.+)_(남|여)_(\d+)\.pal$", re.I)
DORAM_BODY_RE = re.compile(r"^data/palette/도람족/body/(.+)_(남|여)_(\d+)\.pal$", re.I)
HAIR_RE = re.compile(r"^data/palette/머리/머리(\d+)_(남|여)_(\d+)\.pal$", re.I)
DORAM_HAIR_RE = re.compile(r"^data/palette/도람족/머리/머리(\d+)_(남|여)_(\d+)\.pal$", re.I)


@dataclass(frozen=True)
class Variant:
    kind: str
    key: str
    path_fmt: str

    def path(self, color: int) -> str:
        return self.path_fmt.format(color=color)


class GrfIndex:
    def __init__(self, paths: list[Path]):
        self.stack: list[tuple[str, Grf]] = []
        self.names: dict[str, str] = {}
        for path in paths:
            if not path.is_file():
                continue
            grf = Grf(path)
            label = path.name
            self.stack.append((label, grf))
            for entry in grf.entries:
                name = entry.name.replace("\\", "/")
                self.names.setdefault(name.lower(), name)

    def read(self, path: str) -> bytes | None:
        key = path.replace("\\", "/").lower()
        real = self.names.get(key)
        if real is None:
            return None
        for _label, grf in self.stack:
            try:
                return grf.read(grf.find(real))
            except GrfError:
                continue
        return None

    def source(self, path: str) -> str | None:
        key = path.replace("\\", "/").lower()
        real = self.names.get(key)
        if real is None:
            return None
        for label, grf in self.stack:
            try:
                grf.find(real)
                return label
            except GrfError:
                continue
        return None

    def exists(self, path: str) -> bool:
        return path.replace("\\", "/").lower() in self.names


def parse_pal(data: bytes) -> list[tuple[int, int, int, int]]:
    if len(data) != 1024:
        raise ValueError(f"palette must be 1024 bytes, got {len(data)}")
    return [tuple(data[i * 4 : i * 4 + 4]) for i in range(256)]  # type: ignore[misc]


def dump_pal(colors: list[tuple[int, int, int, int]]) -> bytes:
    out = bytearray()
    for r, g, b, a in colors:
        out += bytes((r, g, b, a))
    return bytes(out)


def parse_variant(path: str) -> tuple[Variant, int] | None:
    name = path.replace("\\", "/")
    m = COSTUME_RE.match(name)
    if m:
        folder, job, gender, color, cid = m.groups()
        key = f"costume:{folder}:{job}:{gender}:{cid}"
        fmt = f"data/palette/몸/{folder}/{job}_{gender}_{{color}}_{cid}.pal"
        return Variant("cloth", key, fmt), int(color)
    m = TAL_RE.match(name)
    if m:
        job, gender, color = m.groups()
        key = f"tal:{job}:{gender}"
        fmt = f"data/palette/몸/{job}_{gender}_탈것_{{color}}.pal"
        return Variant("cloth", key, fmt), int(color)
    m = BODY_RE.match(name)
    if m:
        job, gender, color = m.groups()
        key = f"body:{job}:{gender}"
        fmt = f"data/palette/몸/{job}_{gender}_{{color}}.pal"
        return Variant("cloth", key, fmt), int(color)
    m = DORAM_BODY_RE.match(name)
    if m:
        job, gender, color = m.groups()
        key = f"doram:{job}:{gender}"
        fmt = f"data/palette/도람족/body/{job}_{gender}_{{color}}.pal"
        return Variant("cloth", key, fmt), int(color)
    m = HAIR_RE.match(name)
    if m:
        style, gender, color = m.groups()
        key = f"hair:{style}:{gender}"
        fmt = f"data/palette/머리/머리{style}_{gender}_{{color}}.pal"
        return Variant("hair", key, fmt), int(color)
    m = DORAM_HAIR_RE.match(name)
    if m:
        style, gender, color = m.groups()
        key = f"doramhair:{style}:{gender}"
        fmt = f"data/palette/도람족/머리/머리{style}_{gender}_{{color}}.pal"
        return Variant("hair", key, fmt), int(color)
    return None


def luminance(rgb: tuple[int, int, int]) -> float:
    r, g, b = rgb
    return (0.2126 * r + 0.7152 * g + 0.0722 * b) / 255.0


def mix(a: tuple[int, int, int], b: tuple[int, int, int], t: float) -> tuple[int, int, int]:
    t = max(0.0, min(1.0, t))
    return tuple(int(round(a[i] + (b[i] - a[i]) * t)) for i in range(3))  # type: ignore[return-value]


def shade_to_target(src: tuple[int, int, int], target: tuple[int, int, int]) -> tuple[int, int, int]:
    lum = luminance(src)
    # Keep a little of the source chroma so metal/leather don't go plastic.
    if lum <= 0.5:
        shaded = mix((8, 8, 10), target, lum / 0.5)
    else:
        shaded = mix(target, (245, 245, 240), (lum - 0.5) / 0.5)
    return mix(shaded, src, 0.12)


def recolor_palette(
    base: list[tuple[int, int, int, int]],
    mask: set[int],
    target: tuple[int, int, int],
) -> list[tuple[int, int, int, int]]:
    out = list(base)
    for idx in mask:
        if idx <= 0 or idx >= 256:
            continue
        r, g, b, a = base[idx]
        nr, ng, nb = shade_to_target((r, g, b), target)
        out[idx] = (nr, ng, nb, a)
    return out


def official_mask(
    pals: dict[int, list[tuple[int, int, int, int]]],
    official_colors: set[int],
) -> set[int]:
    if not official_colors:
        return set()
    ref_color = 0 if 0 in official_colors else min(official_colors)
    ref = pals[ref_color]
    mask: set[int] = set()
    for color in official_colors:
        pal = pals[color]
        for i in range(1, 256):
            if pal[i][:3] != ref[i][:3]:
                mask.add(i)
    return mask


def is_skin(rgb: tuple[int, int, int]) -> bool:
    r, g, b = rgb
    return r > g > b and (r - b) >= 28 and g >= 70 and r <= 255 and (r - g) <= 70


def is_outline(rgb: tuple[int, int, int]) -> bool:
    return max(rgb) <= 42


def is_key_color(rgb: tuple[int, int, int]) -> bool:
    return rgb in {(0, 0, 0), (255, 0, 255)}


def palette_corrupt(
    pal: list[tuple[int, int, int, int]],
    used: set[int] | None = None,
) -> bool:
    # Later official palettes often fill unused slots with magenta.
    # Only treat magenta as corruption when the sprite actually uses it.
    if used:
        return sum(1 for i in used if i and pal[i][:3] == (255, 0, 255)) >= 4
    return sum(1 for r, g, b, _a in pal if (r, g, b) == (255, 0, 255)) >= 8


def palettes_equal(
    a: list[tuple[int, int, int, int]],
    b: list[tuple[int, int, int, int]],
) -> bool:
    return all(a[i][:3] == b[i][:3] for i in range(256))


def infer_mask_from_sprite(
    base: list[tuple[int, int, int, int]],
    used: set[int],
) -> set[int]:
    mask: set[int] = set()
    for idx in used:
        if idx <= 0:
            continue
        rgb = base[idx][:3]
        if is_key_color(rgb) or is_outline(rgb) or is_skin(rgb):
            continue
        mask.add(idx)
    return mask


def infer_mask_from_palette(base: list[tuple[int, int, int, int]]) -> set[int]:
    mask: set[int] = set()
    for idx in range(1, 256):
        rgb = base[idx][:3]
        if is_key_color(rgb) or is_outline(rgb) or is_skin(rgb):
            continue
        mask.add(idx)
    return mask


def used_indices(spr_bytes: bytes) -> set[int]:
    spr = parse_spr(spr_bytes)
    used: set[int] = set()
    for frame in spr.frames:
        used.update(frame.indices)
    return used


def sprite_candidates(variant: Variant) -> list[str]:
    kind, *rest = variant.key.split(":")
    paths: list[str] = []
    if kind == "body":
        job, gender = rest
        jobs = [job, SPRITE_ALIASES.get(job, job)]
        for j in jobs:
            paths.append(f"data/sprite/인간족/몸통/{gender}/{j}_{gender}.spr")
    elif kind == "costume":
        folder, job, gender, cid = rest
        jobs = [job, SPRITE_ALIASES.get(job, job)]
        for j in jobs:
            paths.append(f"data/sprite/인간족/몸통/{gender}/{folder}/{j}_{gender}_{cid}.spr")
            paths.append(f"data/sprite/인간족/몸통/{gender}/{j}_{gender}.spr")
    elif kind == "tal":
        job, gender = rest
        jobs = [job, SPRITE_ALIASES.get(job, job)]
        for j in jobs:
            paths.append(f"data/sprite/인간족/몸통/{gender}/{j}_{gender}.spr")
            paths.append(f"data/sprite/인간족/몸통/{gender}/{j}탈것_{gender}.spr")
    elif kind == "doram":
        job, gender = rest
        jobs = [job, SPRITE_ALIASES.get(job, job)]
        for j in jobs:
            paths.append(f"data/sprite/도람족/몸통/{gender}/{j}_{gender}.spr")
    elif kind == "hair":
        style, gender = rest
        paths.append(f"data/sprite/인간족/머리통/{gender}/{style}_{gender}.spr")
    elif kind == "doramhair":
        style, gender = rest
        paths.append(f"data/sprite/도람족/머리통/{gender}/{style}_{gender}.spr")
    # unique preserve order
    seen: set[str] = set()
    out: list[str] = []
    for p in paths:
        if p not in seen:
            seen.add(p)
            out.append(p)
    return out


def find_sprite(index: GrfIndex, variant: Variant) -> bytes | None:
    for path in sprite_candidates(variant):
        data = index.read(path)
        if data:
            return data
    # last resort: scan names containing job token
    return None


def looks_broken(
    pal: list[tuple[int, int, int, int]],
    base: list[tuple[int, int, int, int]],
    mask: set[int],
    used: set[int] | None = None,
) -> bool:
    changed = {i for i in range(256) if pal[i][:3] != base[i][:3]}
    if palette_corrupt(pal, used):
        return True
    if mask:
        outside = changed - mask
        if len(outside) > max(12, len(mask) // 2):
            return True
    elif len(changed) > 40:
        return True
    return False


def hair_color_is_duplicate(
    pal: list[tuple[int, int, int, int]],
    base: list[tuple[int, int, int, int]],
) -> bool:
    return all(pal[i][:3] == base[i][:3] for i in range(256))


def render_preview(
    spr_bytes: bytes,
    palette: list[tuple[int, int, int, int]],
    scale: int = 4,
) -> Image.Image:
    spr = parse_spr(spr_bytes)
    best = max(range(len(spr.frames)), key=lambda i: spr.frames[i].width * spr.frames[i].height)
    fr = spr.frames[best]
    im = Image.new("RGBA", (fr.width, fr.height))
    px = im.load()
    for y in range(fr.height):
        for x in range(fr.width):
            idx = fr.indices[y * fr.width + x]
            if idx == 0:
                px[x, y] = (0, 0, 0, 0)
            else:
                r, g, b, _a = palette[idx]
                px[x, y] = (r, g, b, 255)
    return im.resize((im.width * scale, im.height * scale), Image.NEAREST)


def collect_variants(index: GrfIndex) -> dict[str, Variant]:
    variants: dict[str, Variant] = {}
    for low, real in index.names.items():
        if not low.endswith(".pal"):
            continue
        parsed = parse_variant(real)
        if not parsed:
            continue
        variant, _color = parsed
        variants[variant.key] = variant
    return variants


def load_variant_pals(
    index: GrfIndex, variant: Variant, max_color: int
) -> tuple[dict[int, list[tuple[int, int, int, int]]], dict[int, str]]:
    pals: dict[int, list[tuple[int, int, int, int]]] = {}
    sources: dict[int, str] = {}
    for color in range(0, max_color + 1):
        path = variant.path(color)
        data = index.read(path)
        if data is None:
            continue
        pals[color] = parse_pal(data)
        sources[color] = index.source(path) or "?"
    return pals, sources


def choose_base(
    pals: dict[int, list[tuple[int, int, int, int]]],
    spr_bytes: bytes | None,
) -> list[tuple[int, int, int, int]]:
    used = used_indices(spr_bytes) if spr_bytes else None
    if 0 in pals and not palette_corrupt(pals[0], used):
        return pals[0]
    if spr_bytes:
        spr = parse_spr(spr_bytes)
        if spr.palette and not palette_corrupt(spr.palette, used):
            return list(spr.palette)
    if 0 in pals:
        return pals[0]
    if pals:
        return pals[min(pals)]
    raise RuntimeError("no base palette")


def build_mask(
    variant: Variant,
    pals: dict[int, list[tuple[int, int, int, int]]],
    sources: dict[int, str],
    base: list[tuple[int, int, int, int]],
    spr_bytes: bytes | None,
) -> set[int]:
    official = {c for c, src in sources.items() if src == "data.grf"}
    mask = official_mask(pals, official) if len(official) >= 2 else set()
    used = used_indices(spr_bytes) if spr_bytes else set()
    if variant.kind == "hair":
        # Hair dyes are a small ramp; official diffs are enough when present.
        if mask:
            return mask
        if used:
            return {i for i in used if i > 0}
        return infer_mask_from_palette(base)
    if len(mask) >= 4:
        return mask
    if used:
        inferred = infer_mask_from_sprite(base, used)
        if inferred:
            return inferred
    inferred = infer_mask_from_palette(base)
    return inferred or mask


def base_variant_for_costume(variant: Variant, variants: dict[str, Variant]) -> Variant | None:
    if not variant.key.startswith("costume:"):
        return None
    _kind, _folder, job, gender, _cid = variant.key.split(":")
    return variants.get(f"body:{job}:{gender}")


def generate(
    index: GrfIndex,
    official_index: GrfIndex,
    out_dir: Path,
    max_color: int,
    preview_dir: Path | None,
    preview_keys: set[str] | None,
) -> dict[str, int]:
    variants = collect_variants(index)
    stats = defaultdict(int)
    generated_cache: dict[tuple[str, int], list[tuple[int, int, int, int]]] = {}

    for key, variant in sorted(variants.items()):
        pals, sources = load_variant_pals(index, variant, max_color=32)
        spr_bytes = find_sprite(index, variant)
        try:
            base = choose_base(pals, spr_bytes)
        except RuntimeError:
            stats["skipped_no_base"] += 1
            continue
        mask = build_mask(variant, pals, sources, base, spr_bytes)
        used = used_indices(spr_bytes) if spr_bytes else None
        if variant.kind == "cloth" and len(mask) < 3:
            stats["weak_mask"] += 1

        seen: list[list[tuple[int, int, int, int]]] = []

        def is_duplicate(pal: list[tuple[int, int, int, int]]) -> bool:
            return any(palettes_equal(pal, prev) for prev in seen)

        for color in range(0, max_color + 1):
            path = variant.path(color)
            official = official_index.read(path)
            current = pals.get(color)
            keep = False
            chosen = base
            if official is not None:
                chosen = parse_pal(official)
                keep = True
            elif current is not None:
                chosen = current
                # Keep faithful copies of a kept base/official palette.
                base_variant = base_variant_for_costume(variant, variants)
                copied = False
                if base_variant is not None:
                    base_bytes = official_index.read(base_variant.path(color)) or index.read(
                        base_variant.path(color)
                    )
                    if base_bytes and dump_pal(current) == base_bytes:
                        copied = True
                if copied or color == 0:
                    keep = True
                elif variant.kind == "hair" and color <= 8:
                    keep = not looks_broken(current, base, mask, used)
                elif not looks_broken(current, base, mask, used):
                    keep = True

            if keep and palette_corrupt(chosen, used):
                keep = False
            if keep and color > 0 and is_duplicate(chosen):
                keep = False
            if keep and color == 0 and palette_corrupt(chosen, used):
                keep = False

            if keep:
                stats["kept"] += 1
                generated_cache[(key, color)] = chosen
                seen.append(chosen)
                continue

            targets = HAIR_TARGETS if variant.kind == "hair" else CLOTH_TARGETS
            target = targets[color] if color < len(targets) else None
            if target is None:
                # Color 0 missing or corrupt: emit base palette.
                chosen = base
            else:
                if not mask:
                    stats["no_mask"] += 1
                    chosen = base
                else:
                    chosen = recolor_palette(base, mask, target)
                    # If the generated dye collapsed onto an earlier slot, nudge via next unused target.
                    bump = color
                    while is_duplicate(chosen) and bump + 1 < len(targets):
                        bump += 1
                        alt = targets[bump]
                        if alt is None:
                            continue
                        chosen = recolor_palette(base, mask, alt)
            generated_cache[(key, color)] = chosen
            seen.append(chosen)
            dest = out_dir / path
            dest.parent.mkdir(parents=True, exist_ok=True)
            dest.write_bytes(dump_pal(chosen))
            stats["wrote"] += 1

        if preview_dir and spr_bytes and (preview_keys is None or key in preview_keys):
            tiles = []
            for color in range(0, max_color + 1):
                pal = generated_cache.get((key, color))
                if pal is None:
                    raw = index.read(variant.path(color))
                    pal = parse_pal(raw) if raw else base
                tiles.append(render_preview(spr_bytes, pal, scale=3))
            if tiles:
                w = sum(t.width for t in tiles) + 4 * (len(tiles) - 1)
                h = max(t.height for t in tiles)
                sheet = Image.new("RGBA", (w, h), (36, 36, 36, 255))
                x = 0
                for tile in tiles:
                    sheet.paste(tile, (x, 0), tile)
                    x += tile.width + 4
                preview_dir.mkdir(parents=True, exist_ok=True)
                safe = key.replace(":", "_")
                sheet.save(preview_dir / f"{safe}.png")
                stats["previews"] += 1

        stats["variants"] += 1

    return dict(stats)


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--cli-root", type=Path, default=TOOLS.parent)
    parser.add_argument("--out", type=Path, required=True)
    parser.add_argument("--max-color", type=int, default=MAX_COLOR_DEFAULT)
    parser.add_argument("--preview-dir", type=Path, default=None)
    parser.add_argument("--preview-key", action="append", default=[])
    args = parser.parse_args()

    cli = args.cli_root
    stacked = GrfIndex(
        [
            cli / "patch" / "ozro_hats.grf",
            cli / "patch" / "ozro_items.grf",
            cli / "patch" / "ozro_cutins.grf",
            cli / "patch" / "ozro.grf",
            cli / "tmp" / "data.grf",
        ]
    )
    official = GrfIndex([cli / "tmp" / "data.grf"])
    preview_keys = set(args.preview_key) if args.preview_key else None
    stats = generate(
        stacked,
        official,
        args.out,
        args.max_color,
        args.preview_dir,
        preview_keys,
    )
    print(stats)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
