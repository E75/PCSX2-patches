"""The Getaway .bnt container: chunks, car model chunks, instance records.

Contract: a .bnt is a list of chunks `tag[8] size[4] id[4] data[size]`
ending with `fileEnd`. Model chunks hold VIF1 packets of int16 positions, int8 normals and
int16 UVs in triangle strips; instance chunks place each model; gim64 chunks are textures.
Units: positions are game units (about 1 cm) after multiplying by the per-model scale.
"""
import math
import struct
from dataclasses import dataclass, field

QUANT = 28800            # G1 quantises every model axis to +-QUANT (BM goes beyond it)
INT16_MAX = 32767
BATCH_MAX = 60           # vertices per VIF batch
UV_ONE = 4096            # UV value that means 1.0
NRM_ONE = 127
DRAW_BIT = 1             # bit 0 of normal z: draw the strip triangle that ends at this vertex
MORE_BATCHES = 0x340     # header word 4 of every batch but the last
CDCD = -12851            # 0xCDCD fill word in the batch header
SUB_MARK = 0xCD          # byte 11 of every submesh header
INSTANCE_SIZE = 0x80
CHUNK_ALIGN = 16         # every chunk's data size is a multiple of 16
GAME_G1 = 'g1'           # The Getaway: submesh link = i32 offset of the next submesh
GAME_BM = 'bm'           # Black Monday: submesh link = u16 flags + u16 own size in words
GAMES = (GAME_G1, GAME_BM)
BM_LAST = 4              # BM link flag: last submesh
BM_LINK_DEFAULT = 1      # BM link flags of most submeshes (bit 0 meaning unknown)

Vec3 = tuple[float, float, float]


@dataclass
class Chunk:
    tag: bytes
    cid: int
    data: bytes
    tag8: bytes = b''  # original 8 tag bytes (some files keep garbage after the NUL)


def read_chunks(blob: bytes) -> list[Chunk]:
    out, p = [], 0
    while p + 16 <= len(blob):
        tag = blob[p:p + 8].split(b'\0')[0]
        size, cid = struct.unpack_from('<II', blob, p + 8)
        out.append(Chunk(tag, cid, blob[p + 16:p + 16 + size], blob[p:p + 8]))
        if tag == b'fileEnd':
            break
        p += 16 + size
    if not out or out[-1].tag != b'fileEnd':
        raise ValueError('no fileEnd chunk')
    return out


def detect_game(chunks: list[Chunk]) -> str:
    """Black Monday car files carry an `xfade` chunk; The Getaway files never do."""
    return GAME_BM if any(c.tag == b'xfade' for c in chunks) else GAME_G1


def model_id(cid: int, game: str) -> int:
    """Model id that `instanc` records use: G1 chunk id = id<<2 | 2, BM stores the chunk id itself."""
    return cid if game == GAME_BM else cid >> 2


def write_chunks(chunks: list[Chunk]) -> bytes:
    return b''.join((c.tag8 or c.tag.ljust(8, b'\0')) + struct.pack('<II', len(c.data), c.cid) + c.data for c in chunks)


# ---------------------------------------------------------------- model chunks

@dataclass
class Batch:
    flags: int
    pos: list[tuple[int, int, int]]
    nrm: list[tuple[int, int, int]]
    uv: list[tuple[int, int]]


@dataclass
class Submesh:
    tex: int          # texture id (gim64 chunk id low 16 bits, or a shared cars\<id>.gim)
    flags: int        # render flags word (also in each batch header)
    sflags: int       # submesh flags word
    batches: list[Batch]
    raw: bytes = b''  # original bytes, header included
    link: int = BM_LINK_DEFAULT  # BM link flags (the last-submesh bit is set on encode)


@dataclass
class Model:
    sphere: tuple[float, float, float, float]
    subs: list[Submesh]
    tail: bytes
    game: str = GAME_G1


def _unpack(blob: bytes, r: int, fmt: str, comps: int) -> tuple[int, list[tuple]]:
    w = struct.unpack_from('<I', blob, r)[0]
    n = (w >> 16) & 0xFF or 256
    size = struct.calcsize(fmt) * comps * n
    vals = struct.unpack_from(f'<{comps * n}{fmt}', blob, r + 4)
    r += 4 + (size + 3) // 4 * 4
    r = (r + 15) // 16 * 16
    return r, [tuple(vals[i * comps:(i + 1) * comps]) for i in range(n)]


