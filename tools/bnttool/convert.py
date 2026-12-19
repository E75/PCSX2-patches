""".bnt <-> glTF conversion: export to glTF + PNG, import an edited glTF onto a base .bnt."""
import fnmatch
import math
import re
from collections import Counter
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path

import bnt
import gltf
import pack
import tex

GAME_TO_METRES = 0.01
SLOT_BUFFER = {bnt.GAME_G1: 0x47400}   # level car-slot model buffer per game (BM: not measured)
MATRIX_TOLERANCE = 1e-4
SIDE_MIN_X = 30.0          # game units: wheel and door pivots sit at least this far off the centre line
WHEEL_Y_SLACK = 5.0        # wheel pivots lie within this height of the lowest side pivot
PIVOT_MERGE = 3.0          # tyre and hub pivots of one wheel can differ by about one unit
DOOR_HANDLE_MAX = 150.0   # a door pivot (hinge) lies within this distance of its handle tag
HANDLE_ABOVE_SEAT = 30.0  # retail door handles sit 23-35 units above ST01 ...
HANDLE_BEHIND_SEAT = 15.0  # ... and 6-28 units behind it
METRES_TO_GAME = 1 / GAME_TO_METRES
GLASS_PASS = 7             # render flags bits 10-12: semi-transparent glass pass
PART_NAMES = ('body', 'glass', 'wheel', 'wheel_FL', 'wheel_FR', 'wheel_RL', 'wheel_RR', 'door_L', 'door_R')
# A base model the new car does not use keeps one 0.01-unit triangle: invisible, and no model is left empty.
HIDDEN_TRI = [(((0.0, 0.0, 0.0), (0.0, 1.0, 0.0), (0.0, 0.0)), ((0.01, 0.0, 0.0), (0.0, 1.0, 0.0), (0.0, 0.0)),
               ((0.0, 0.01, 0.0), (0.0, 1.0, 0.0), (0.0, 0.0)))]
NODE_RE = re.compile(r'L(\d+)_(\d+)_m([0-9a-f]+)')
MAT_RE = re.compile(r't(\d+)_f([0-9a-f]{4})_s(\d+)_b([0-9a-f]{4})')

Key = tuple[int, int, int, int]   # texture, render flags, submesh flags, batch flags


@dataclass
class Car:
    chunks: list[bnt.Chunk]
    models: dict[int, int]                 # model id -> chunk index
    instances: list[bnt.Instance]
    textures: dict[int, tex.Texture]
    game: str


def load_car(blob: bytes, game: str | None = None) -> Car:
    """Parse a car file; `game` None = detect The Getaway or Black Monday from the chunks."""
    chunks = bnt.read_chunks(blob)
    game = game or bnt.detect_game(chunks)
    models, instances, textures = {}, [], {}
    for i, c in enumerate(chunks):
        if c.tag == b'model':
            models[bnt.model_id(c.cid, game)] = i
        elif c.tag == b'instanc':
            instances += bnt.read_instances(i, c.data)
        elif c.tag == b'gim64':
            textures[c.cid & 0xFFFF] = tex.parse(c.cid & 0xFFFF, c.data, c.cid >> 16)
    return Car(chunks, models, instances, textures, game)


def _limit(game: str, limit: int | None) -> int | None:
    return limit if limit is not None else SLOT_BUFFER.get(game)


def material_name(k: Key) -> str:
    return f't{k[0]}_f{k[1]:04x}_s{k[2]}_b{k[3]:04x}'


def _scale_of(car: Car, mid: int) -> tuple[float, float, float]:
    return next((i.scale for i in car.instances if i.mid == mid), (1.0, 1.0, 1.0))


def _model_triangles(m: bnt.Model) -> dict[Key, list[tuple]]:
    """Per material: triangles as three (pos, nrm, uv) integer vertices, winding following the normals."""
    out: dict[Key, list[tuple]] = {}
    seen: set[tuple] = set()   # strips may draw a triangle twice; once is enough
    for s in m.subs:
        for b in s.batches:
            key = (s.tex, s.flags, s.sflags, b.flags)
            for t in bnt.strip_triangles(b):
                v = [(b.pos[i], b.nrm[i], b.uv[i]) for i in t]
                ident = (key, tuple(sorted(v)))
                if ident in seen:
                    continue
                seen.add(ident)
                e1 = [v[1][0][k] - v[0][0][k] for k in range(3)]
                e2 = [v[2][0][k] - v[0][0][k] for k in range(3)]
                g = (e1[1] * e2[2] - e1[2] * e2[1], e1[2] * e2[0] - e1[0] * e2[2], e1[0] * e2[1] - e1[1] * e2[0])
                n = [sum(x[1][k] for x in v) for k in range(3)]
                if sum(g[k] * n[k] for k in range(3)) < 0:
                    v = [v[0], v[2], v[1]]
                out.setdefault(key, []).append(tuple(v))
    return out


