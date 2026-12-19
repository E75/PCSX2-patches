"""gim64 textures: PSMT8/PSMT4 images + CT32 palettes uploaded as one CT32 rectangle.

Payload layout: `pad[hi*16] | upload blob[A] | GIF packet | footer('GIM\\x03', A, B, 0)`.
The GIF packet uploads the blob (BITBLTBUF/TRXREG + IMAGE without inline data), then one
TEX0 setup per palette (and per mip/frame), then a 16x16 PSMCT16 thumbnail with inline data.
"""
import struct
from dataclasses import dataclass
from pathlib import Path

import gs
import png

PSMT8 = gs.PSMT8
PSMT4 = gs.PSMT4
PALETTE_SIZE = {PSMT8: 256, PSMT4: 16}
PSMCT16 = 0x02
REG_TEX0 = 0x06
REG_BITBLTBUF = 0x50
REG_TRXREG = 0x52
PS2_ALPHA_ONE = 0x80


@dataclass
class Level:
    tbp: int
    tbw: int
    width: int
    height: int
    psm: int = PSMT8


@dataclass
class Texture:
    tid: int
    hi: int                       # leading pad in qwords
    payload: bytes
    size: int                     # A: upload blob bytes
    upload: tuple[int, int, int]  # width, height, buffer width of the CT32 rectangle
    frames: list[Level]           # full-size images (frame 0 = the texture)
    mips: list[Level]             # smaller levels, rebuilt from frame 0
    cluts: list[int]              # palette block addresses, palette 0 first
    thumb: tuple[int, int, int]   # payload offset, width, height of the CT16 thumbnail


def parse(tid: int, payload: bytes, hi: int) -> Texture:
    foot = len(payload) - 16
    size = struct.unpack_from('<I', payload, foot + 4)[0]
    q = hi * 16 + size + 16
    upload, thumb, levels, cluts = None, None, [], []
    psm = blit = None
    first_image = True
    while q + 16 <= foot:
        lo = struct.unpack_from('<Q', payload, q)[0]
        nloop, flg = lo & 0x7FFF, (lo >> 58) & 3
        q += 16
        if flg == 2:
            if first_image and nloop * 16 == size:
                first_image = False
            else:
                thumb = (q, blit[0], blit[1])
                q += nloop * 16
            continue
        for _ in range(nloop):
            v, a = struct.unpack_from('<QQ', payload, q)
            q += 16
            reg = a & 0xFF
            if reg == REG_BITBLTBUF:
                psm, dbw = (v >> 56) & 0x3F, (v >> 48) & 0x3F
            elif reg == REG_TRXREG:
                blit = (v & 0xFFF, (v >> 32) & 0xFFF)
                if upload is None:
                    upload = (blit[0], blit[1], dbw)
            elif reg == REG_TEX0 and (v >> 20) & 0x3F in PALETTE_SIZE:
                lv = Level(v & 0x3FFF, (v >> 14) & 0x3F, 1 << ((v >> 26) & 0xF), 1 << ((v >> 30) & 0xF), (v >> 20) & 0x3F)
                if lv not in levels:
                    levels.append(lv)
                cbp = (v >> 37) & 0x3FFF
                if cbp not in cluts:
                    cluts.append(cbp)
    if upload is None or thumb is None or not levels or psm != PSMCT16:
        raise ValueError(f'texture {tid}: unexpected GIF packet')
    main = levels[0]
    frames = [lv for lv in levels if (lv.width, lv.height) == (main.width, main.height)]
    mips = [lv for lv in levels if lv not in frames]
    return Texture(tid, hi, payload, size, upload, frames, mips, cluts, thumb)


def _vram(t: Texture) -> gs.Vram:
    base = t.hi * 16
    return gs.Vram(t.payload[base:base + t.size], *t.upload)


def _pixels(vr: gs.Vram, lv: Level) -> bytes:
    return vr.read_pixels(lv.psm, lv.tbp, lv.tbw, lv.width, lv.height)


def _palette(vr: gs.Vram, t: Texture, k: int) -> list[bytes]:
    return vr.read_clut(t.cluts[k], PALETTE_SIZE[t.frames[0].psm])


def to_png_rgba(e: bytes) -> bytes:
    return e[:3] + bytes([min(255, round(e[3] * 255 / PS2_ALPHA_ONE))])


def from_png_rgba(e: bytes) -> bytes:
    return e[:3] + bytes([round(e[3] * PS2_ALPHA_ONE / 255)])


def file_names(t: Texture) -> list[tuple[str, int, int]]:
    """(file name, frame index, palette index) for every exported PNG."""
    out = [(f'tex_{t.tid}.png', 0, 0)]
    out += [(f'tex_{t.tid}_f{k}.png', k, 0) for k in range(1, len(t.frames))]
    out += [(f'tex_{t.tid}_p{k}.png', 0, k) for k in range(1, len(t.cluts))]
    return out