def decode_model(data: bytes, game: str = GAME_G1) -> Model:
    sphere = struct.unpack_from('<4f', data, 0)
    first, q, subs = 16, 16, []
    # BM has models without submeshes (sphere + tail only).
    while q + 16 <= len(data) and data[q + 11] == SUB_MARK:
        tex, flags, _last, qwords, sflags, _b10, _b11, nxt = struct.unpack_from('<HHHHHBBi', data, q)
        link = nxt & 0xFFFF
        end = q + qwords * 16
        r, batches = q + 16, []
        while r < end:
            r, hdr = _unpack(data, r, 'h', 3)
            r, pos = _unpack(data, r, 'h', 3)
            r, nrm = _unpack(data, r, 'b', 3)
            r, uv = _unpack(data, r, 'h', 2)
            batches.append(Batch(hdr[0][1], pos, nrm, uv))
        if game == GAME_BM:
            subs.append(Submesh(tex, flags, sflags, batches, data[q:end], link & ~BM_LAST))
            q = end
            if link & BM_LAST:
                break
            continue
        subs.append(Submesh(tex, flags, sflags, batches, data[q:end]))
        if nxt <= 0:
            q = first - nxt
            break
        q = first + nxt
    return Model(sphere, subs, data[q:], game)


def _vif(cmd: int, n: int, addr: int, payload: bytes) -> bytes:
    body = struct.pack('<I', cmd << 24 | (n & 0xFF) << 16 | 0x8000 | addr) + payload
    body += bytes(-len(body) % 4)
    return body + bytes(-len(body) % 16)


def encode_batch(b: Batch, more: bool) -> bytes:
    n = len(b.pos)
    parts = [
        _vif(0x69, n, 2, b''.join(struct.pack('<3h', *v) for v in b.pos)),
        _vif(0x6A, n, 1, b''.join(struct.pack('<3b', *v) for v in b.nrm)),
        _vif(0x65, n, 0, b''.join(struct.pack('<2h', *v) for v in b.uv)),
    ]
    qwords = (16 + sum(len(x) for x in parts)) // 16
    hdr = _vif(0x69, 2, 0, struct.pack('<6h', n, b.flags, qwords, CDCD, MORE_BATCHES if more else 0, 0))
    return hdr + b''.join(parts)