def _part_groups(insts: list[bnt.Instance], tags: list[tuple[str, tuple[int, int, int]]]) -> dict[int, tuple[str, list[float]]]:
    """Heuristic part labels of one LOD: record index -> (group name, pivot). +X is the car's left,
    +Z its front. Wheels: side pivots at the lowest pivot height (tyre and hub share one pivot).
    Doors: the side pivot nearest each door-handle tag (`DHxx`). Other records stay ungrouped."""
    first: dict[tuple, list[float]] = {}
    key_of = {}
    for i in insts:
        t = list(i.matrix[12:15])
        key = next((k for k, p in first.items() if math.dist(p, t) <= PIVOT_MERGE), tuple(round(v) for v in t))
        first.setdefault(key, t)
        key_of[i.index] = key
    side = [k for k in first if abs(k[0]) >= SIDE_MIN_X]
    if not side:
        return {}
    low = min(k[1] for k in side)
    names: dict[tuple, str] = {}
    for sign, lr in ((1, 'L'), (-1, 'R')):
        row = sorted((k for k in side if k[1] <= low + WHEEL_Y_SLACK and k[0] * sign > 0), key=lambda k: -k[2])
        for n, k in enumerate(row):
            names[k] = f'wheel_{"FR"[n]}{lr}' if len(row) == 2 else f'wheel_{lr}{n + 1}'
    for tag, pos in tags:
        cands = [k for k in side if k not in names and k[0] * pos[0] > 0 and math.dist(k, pos) <= DOOR_HANDLE_MAX]
        if tag.startswith('DH') and cands:
            k = min(cands, key=lambda c: math.dist(c, pos))
            lr = 'L' if k[0] > 0 else 'R'
            taken = sum(v.startswith(f'door_{lr}') for v in names.values())
            names[k] = f'door_{lr}' + (str(taken + 1) if taken else '')
    return {idx: (names[k], first[k]) for idx, k in key_of.items() if k in names}


def export(src: Path, out_dir: Path, pak: Path | None = None, game: str | None = None) -> str:
    car = load_car(src.read_bytes(), game)
    out_dir.mkdir(parents=True, exist_ok=True)
    images, masks = {}, set()
    textures = list(car.textures.values())
    shared = sorted({s.tex for i in car.models.values() for s in bnt.decode_model(car.chunks[i].data, car.game).subs} - set(car.textures))
    base = pack.base_offset(pak) if pak is not None and shared else 0
    for tid in shared:
        if pak is None:
            continue
        try:
            textures.append(tex.parse(tid, pack.read(pak, pack.find(pak, f'cars\\{tid}.gim', base), base), 0))
        except FileNotFoundError:
            continue
    for t in textures:
        tex.export(t, out_dir)
    cutouts = {t.tid for t in textures if tex.has_cutout(t)}
    b = gltf.Builder()
    root = b.node(src.stem, scale=[GAME_TO_METRES] * 3, extras={'bnt': src.name, 'game': car.game})
    tags = next((bnt.read_tags(c.data) for c in car.chunks if c.tag == b'tags'), [])
    groups: dict[int, tuple[str, list[float]]] = {}
    lods: dict[int, int] = {}
    mesh_ids: dict[int, int] = {}
    for inst in car.instances:
        if inst.mid not in car.models:
            continue
        if inst.mid not in mesh_ids:
            m = bnt.decode_model(car.chunks[car.models[inst.mid]].data, car.game)
            prims = []
            for key, tris in _model_triangles(m).items():
                verts: dict[tuple, int] = {}
                idx = []
                for tri in tris:
                    for v in tri:
                        idx.append(verts.setdefault(v, len(verts)))
                sc = inst.scale
                vs = list(verts)
                prims.append(gltf.Primitive(
                    material_name(key),
                    [tuple(p[k] * sc[k] for k in range(3)) for p, _n, _u in vs],
                    [tuple(c / bnt.NRM_ONE for c in n) for _p, n, _u in vs],
                    [tuple(c / bnt.UV_ONE for c in u) for _p, _n, u in vs], idx))
                if (out_dir / f'tex_{key[0]}.png').exists():
                    images[material_name(key)] = f'tex_{key[0]}.png'
                if key[0] in cutouts:
                    masks.add(material_name(key))
            # A glTF mesh needs a primitive; BM models without submeshes get no mesh and no node.
            mesh_ids[inst.mid] = b.mesh(f'm{inst.mid:x}', prims, images, masks) if prims else None
        if inst.chunk not in lods:
            lods[inst.chunk] = b.node(f'LOD{len(lods)}', root)
            groups = _part_groups([i for i in car.instances if i.chunk == inst.chunk], tags)
            group_nodes: dict[str, int] = {}
        lod = len(lods) - 1
        parent, matrix = lods[inst.chunk], inst.matrix
        if inst.index in groups:
            # Wheels and doors hang under an empty at their pivot, so rotating the empty spins/opens them.
            gname, pivot = groups[inst.index]
            if gname not in group_nodes:
                group_nodes[gname] = b.node(f'L{lod}_{gname}', parent, translation=pivot)
            parent = group_nodes[gname]
            matrix = inst.matrix[:12] + [inst.matrix[12 + k] - pivot[k] for k in range(3)] + inst.matrix[15:]
        if mesh_ids[inst.mid] is not None:
            b.node(f'L{lod}_{inst.index:02d}_m{inst.mid:x}', parent, mesh=mesh_ids[inst.mid], matrix=matrix)
    if tags:
        tag_root = b.node('tags', root)
        for name, pos in tags:
            b.node(f'tag_{name}', tag_root, translation=list(pos))
    gpath = out_dir / f'{src.stem}.gltf'
    b.save(gpath)
    return f'{gpath} ({car.game}): {len(mesh_ids)} meshes, {len(car.instances)} instances, {len(car.textures)} textures, shared {shared}'


