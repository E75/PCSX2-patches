"""Minimal stdlib PNG reader/writer: 8-bit indexed (PLTE + tRNS) and RGB/RGBA/grey."""
import struct
import zlib
from dataclasses import dataclass
from pathlib import Path

SIGNATURE = b'\x89PNG\r\n\x1a\n'


@dataclass
class Image:
    width: int
    height: int
    rgba: bytes                       # width*height*4
    indices: bytes | None = None      # set for indexed PNGs
    palette: list[bytes] | None = None  # RGBA entries for indexed PNGs


def _chunk(kind: bytes, data: bytes) -> bytes:
    return struct.pack('>I', len(data)) + kind + data + struct.pack('>I', zlib.crc32(kind + data) & 0xFFFFFFFF)


def write_indexed(path: Path, width: int, height: int, indices: bytes, palette: list[bytes]) -> None:
    """Write an 8-bit paletted PNG; palette entries are RGBA."""
    raw = b''.join(b'\0' + indices[y * width:(y + 1) * width] for y in range(height))
    data = (SIGNATURE + _chunk(b'IHDR', struct.pack('>IIBBBBB', width, height, 8, 3, 0, 0, 0))
            + _chunk(b'PLTE', b''.join(e[:3] for e in palette))
            + _chunk(b'tRNS', bytes(e[3] for e in palette))
            + _chunk(b'IDAT', zlib.compress(raw, 9)) + _chunk(b'IEND', b''))
    path.write_bytes(data)


def _unfilter(raw: bytes, stride: int, height: int, bpp: int) -> bytes:
    out = bytearray(stride * height)
    prev = bytearray(stride)
    p = 0
    for y in range(height):
        ftype = raw[p]
        line = bytearray(raw[p + 1:p + 1 + stride])
        p += 1 + stride
        for i in range(stride):
            a = line[i - bpp] if i >= bpp else 0
            b = prev[i]
            c = prev[i - bpp] if i >= bpp else 0
            if ftype == 1:
                line[i] = (line[i] + a) & 0xFF
            elif ftype == 2:
                line[i] = (line[i] + b) & 0xFF
            elif ftype == 3:
                line[i] = (line[i] + (a + b) // 2) & 0xFF
            elif ftype == 4:
                pa, pb, pc = abs(b - c), abs(a - c), abs(a + b - 2 * c)
                line[i] = (line[i] + (a if pa <= pb and pa <= pc else b if pb <= pc else c)) & 0xFF
        out[y * stride:(y + 1) * stride] = line
        prev = line
    return bytes(out)


def read(path: Path) -> Image:
    data = path.read_bytes()
    if data[:8] != SIGNATURE:
        raise ValueError(f'{path}: not a PNG')
    p, idat, plte, trns = 8, b'', b'', b''
    width = height = depth = ctype = interlace = 0
    while p < len(data):
        n = struct.unpack_from('>I', data, p)[0]
        kind, body = data[p + 4:p + 8], data[p + 8:p + 8 + n]
        p += 12 + n
        if kind == b'IHDR':
            width, height, depth, ctype, _c, _f, interlace = struct.unpack('>IIBBBBB', body)
        elif kind == b'PLTE':
            plte = body
        elif kind == b'tRNS':
            trns = body
        elif kind == b'IDAT':
            idat += body
    if interlace or not (depth == 8 or ctype == 3 and depth in (1, 2, 4)):
        raise ValueError(f'{path}: only 8-bit (or 1/2/4-bit indexed), non-interlaced PNGs are supported')
    bpp = {0: 1, 2: 3, 3: 1, 4: 2, 6: 4}[ctype]
    pix = _unfilter(zlib.decompress(idat), (width * bpp * depth + 7) // 8, height, bpp)
    if depth < 8:
        # Rows are bit-packed, high bits first, each row padded to whole bytes.
        stride, per, mask = (width * depth + 7) // 8, 8 // depth, (1 << depth) - 1
        pix = bytes(pix[y * stride + x // per] >> (8 - depth - (x % per) * depth) & mask
                    for y in range(height) for x in range(width))
    if ctype == 3:
        palette = [plte[i * 3:i * 3 + 3] + bytes([trns[i] if i < len(trns) else 255]) for i in range(len(plte) // 3)]
        palette += [b'\0\0\0\xff'] * (256 - len(palette))
        return Image(width, height, b''.join(palette[i] for i in pix), pix, palette)
    if ctype == 6:
        return Image(width, height, pix)
    if ctype == 2:
        return Image(width, height, b''.join(pix[i:i + 3] + b'\xff' for i in range(0, len(pix), 3)))
    if ctype == 4:
        return Image(width, height, b''.join(bytes([pix[i]] * 3 + [pix[i + 1]]) for i in range(0, len(pix), 2)))
    return Image(width, height, b''.join(bytes([v, v, v, 255]) for v in pix))