def encode_submesh(s: Submesh, nxt: int) -> bytes:
    body = b''.join(encode_batch(b, i + 1 < len(s.batches)) for i, b in enumerate(s.batches))
    last = len(s.batches[-1].pos)
    return struct.pack('<HHHHHBBi', s.tex, s.flags, last, (16 + len(body)) // 16, s.sflags, 0, 0xCD, nxt) + body


def encode_model(m: Model) -> bytes:
    """Rebuild a model chunk; submeshes with `raw` set are copied, the others encoded."""
    blobs = [s.raw if s.raw else encode_submesh(s, 0) for s in m.subs]
    out, off = [], 0
    for i, (s, blob) in enumerate(zip(m.subs, blobs)):
        off += len(blob)
        last = i + 1 == len(blobs)
        if m.game == GAME_BM:
            link = struct.pack('<HH', s.link | (BM_LAST if last else 0), len(blob) // 4)
        else:
            link = struct.pack('<i', -off if last else off)
        out.append(blob[:12] + link + blob[16:])
    return struct.pack('<4f', *m.sphere) + b''.join(out) + m.tail


def strip_triangles(b: Batch) -> list[tuple[int, int, int]]:
    """Drawn, non-degenerate triangles of one batch strip, as vertex indices into the batch."""
    tris = []
    for i in range(len(b.pos) - 2):
        a, c, d = i, i + 1, i + 2
        if not b.nrm[d][2] & DRAW_BIT:
            continue
        if b.pos[a] == b.pos[c] or b.pos[c] == b.pos[d] or b.pos[a] == b.pos[d]:
            continue
        tris.append((a, c, d) if i % 2 == 0 else (c, a, d))
    return tris


def with_draw_bit(n: tuple[int, int, int], draw: bool) -> tuple[int, int, int]:
    """Normal with the draw bit (VU1 sets ADC when it is clear) stored in the low bit of z."""
    return n[0], n[1], (n[2] & ~DRAW_BIT) | (DRAW_BIT if draw else 0)


def stripify(tris: list[tuple[int, int, int]]) -> list[tuple[int, bool]]:
    """Greedy strip over shared edges, fewest-free-neighbours first, as (vertex, draw) pairs.

    Strips are concatenated; the first two vertices of each strip are not drawn (ADC), so no
    degenerate joins are needed. A dead end on the last edge may continue on the other edge
    through one repeated, undrawn vertex. Drawing is double-sided, so winding is not preserved.
    limit: O(n^2) start-triangle search per material, upgrade: bucket queue if models get slow.
    """
    edges: dict[tuple[int, int], list[int]] = {}
    for t, (a, b, c) in enumerate(tris):
        for e in ((a, b), (b, c), (c, a)):
            edges.setdefault((min(e), max(e)), []).append(t)
    used = [False] * len(tris)

    def free_on(u: int, v: int) -> list[int]:
        return [t for t in edges[(min(u, v), max(u, v))] if not used[t]]

    def degree(t: int) -> int:
        a, b, c = tris[t]
        return len(free_on(a, b)) + len(free_on(b, c)) + len(free_on(c, a)) - 3 * (not used[t])

    def pick(cands: list[int]) -> int | None:
        return min(cands, key=degree) if cands else None

    seq: list[tuple[int, bool]] = []
    left = len(tris)
    while left:
        start = min((t for t in range(len(tris)) if not used[t]), key=degree)
        used[start] = True
        left -= 1
        a, b, c = tris[start]
        rots = [(a, b, c), (b, c, a), (c, a, b)]
        first = max(rots, key=lambda r: len(free_on(r[1], r[2])))
        strip = list(first)
        draw = [False, False, True]
        while True:
            u, v = strip[-2], strip[-1]
            nxt = pick(free_on(u, v))
            if nxt is None:
                nxt = pick(free_on(strip[-3], v))
                if nxt is None:
                    break
                strip.append(strip[-3])
                draw.append(False)
                u, v = strip[-2], strip[-1]
            used[nxt] = True
            left -= 1
            strip.append(next(x for x in tris[nxt] if x not in (u, v)))
            draw.append(True)
        seq += zip(strip, draw)
    return seq


def split_batches(seq: list[tuple[int, bool]]) -> list[list[tuple[int, bool]]]:
    """Cut a strip into VIF batches; each batch repeats the previous batch's last two vertices,
    which start the batch undrawn."""
    out, i = [], 0
    while True:
        part = seq[i:i + BATCH_MAX]
        out.append([(v, False) for v, _ in part[:2]] + part[2:])
        if i + BATCH_MAX >= len(seq):
            return out
        i += BATCH_MAX - 2


def bounding_sphere(points: list[Vec3]) -> tuple[float, float, float, float]:
    lo = [min(p[k] for p in points) for k in range(3)]
    hi = [max(p[k] for p in points) for k in range(3)]
    c = [(lo[k] + hi[k]) / 2 for k in range(3)]
    r = max(math.dist(c, p) for p in points)
    return c[0], c[1], c[2], r


# ---------------------------------------------------------------- instances

@dataclass
class Instance:
    chunk: int        # index of the instanc chunk (level of detail)
    index: int        # record index inside it
    mid: int          # model id = model chunk id >> 2
    scale: Vec3       # dequantisation scale of the model
    matrix: list[float] = field(default_factory=list)  # 16 floats, row-vector convention


def read_instances(chunk_index: int, data: bytes) -> list[Instance]:
    out = []
    for r in range(len(data) // INSTANCE_SIZE):
        b = r * INSTANCE_SIZE
        out.append(Instance(chunk_index, r, struct.unpack_from('<I', data, b + 0x60)[0],
                            struct.unpack_from('<3f', data, b + 0x10), list(struct.unpack_from('<16f', data, b + 0x20))))
    return out


def read_tags(data: bytes) -> list[tuple[str, tuple[int, int, int]]]:
    """Named points of a `tags` chunk (4-character name, int16 x y z in model units)."""
    count = struct.unpack_from('<I', data, 4)[0]
    return [(data[8 + 12 * k:12 + 12 * k].decode('latin1'), struct.unpack_from('<3h', data, 12 + 12 * k))
            for k in range(count)]


def append_tags(data: bytes, new: list[tuple[str, tuple[int, int, int]]]) -> bytes:
    """A `tags` chunk with records added after the existing ones (pad bytes copied from the last record).
    The chunk is padded to 16 bytes again: every chunk size is a multiple of 16 (DMA alignment)."""
    count = struct.unpack_from('<I', data, 4)[0]
    end = 8 + 12 * count
    pad = data[end - 2:end] if count else b'\0\0'
    recs = b''.join(name.encode('latin1') + struct.pack('<3h', *pos) + pad for name, pos in new)
    body = data[:4] + struct.pack('<I', count + len(new)) + data[8:end] + recs
    return body + bytes(-len(body) % CHUNK_ALIGN)


def write_instance(data: bytearray, inst: Instance) -> None:
    b = inst.index * INSTANCE_SIZE
    struct.pack_into('<3f', data, b + 0x10, *inst.scale)
    struct.pack_into('<16f', data, b + 0x20, *inst.matrix)