def _encode(tris_by_key: dict[Key, list[tuple]], links: dict[Key, int]) -> list[bnt.Submesh]:
    """Stripify per material, original materials first; `links` = BM link flags per original material."""
    subs = []
    for key in list(links) + [k for k in tris_by_key if k not in links]:
        tris = tris_by_key.get(key)
        if not tris:
            continue
        verts: dict[tuple, int] = {}
        ids = [tuple(verts.setdefault(v, len(verts)) for v in tri) for tri in tris]
        vs = list(verts)
        batches = []
        for part in bnt.split_batches(bnt.stripify(ids)):
            batches.append(bnt.Batch(key[3], [vs[i][0] for i, _ in part],
                                     [bnt.with_draw_bit(vs[i][1], draw) for i, draw in part], [vs[i][2] for i, _ in part]))
        subs.append(bnt.Submesh(key[0], key[1], key[2], batches, link=links.get(key, bnt.BM_LINK_DEFAULT)))
    return subs


def _remap_same_topology(orig: bnt.Model, tris: dict[Key, list[tuple]], ratio: tuple[float, ...]) -> list[bnt.Submesh] | None:
    """Keep the original strips when only vertex attributes moved (same triangles, same UVs).

    Each original vertex is matched to the new vertex with the same UV that lies nearest to its
    old position (`ratio` = old scale / new scale); the result is used only if it reproduces
    exactly the new triangle set. Same strips means the same byte size, so the file can be
    injected in place.
    """
    old_tris = _model_triangles(orig)
    if set(old_tris) != set(tris):
        return None
    strip_verts: dict[Key, set[tuple]] = {}
    for s in orig.subs:
        for b in s.batches:
            strip_verts.setdefault((s.tex, s.flags, s.sflags, b.flags), set()).update(zip(b.pos, b.nrm, b.uv))
    def dist(a: tuple, b: tuple) -> float:
        return sum((a[0][k] - b[0][k] * ratio[k]) ** 2 for k in range(3))

    mapping: dict[tuple[Key, tuple], tuple] = {}     # old vertex -> new (pos, uv)
    normals: dict[tuple[Key, tuple], list[float]] = {}   # summed new normals per old vertex
    for key, new in tris.items():
        # Pair triangles by their UV triple (nearest centroid on ties), then vertices by UV.
        by_uvs: dict[tuple, list[tuple]] = {}
        for t in new:
            by_uvs.setdefault(tuple(sorted(v[2] for v in t)), []).append(t)
        for t in old_tris[key]:
            cands = by_uvs.get(tuple(sorted(v[2] for v in t)))
            if not cands:
                return None
            cen = tuple(sum(v[0][k] for v in t) for k in range(3))
            best = min(cands, key=lambda c: sum((sum(v[0][k] for v in c) - cen[k] * ratio[k]) ** 2 for k in range(3)))
            cands.remove(best)
            for v in t:
                # A strip vertex has one normal; Blender may give each corner its own, so average them.
                n = min((c for c in best if c[2] == v[2]), key=lambda c: dist(c, v))
                if mapping.setdefault((key, v), (n[0], n[2])) != (n[0], n[2]):
                    return None
                acc = normals.setdefault((key, v), [0.0, 0.0, 0.0])
                for k in range(3):
                    acc[k] += n[1][k]
        by_uv: dict[tuple, list[tuple]] = {}
        for v in {v for t in new for v in t}:
            by_uv.setdefault(v[2], []).append(v)
        for v in strip_verts[key]:   # vertices used only by degenerate joins
            if (key, v) not in mapping:
                if v[2] not in by_uv:
                    # Its UV is in no drawn triangle: never drawn, so it stays where it was.
                    mapping[(key, v)] = (tuple(_int16(v[0][k] * ratio[k]) for k in range(3)), v[2])
                    normals[(key, v)] = list(v[1])
                    continue
                n = min(by_uv[v[2]], key=lambda c: dist(c, v))
                mapping[(key, v)] = (n[0], n[2])
                normals[(key, v)] = list(n[1])

    def vertex(key: Key, v: tuple) -> tuple:
        pos, uv = mapping[(key, v)]
        acc = normals[(key, v)]
        ln = math.sqrt(sum(x * x for x in acc)) or 1.0
        return pos, tuple(_clamp(x / ln * bnt.NRM_ONE, bnt.NRM_ONE) for x in acc), uv
    subs = []
    for s in orig.subs:
        batches = []
        for b in s.batches:
            key = (s.tex, s.flags, s.sflags, b.flags)
            vs = [vertex(key, v) for v in zip(b.pos, b.nrm, b.uv)]
            nrm = [bnt.with_draw_bit(v[1], bool(old[2] & bnt.DRAW_BIT)) for v, old in zip(vs, b.nrm)]
            batches.append(bnt.Batch(b.flags, [v[0] for v in vs], nrm, [v[2] for v in vs]))
        subs.append(bnt.Submesh(s.tex, s.flags, s.sflags, batches, link=s.link))
    check = _model_triangles(bnt.Model(orig.sphere, subs, orig.tail, orig.game))
    return subs if _shape(check) == _shape(tris) else None


