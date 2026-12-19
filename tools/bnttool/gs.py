"""GS local-memory addressing (PSMCT32, PSMT8, PSMT4, CLUT CSM1) for gim64 texture blobs.

A gim64 texture is uploaded as one PSMCT32 rectangle and then sampled as PSMT8 or PSMT4, so
the file bytes are the CT32 view of GS memory. These helpers convert between that view and
plain row-major images. Addresses are relative to the upload's base pointer.
"""
PSMT8 = 0x13
PSMT4 = 0x14

BLOCK32 = [[0, 1, 4, 5, 16, 17, 20, 21], [2, 3, 6, 7, 18, 19, 22, 23],
           [8, 9, 12, 13, 24, 25, 28, 29], [10, 11, 14, 15, 26, 27, 30, 31]]
COLUMN32 = [[0, 1, 4, 5, 8, 9, 12, 13], [2, 3, 6, 7, 10, 11, 14, 15],
            [16, 17, 20, 21, 24, 25, 28, 29], [18, 19, 22, 23, 26, 27, 30, 31],
            [32, 33, 36, 37, 40, 41, 44, 45], [34, 35, 38, 39, 42, 43, 46, 47],
            [48, 49, 52, 53, 56, 57, 60, 61], [50, 51, 54, 55, 58, 59, 62, 63]]
BLOCK8 = BLOCK32
BLOCK4 = [[0, 2, 8, 10], [1, 3, 9, 11], [4, 6, 12, 14], [5, 7, 13, 15],
          [16, 18, 24, 26], [17, 19, 25, 27], [20, 22, 28, 30], [21, 23, 29, 31]]


def _columns(even: list[int], row_step: int, groups: int) -> list[list[int]]:
    """Pixel order of one 8/4-bit block (16 rows): 4 columns of 4 rows; odd columns swap the
    row pairs, rows 2-3 of a column hold the odd units, each 8-pixel group adds 2."""
    col_size = 8 * row_step
    swapped = even[4:] + even[:4]
    rows = []
    for c in range(4):
        first, second = (even, swapped) if c % 2 == 0 else (swapped, even)
        for base, odd in ((first, 0), (first, row_step), (second, 1), (second, 1 + row_step)):
            rows.append([c * col_size + base[i & 7] + odd + 2 * (i >> 3) for i in range(8 * groups)])
    return rows


COLUMN8 = _columns([0, 4, 16, 20, 32, 36, 48, 52], 8, 2)        # byte index in a 256-byte block
COLUMN4 = _columns([0, 8, 32, 40, 64, 72, 96, 104], 16, 4)      # nibble index in a 512-nibble block


def addr32(x: int, y: int, bp: int, bw: int) -> int:
    """Byte address of CT32 pixel (x, y); bp in 256-byte blocks, bw in 64-pixel units."""
    page = (y >> 5) * bw + (x >> 6)
    word = page * 2048 + BLOCK32[(y >> 3) & 3][(x >> 3) & 7] * 64 + COLUMN32[y & 7][x & 7]
    return bp * 256 + word * 4


def addr8(x: int, y: int, bp: int, bw: int) -> int:
    """Byte address of PSMT8 pixel (x, y); bw in 64-pixel units (8-bit pages are 128 wide)."""
    page = (y >> 6) * max(bw >> 1, 1) + (x >> 7)
    return bp * 256 + page * 8192 + BLOCK8[(y >> 4) & 3][(x >> 4) & 7] * 256 + COLUMN8[y & 15][x & 15]


def addr4(x: int, y: int, bp: int, bw: int) -> int:
    """Nibble address of PSMT4 pixel (x, y); bw in 64-pixel units (4-bit pages are 128x128)."""
    page = (y >> 7) * max(bw >> 1, 1) + (x >> 7)
    return bp * 512 + page * 16384 + BLOCK4[(y >> 4) & 7][(x >> 5) & 3] * 512 + COLUMN4[y & 15][x & 31]


def clut_addr(i: int, cbp: int, colours: int = 256) -> int:
    """Byte address of CT32 CLUT entry i (CSM1) stored at block cbp: 16x16 with the
    0x08/0x10 index swap for 256 colours, a plain 8x2 rectangle for 16 colours."""
    if colours == 16:
        return addr32(i & 7, i >> 3, cbp, 1)
    j = (i & 0xE7) | ((i & 0x08) << 1) | ((i & 0x10) >> 1)
    return addr32(j & 15, j >> 4, cbp, 1)


class Vram:
    """Byte view of the GS memory one CT32 upload rectangle covers."""

    def __init__(self, blob: bytes, width: int, height: int, dbw: int) -> None:
        self.width, self.height, self.dbw = width, height, dbw
        pages = (height + 31) // 32 * dbw + 1
        self.mem = bytearray(pages * 8192)
        for y in range(height):
            for x in range(width):
                a = addr32(x, y, 0, dbw)
                s = (y * width + x) * 4
                self.mem[a:a + 4] = blob[s:s + 4]

    def to_blob(self) -> bytes:
        out = bytearray(self.width * self.height * 4)
        for y in range(self.height):
            for x in range(self.width):
                a = addr32(x, y, 0, self.dbw)
                s = (y * self.width + x) * 4
                out[s:s + 4] = self.mem[a:a + 4]
        return bytes(out)

    def read_pixels(self, psm: int, tbp: int, tbw: int, w: int, h: int) -> bytes:
        """Row-major palette indices of a PSMT8 or PSMT4 image."""
        m = self.mem
        if psm == PSMT8:
            return bytes(m[addr8(x, y, tbp, tbw)] for y in range(h) for x in range(w))
        out = bytearray(w * h)
        for y in range(h):
            for x in range(w):
                n = addr4(x, y, tbp, tbw)
                out[y * w + x] = m[n >> 1] >> 4 if n & 1 else m[n >> 1] & 0xF
        return bytes(out)

    def write_pixels(self, psm: int, tbp: int, tbw: int, w: int, h: int, pixels: bytes) -> None:
        m = self.mem
        for y in range(h):
            for x in range(w):
                v = pixels[y * w + x]
                if psm == PSMT8:
                    m[addr8(x, y, tbp, tbw)] = v
                    continue
                n = addr4(x, y, tbp, tbw)
                m[n >> 1] = (m[n >> 1] & 0x0F) | (v & 0xF) << 4 if n & 1 else (m[n >> 1] & 0xF0) | (v & 0xF)

    def read_clut(self, cbp: int, colours: int = 256) -> list[bytes]:
        return [bytes(self.mem[clut_addr(i, cbp, colours):clut_addr(i, cbp, colours) + 4]) for i in range(colours)]

    def write_clut(self, cbp: int, entries: list[bytes]) -> None:
        for i, e in enumerate(entries):
            a = clut_addr(i, cbp, len(entries))
            self.mem[a:a + 4] = e