def export(t: Texture, out_dir: Path) -> list[str]:
    if not t.frames:
        return []
    vr = _vram(t)
    pals = [[to_png_rgba(e) for e in _palette(vr, t, k)] for k in range(len(t.cluts))]
    names = []
    for name, frame, pal in file_names(t):
        lv = t.frames[frame]
        png.write_indexed(out_dir / name, lv.width, lv.height, _pixels(vr, lv), pals[pal])
        names.append(name)
    return names


def has_cutout(t: Texture) -> bool:
    """True when frame 0 uses a palette-0 colour with zero alpha (a see-through cutout)."""
    if not t.frames:
        return False
    vr = _vram(t)
    pal = _palette(vr, t, 0)
    return any(pal[i][3] == 0 for i in set(_pixels(vr, t.frames[0])))


def _nearest(color: bytes, palette: list[bytes]) -> int:
    return min(range(len(palette)), key=lambda i: sum((color[k] - palette[i][k]) ** 2 for k in range(4)))


def _indices_from(img: png.Image, old: bytes, palette: list[bytes]) -> bytes:
    """Pixel indices for an edited image; unchanged pixels keep their original index."""
    cache: dict[bytes, int] = {}
    out = bytearray(len(old))
    for i in range(len(old)):
        c = img.rgba[i * 4:i * 4 + 4]
        if palette[old[i]] == c:
            out[i] = old[i]
        else:
            if c not in cache:
                cache[c] = _nearest(c, palette)
            out[i] = cache[c]
    return bytes(out)


def _downsample(vr: gs.Vram, src: Level, w: int, h: int, palette: list[bytes]) -> list[bytes]:
    """Box-filtered RGBA (PS2 alpha) of the source level at w x h."""
    pix = _pixels(vr, src)
    fx, fy = src.width // w, src.height // h
    out = []
    for y in range(h):
        for x in range(w):
            acc = [0, 0, 0, 0]
            for yy in range(y * fy, (y + 1) * fy):
                for xx in range(x * fx, (x + 1) * fx):
                    e = palette[pix[yy * src.width + xx]]
                    for k in range(4):
                        acc[k] += e[k]
            out.append(bytes(v // (fx * fy) for v in acc))
    return out


def apply_pngs(t: Texture, src_dir: Path) -> bytes | None:
    """New gim64 payload from edited PNGs, or None when nothing changed."""
    if not t.frames:
        return None
    vr = _vram(t)
    pal0_png = [to_png_rgba(e) for e in _palette(vr, t, 0)]
    colours = len(pal0_png)
    changed_main = changed = False
    for name, frame, pal in file_names(t):
        path = src_dir / name
        if not path.exists():
            continue
        img = png.read(path)
        lv = t.frames[frame]
        if (img.width, img.height) != (lv.width, lv.height):
            raise ValueError(f'{name}: size {img.width}x{img.height}, expected {lv.width}x{lv.height}')
        if img.palette is not None and max(img.indices) >= colours:
            img.palette = img.indices = None  # more colours than the texture holds: map RGBA to the nearest
        if img.palette is not None:
            old_pal = _palette(vr, t, pal)
            # Entries that still look the same keep their exact PS2 value (alpha > 0x80 is clamped on export).
            new_pal = [o if to_png_rgba(o) == e else from_png_rgba(e) for o, e in zip(old_pal, img.palette)]
            if new_pal != old_pal:
                vr.write_clut(t.cluts[pal], new_pal)
                changed = True
                if pal == 0:
                    pal0_png = [to_png_rgba(e) for e in new_pal]
        if pal != 0:
            continue
        old = _pixels(vr, lv)
        new = img.indices if img.palette is not None else _indices_from(img, old, pal0_png)
        if new != old:
            vr.write_pixels(lv.psm, lv.tbp, lv.tbw, lv.width, lv.height, new)
            changed = True
            changed_main |= frame == 0
    if not changed:
        return None
    main = t.frames[0]
    pal0 = _palette(vr, t, 0)
    if changed_main:
        for lv in t.mips:
            avg = _downsample(vr, main, lv.width, lv.height, pal0)
            vr.write_pixels(lv.psm, lv.tbp, lv.tbw, lv.width, lv.height, bytes(_nearest(c, pal0) for c in avg))
    off, tw, th = t.thumb
    thumb = b''.join(struct.pack('<H', c[0] >> 3 | (c[1] >> 3) << 5 | (c[2] >> 3) << 10 | (c[3] >= PS2_ALPHA_ONE // 2) << 15)
                     for c in _downsample(vr, main, tw, th, pal0))
    base = t.hi * 16
    p = bytearray(t.payload)
    p[base:base + t.size] = vr.to_blob()
    p[off:off + len(thumb)] = thumb
    return bytes(p)