def _shape(d: dict[Key, list[tuple]]) -> dict[Key, Counter]:
    """Triangle sets compared on position and UV only (normals are lighting detail)."""
    return {k: Counter(tuple(sorted((v[0], v[2]) for v in t)) for t in ts) for k, ts in d.items()}


def _clamp(v: float, lim: int) -> int:
    return max(-lim, min(lim, round(v)))


def _int16(v: float) -> int:
    return max(-bnt.INT16_MAX - 1, min(bnt.INT16_MAX, round(v)))


def _quantise(v: tuple, scale: tuple[float, ...]) -> tuple:
    """One float (pos, normal, uv) vertex in model units -> the integer vertex stored in a model chunk."""
    p, n, u = v
    return (tuple(_int16(p[k] / scale[k]) for k in range(3)),
            tuple(_clamp(n[k] * bnt.NRM_ONE, bnt.NRM_ONE) for k in range(3)),
            tuple(_int16(u[k] * bnt.UV_ONE) for k in range(2)))


def _check_parts(car: Car, scene: gltf.Scene, inst_chunks: list[int]) -> None:
    """Refuse meshes the car does not have and deleted parts: the import would silently skip both."""
    # Same rule as export: instances of missing or triangle-less models get no node.
    drawn = {mid for mid, ci in car.models.items() if _model_triangles(bnt.decode_model(car.chunks[ci].data, car.game))}
    expected = {f'L{inst_chunks.index(i.chunk)}_{i.index:02d}_m{i.mid:x}' for i in car.instances if i.mid in drawn}
    with_mesh = {name for name, (mesh, _) in scene.nodes.items() if mesh is not None}
    unknown, missing = sorted(with_mesh - expected), sorted(expected - with_mesh)
    if unknown:
        raise ValueError(f'unknown objects {", ".join(unknown[:5])}: new parts are not supported yet '
                         '(edit the existing parts, keep their names)')
    if missing:
        raise ValueError(f'parts missing from the model: {", ".join(missing[:5])}; deleting parts is not supported '
                         '(shrink or hide them inside the car instead)')


def import_gltf(base: Path, scene_path: Path, out: Path, tex_dir: Path, limit: int | None = None,
                game: str | None = None) -> list[str]:
    car = load_car(base.read_bytes(), game)
    limit = _limit(car.game, limit)
    scene = gltf.load(scene_path)
    log = []
    chunks = list(car.chunks)
    inst_data = {i: bytearray(c.data) for i, c in enumerate(chunks) if c.tag == b'instanc'}
    _check_parts(car, scene, sorted(inst_data))
    for inst in car.instances:
        lod = sorted(inst_data).index(inst.chunk)
        node = scene.nodes.get(f'L{lod}_{inst.index:02d}_m{inst.mid:x}')
        if node is None:
            continue
        m = node[1]
        if any(abs(s - 1) > MATRIX_TOLERANCE for s in gltf.column_scale(m)):
            raise ValueError(f'node L{lod}_{inst.index:02d}: apply scale in Blender before export')
        if any(abs(a - b) > MATRIX_TOLERANCE for a, b in zip(m, inst.matrix)):
            inst.matrix = list(m)
            bnt.write_instance(inst_data[inst.chunk], inst)
            log.append(f'instance L{lod}_{inst.index:02d} moved')
    for mid, ci in car.models.items():
        prims = scene.meshes.get(f'm{mid:x}')
        if prims is None:
            continue
        orig = bnt.decode_model(chunks[ci].data, car.game)
        scale = _scale_of(car, mid)
        pts = [p for pr in prims for p in pr.positions]
        top = [max((abs(p[k]) for p in pts), default=0.0) for k in range(3)]
        # Re-quantise to +-QUANT only when a vertex leaves int16; BM models already use values beyond QUANT.
        new_scale = tuple(top[k] / bnt.QUANT if top[k] > scale[k] * bnt.INT16_MAX * (1 + 1e-6) else scale[k]
                          for k in range(3))
        tris: dict[Key, list[tuple]] = {}
        for pr in prims:
            mt = MAT_RE.fullmatch(pr.material.split('.')[0])
            if not mt:
                raise ValueError(f'm{mid:x}: material {pr.material!r} is not a bnttool material name')
            key = (int(mt[1]), int(mt[2], 16), int(mt[3]), int(mt[4], 16))
            vq = [_quantise(v, new_scale) for v in zip(pr.positions, pr.normals, pr.uvs)]
            for t in range(0, len(pr.indices), 3):
                tri = tuple(vq[i] for i in pr.indices[t:t + 3])
                if len({v[0] for v in tri}) == 3:
                    tris.setdefault(key, []).append(tri)
        if new_scale == scale and _shape(tris) == _shape(_model_triangles(orig)):
            continue
        subs = _remap_same_topology(orig, tris, tuple(scale[k] / new_scale[k] for k in range(3)))
        how = 'vertices moved, original strips kept'
        if subs is None:
            subs = _encode(tris, {(s.tex, s.flags, s.sflags, s.batches[0].flags): s.link for s in orig.subs})
            how = 're-encoded'
        deq = [tuple(p[k] * new_scale[k] for k in range(3)) for s in subs for b in s.batches for p in b.pos]
        chunks[ci] = bnt.Chunk(b'model', chunks[ci].cid, bnt.encode_model(bnt.Model(bnt.bounding_sphere(deq), subs, orig.tail, car.game)), chunks[ci].tag8)
        verts = sum(len(b.pos) for s in subs for b in s.batches)
        log.append(f'model m{mid:x} {how}: {sum(len(t) for t in tris.values())} triangles, {verts} strip vertices')
        if new_scale != scale:
            for inst in car.instances:
                if inst.mid == mid:
                    inst.scale = new_scale
                    bnt.write_instance(inst_data[inst.chunk], inst)
            log.append(f'model m{mid:x} scale {scale} -> {new_scale}')
    for i, c in enumerate(chunks):
        if c.tag == b'gim64':
            payload = tex.apply_pngs(car.textures[c.cid & 0xFFFF], tex_dir)
            if payload is not None:
                chunks[i] = bnt.Chunk(c.tag, c.cid, payload, c.tag8)
                log.append(f'texture {c.cid & 0xFFFF} updated')
    return log + _write_car(chunks, inst_data, out, limit)


def _write_car(chunks: list[bnt.Chunk], inst_data: dict[int, bytearray], out: Path, limit: int | None) -> list[str]:
    for i, data in inst_data.items():
        chunks[i] = bnt.Chunk(chunks[i].tag, chunks[i].cid, bytes(data), chunks[i].tag8)
    blob = bnt.write_chunks(chunks)
    if limit is not None and len(blob) > limit:
        raise ValueError(f'{len(blob):#x} bytes exceeds the limit {limit:#x}; simplify the model or pass --limit')
    out.write_bytes(blob)
    return [f'{out}: {len(blob):#x} bytes (limit {limit:#x})' if limit is not None else f'{out}: {len(blob):#x} bytes (no limit known)']


Mat3 = list[list[float]]


def _linear(m: list[float]) -> Mat3:
    """3x3 part of a 4x4 (glTF column-major = instanc row-vector layout): world[k] = sum_j a[k][j] * local[j]."""
    return [[m[j * 4 + k] for j in range(3)] for k in range(3)]


def _inverse3(a: Mat3) -> Mat3:
    c = [[a[(r + 1) % 3][(q + 1) % 3] * a[(r + 2) % 3][(q + 2) % 3] - a[(r + 1) % 3][(q + 2) % 3] * a[(r + 2) % 3][(q + 1) % 3]
          for q in range(3)] for r in range(3)]
    det = sum(a[0][q] * c[0][q] for q in range(3))
    return [[c[q][r] / det for q in range(3)] for r in range(3)]


def _mul3(a: Mat3, v: tuple) -> tuple[float, float, float]:
    return tuple(sum(a[k][j] * v[j] for j in range(3)) for k in range(3))


def _unit(v: tuple) -> tuple[float, float, float]:
    ln = math.sqrt(sum(x * x for x in v)) or 1.0
    return tuple(x / ln for x in v)


def _player_tris(scene: gltf.Scene, name: str) -> list[tuple]:
    """Triangles of a top-level Blender object in game units (object transform applied): (pos, normal, uv) x3."""
    mesh, m = scene.nodes[name]
    a = _linear(m)
    nrm = [list(r) for r in zip(*_inverse3(a))]   # normals transform by the inverse transpose
    out = []
    for pr in scene.meshes[mesh]:
        vs = [(tuple((x + m[12 + k]) * METRES_TO_GAME for k, x in enumerate(_mul3(a, p))), _unit(_mul3(nrm, n)), tuple(u))
              for p, n, u in zip(pr.positions, pr.normals, pr.uvs)]
        out += [tuple(vs[i] for i in pr.indices[t:t + 3]) for t in range(0, len(pr.indices), 3)]
    return out


def _to_model(tris: list[tuple], m: list[float]) -> list[tuple]:
    """Game-space triangles into the model space of an instance with matrix `m`."""
    inv, nt = _inverse3(_linear(m)), [list(r) for r in zip(*_linear(m))]
    return [tuple((_mul3(inv, [p[k] - m[12 + k] for k in range(3)]), _unit(_mul3(nt, n)), uv) for p, n, uv in t) for t in tris]


def _shift(tris: list[tuple], d: tuple) -> list[tuple]:
    return [tuple((tuple(p[k] + d[k] for k in range(3)), n, uv) for p, n, uv in t) for t in tris]


def _top_key(tris: dict[Key, list[tuple]], want_glass: bool = False) -> Key | None:
    """The material with most triangles (only glass-pass materials when `want_glass`)."""
    keys = [k for k in tris if not want_glass or (k[1] >> 10) & 7 == GLASS_PASS]
    return max(keys, key=lambda k: len(tris[k]), default=None)


def _world(inst: bnt.Instance, p: tuple) -> tuple[float, float, float]:
    """An integer model vertex placed by its instance, in game units."""
    local = _mul3(_linear(inst.matrix), [p[k] * inst.scale[k] for k in range(3)])
    return tuple(local[k] + inst.matrix[12 + k] for k in range(3))


def _box_fit(old: list[tuple], new: list[tuple]) -> Callable[[list[float]], tuple]:
    """Map a point of the old bounding box onto the same relative spot of the new one."""
    lo, hi = [min(p[k] for p in old) for k in range(3)], [max(p[k] for p in old) for k in range(3)]
    nlo, nhi = [min(p[k] for p in new) for k in range(3)], [max(p[k] for p in new) for k in range(3)]
    ratio = [(nhi[k] - nlo[k]) / (hi[k] - lo[k]) if hi[k] > lo[k] else 1.0 for k in range(3)]
    return lambda p: tuple(nlo[k] + (p[k] - lo[k]) * ratio[k] for k in range(3))


def _set_translation(inst: bnt.Instance, base_pivot: list[float], pivot: tuple) -> None:
    """Move a wheel/door instance with its group: keep its offset from the group pivot (tyre vs hub)."""
    inst.matrix[12:15] = [pivot[k] + inst.matrix[12 + k] - base_pivot[k] for k in range(3)]


def replace_car(base: Path, scene_path: Path, out: Path, limit: int | None = None, game: str | None = None) -> list[str]:
    """Put a free Blender car into the slots of a base car ("New car")."""
    car = load_car(base.read_bytes(), game)
    limit = _limit(car.game, limit)
    scene = gltf.load(scene_path)
    meshes = {n for n, (mesh, _) in scene.nodes.items() if mesh is not None}
    extra = sorted(meshes - set(PART_NAMES))
    if extra:
        raise ValueError(f'unknown objects {", ".join(extra[:5])}: join them into body or name them {", ".join(PART_NAMES)}')
    wheel_name = next((n for n in ('wheel', 'wheel_FL') if n in meshes), None)
    if 'body' not in meshes or wheel_name is None:
        raise ValueError('the scene needs a mesh object "body" and a mesh object "wheel" (or "wheel_FL")')

    def pivot_of(name: str) -> tuple:
        return tuple(scene.nodes[name][1][12 + k] * METRES_TO_GAME for k in range(3))
    body = _player_tris(scene, 'body')
    glass = _player_tris(scene, 'glass') if 'glass' in meshes else []
    wheel = _shift(_player_tris(scene, wheel_name), tuple(-x for x in pivot_of(wheel_name)))
    log = [f'player car: body {len(body)}, glass {len(glass)}, wheel {len(wheel)} triangles']

    model_tris = {mid: _model_triangles(bnt.decode_model(car.chunks[ci].data, car.game)) for mid, ci in car.models.items()}
    count = {mid: sum(len(t) for t in d.values()) for mid, d in model_tris.items()}
    tags = next((bnt.read_tags(c.data) for c in car.chunks if c.tag == b'tags'), [])
    chunks = list(car.chunks)
    inst_data = {i: bytearray(c.data) for i, c in enumerate(chunks) if c.tag == b'instanc'}
    lods = sorted(inst_data)
    fills: dict[int, dict[Key, list[tuple]]] = {}   # model id -> model-space float triangles per material
    done: set[tuple[int, str]] = set()
    fit = None
    for lod, lc in enumerate(lods):
        insts = [i for i in car.instances if i.chunk == lc]
        groups = _part_groups(insts, tags)
        drawn = [i for i in insts if count.get(i.mid)]
        if not drawn:
            continue
        free = [i for i in drawn if i.index not in groups]
        if fit is None:
            # Base pivots without a player object are scaled from the base car's box (wheels left out) onto the player's.
            fit = _box_fit([_world(i, p) for i in drawn if not groups.get(i.index, ('',))[0].startswith('wheel')
                            for ts in model_tris[i.mid].values() for t in ts for p, _n, _u in t],
                           [v[0] for t in body + glass for v in t])
        body_i = max(free, key=lambda i: count[i.mid])
        glass_i = max(free, key=lambda i: len(model_tris[i.mid].get(_top_key(model_tris[i.mid], True), [])))
        for part, inst, role in ((body, body_i, 'body'), (glass, glass_i, 'glass')):
            key = _top_key(model_tris[inst.mid], role == 'glass')
            if part and key is None:
                inst, key = body_i, _top_key(model_tris[body_i.mid])
                log.append(f'LOD{lod}: the base car has no glass material; glass uses the body material')
            if part and (inst.mid, role) not in done:
                done.add((inst.mid, role))
                fills.setdefault(inst.mid, {}).setdefault(key, []).extend(_to_model(part, inst.matrix))
        by_group: dict[str, list[bnt.Instance]] = {}
        for i in insts:
            if i.index in groups:
                by_group.setdefault(groups[i.index][0], []).append(i)
        left = next((g for g in sorted(by_group) if g.startswith('wheel_') and (g.endswith('L') or g.startswith('wheel_L'))), None)
        for g, members in sorted(by_group.items()):
            base_pivot = groups[members[0].index][1]
            is_wheel = g.startswith('wheel_')
            if not is_wheel and g not in meshes:
                continue   # no player door: the base door model is hidden, the body covers it
            pivot = pivot_of(g) if g in scene.nodes else fit(base_pivot)
            for i in members:
                _set_translation(i, base_pivot, pivot)
            main = max((i for i in members if count.get(i.mid)), key=lambda i: count[i.mid], default=None)
            if main is None or (main.mid, 'part') in done:
                continue
            done.add((main.mid, 'part'))
            if is_wheel:
                # One wheel shared like the game shares it: modelled as a left wheel, other sides keep the base rotation.
                ref = [i for i in by_group[left] if count.get(i.mid)][0].matrix if left else main.matrix
                geo = _to_model(wheel, ref[:12] + [0.0, 0.0, 0.0, 1.0])
            else:
                geo = _to_model(_player_tris(scene, g), main.matrix)
            fills[main.mid] = {_top_key(model_tris[main.mid]): geo}
    hidden = [mid for mid in model_tris if count[mid] and mid not in fills]
    for mid in hidden:
        fills[mid] = {_top_key(model_tris[mid]): HIDDEN_TRI}
    for mid, tris in fills.items():
        ci = car.models[mid]
        orig = bnt.decode_model(chunks[ci].data, car.game)
        pts = [v[0] for ts in tris.values() for t in ts for v in t]
        scale = tuple(max(abs(p[k]) for p in pts) / bnt.QUANT or 1.0 for k in range(3))
        q = {key: [tri for tri in (tuple(_quantise(v, scale) for v in t) for t in ts) if len({v[0] for v in tri}) == 3]
             for key, ts in tris.items()}
        subs = _encode(q, {(s.tex, s.flags, s.sflags, s.batches[0].flags): s.link for s in orig.subs})
        deq = [tuple(p[k] * scale[k] for k in range(3)) for s in subs for b in s.batches for p in b.pos]
        chunks[ci] = bnt.Chunk(b'model', chunks[ci].cid, bnt.encode_model(bnt.Model(bnt.bounding_sphere(deq), subs, orig.tail, car.game)), chunks[ci].tag8)
        for inst in car.instances:
            if inst.mid == mid:
                inst.scale = scale
    for inst in car.instances:
        bnt.write_instance(inst_data[inst.chunk], inst)
    log.append(f'{len(fills) - len(hidden)} models filled, {len(hidden)} base models hidden, base tags and collision kept')
    return log + _write_car(chunks, inst_data, out, limit)


def _outer_x(car: Car, insts: list[bnt.Instance]) -> dict[int, float]:
    """Outermost model vertex |x| per side (+1 / -1) of one level of detail."""
    out = {1: 0.0, -1: 0.0}
    for i in insts:
        for tris in _model_triangles(bnt.decode_model(car.chunks[car.models[i.mid]].data, car.game)).values():
            for t in tris:
                for v in t:
                    x = _world(i, v[0])[0]
                    s = 1 if x > 0 else -1
                    out[s] = max(out[s], abs(x))
    return out


def add_door_handles(src: Path, out: Path, game: str | None = None) -> list[str]:
    """Add the door-handle tags DH01/DH02 that entering a car needs, placed from the car's own seat and door hinges.

    Rule fitted on five retail cars that have them: DH01 on the driver's side (the side of ST01), y = seat + 30,
    z = seat - 15 (just behind the seat, where the door's rear edge is). x = the larger of that side's door hinge
    (outermost non-wheel side pivot, mirrored when one side has none) and the body's outermost |x| on that side:
    the player stops ~70 units out from a handle sunk in the body and only starts entering within 60 of it
    (TryEnterCar), proven live on GOLF (hinge 74 fails, 87 enters).
    """
    car = load_car(src.read_bytes(), game)
    ti = next((i for i, c in enumerate(car.chunks) if c.tag == b'tags'), None)
    if ti is None:
        raise ValueError(f'{src.name}: no tags chunk')
    tags = bnt.read_tags(car.chunks[ti].data)
    names = {n for n, _ in tags}
    if names & {'DH01', 'DH02'}:
        raise ValueError(f'{src.name}: already has door handles')
    seat = next((p for n, p in tags if n == 'ST01'), None)
    if seat is None:
        raise ValueError(f'{src.name}: no seat tag ST01 to place the handles from')
    lod0 = min(i.chunk for i in car.instances)
    insts = [i for i in car.instances if i.chunk == lod0]
    wheels = _part_groups(insts, tags)
    hinges = [i.matrix[12:15] for i in insts if i.index not in wheels and abs(i.matrix[12]) >= SIDE_MIN_X]
    hinge_x = {}
    for sign in (1, -1):
        side = [h for h in hinges if h[0] * sign > 0]
        if side:
            hinge_x[sign] = max(abs(h[0]) for h in side)   # outermost: inner pivots are the wheel, seats
    if not hinge_x:
        raise ValueError(f'{src.name}: no door hinge found beside the body')
    driver = 1 if seat[0] > 0 else -1
    outer = _outer_x(car, insts)
    new = []
    for name, sign in (('DH01', driver), ('DH02', -driver)):
        x = max(hinge_x.get(sign, hinge_x.get(-sign)), outer[sign])
        new.append((name, (round(sign * x), round(seat[1] + HANDLE_ABOVE_SEAT), round(seat[2] - HANDLE_BEHIND_SEAT))))
    chunks = list(car.chunks)
    c = chunks[ti]
    chunks[ti] = bnt.Chunk(c.tag, c.cid, bnt.append_tags(c.data, new), c.tag8)
    blob = bnt.write_chunks(chunks)
    out.write_bytes(blob)
    return [f'{out}: {len(blob):#x} bytes, added ' + ' '.join(f'{n}{p}' for n, p in new)]


def verify(path: Path, base: Path | None = None, limit: int | None = None, game: str | None = None) -> list[str]:
    """Walk a .bnt the way the game's loader does and check every packet; compare with a base file."""
    blob = path.read_bytes()
    car = load_car(blob, game)
    limit = _limit(car.game, limit)
    problems = []
    tris = verts = 0
    for mid, ci in car.models.items():
        data = car.chunks[ci].data
        m = bnt.decode_model(data, car.game)
        fresh = [bnt.Submesh(s.tex, s.flags, s.sflags, s.batches, link=s.link) for s in m.subs]
        if bnt.encode_model(bnt.Model(m.sphere, fresh, m.tail, car.game)) != data:
            problems.append(f'm{mid:x}: packets do not re-encode identically')
        for s in m.subs:
            for b in s.batches:
                if not 3 <= len(b.pos) <= bnt.BATCH_MAX:
                    problems.append(f'm{mid:x}: batch of {len(b.pos)} vertices')
                if any(n[2] & bnt.DRAW_BIT for n in b.nrm[:2]):
                    problems.append(f'm{mid:x}: draw bit set on the first two vertices of a batch')
                verts += len(b.pos)
                tris += len(bnt.strip_triangles(b))
    for inst in car.instances:
        if inst.mid not in car.models:
            problems.append(f'instance {inst.chunk}/{inst.index}: model {inst.mid:x} missing')
    problems += [f'{c.tag.decode()}#{i}: size {len(c.data):#x} not a multiple of {bnt.CHUNK_ALIGN}'
                 for i, c in enumerate(car.chunks) if len(c.data) % bnt.CHUNK_ALIGN]
    if limit is not None and len(blob) > limit:
        problems.append(f'size {len(blob):#x} > {limit:#x}')
    lines = [f'{path.name} ({car.game}): {len(blob):#x} bytes, {len(car.models)} models, {len(car.instances)} instances, '
             f'{len(car.textures)} textures, {verts} strip vertices, {tris} triangles']
    if base is not None:
        old = bnt.read_chunks(base.read_bytes())
        diff = [f'{c.tag.decode()}#{i}' for i, (c, o) in enumerate(zip(bnt.read_chunks(blob), old)) if c.data != o.data]
        lines.append(f'changed chunks vs {base.name}: {len(diff)} {diff[:12]}')
    return lines + (problems or ['OK'])


def extract(pak: Path, names: list[str], out_dir: Path, iso: bool = False) -> list[str]:
    base = pack.iso_file_offset(pak, 'PACK_EE.PAK') if iso else 0
    out_dir.mkdir(parents=True, exist_ok=True)
    done = []
    patterns = [n.lower().replace('/', '\\') for n in names]
    for pf in pack.list_files(pak, base):
        if any(fnmatch.fnmatchcase(pf.name, n) for n in patterns):
            (out_dir / pf.name.split('\\')[-1]).write_bytes(pack.read(pak, pf, base))
            done.append(f'{pf.name} {pf.size:#x}')
    return done


def inject(target: Path, name: str, data_path: Path, iso: bool = False) -> str:
    base = pack.iso_file_offset(target, 'PACK_EE.PAK') if iso else 0
    pf = pack.find(target, name, base)
    data = data_path.read_bytes()
    pack.inject(target, pf, data, base)
    return f'{name}: {len(data):#x} bytes written at sector {pf.sector:#x} (was {pf.size:#x})'
