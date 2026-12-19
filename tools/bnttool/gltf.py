"""Minimal glTF 2.0 writer (.gltf + .bin) and reader (.gltf or .glb) for triangle meshes."""
import json
import math
import struct
from dataclasses import dataclass, field
from pathlib import Path

FLOAT, UBYTE, USHORT, UINT = 5126, 5121, 5123, 5125
ARRAY_BUFFER, ELEMENT_ARRAY_BUFFER = 34962, 34963
REPEAT = 10497
COMPONENTS = {'SCALAR': 1, 'VEC2': 2, 'VEC3': 3, 'VEC4': 4, 'MAT4': 16}
FORMATS = {FLOAT: 'f', UBYTE: 'B', USHORT: 'H', UINT: 'I'}


@dataclass
class Primitive:
    material: str
    positions: list[tuple[float, float, float]]
    normals: list[tuple[float, float, float]]
    uvs: list[tuple[float, float]]
    indices: list[int]


@dataclass
class Builder:
    doc: dict = field(default_factory=lambda: {
        'asset': {'version': '2.0', 'generator': 'bnttool'}, 'scenes': [{'nodes': [0]}], 'scene': 0,
        'nodes': [], 'meshes': [], 'materials': [], 'textures': [], 'images': [], 'samplers': [
            {'wrapS': REPEAT, 'wrapT': REPEAT}], 'accessors': [], 'bufferViews': [], 'buffers': []})
    blob: bytearray = field(default_factory=bytearray)
    material_ids: dict[str, int] = field(default_factory=dict)

    def _accessor(self, values: list, kind: str, ctype: int, target: int, minmax: bool = False) -> int:
        flat = [x for v in values for x in (v if isinstance(v, tuple) else (v,))]
        self.blob += bytes(-len(self.blob) % 4)
        data = struct.pack(f'<{len(flat)}{FORMATS[ctype]}', *flat)
        self.doc['bufferViews'].append({'buffer': 0, 'byteOffset': len(self.blob), 'byteLength': len(data), 'target': target})
        self.blob += data
        acc = {'bufferView': len(self.doc['bufferViews']) - 1, 'componentType': ctype, 'count': len(values), 'type': kind}
        if minmax:
            n = COMPONENTS[kind]
            acc['min'] = [min(v[k] for v in values) for k in range(n)]
            acc['max'] = [max(v[k] for v in values) for k in range(n)]
        self.doc['accessors'].append(acc)
        return len(self.doc['accessors']) - 1

    def material(self, name: str, image: str | None, cutout: bool = False) -> int:
        if name not in self.material_ids:
            mat = {'name': name, 'doubleSided': True, 'pbrMetallicRoughness': {'metallicFactor': 0.0, 'roughnessFactor': 1.0}}
            if cutout:
                mat['alphaMode'] = 'MASK'
            if image:
                self.doc['images'].append({'uri': image})
                self.doc['textures'].append({'source': len(self.doc['images']) - 1, 'sampler': 0})
                mat['pbrMetallicRoughness']['baseColorTexture'] = {'index': len(self.doc['textures']) - 1}
            self.doc['materials'].append(mat)
            self.material_ids[name] = len(self.doc['materials']) - 1
        return self.material_ids[name]

    def mesh(self, name: str, prims: list[Primitive], images: dict[str, str], cutouts: set[str] | None = None) -> int:
        out = []
        for p in prims:
            ctype = USHORT if len(p.positions) < 65536 else UINT
            out.append({'attributes': {
                'POSITION': self._accessor(p.positions, 'VEC3', FLOAT, ARRAY_BUFFER, True),
                'NORMAL': self._accessor(p.normals, 'VEC3', FLOAT, ARRAY_BUFFER),
                'TEXCOORD_0': self._accessor(p.uvs, 'VEC2', FLOAT, ARRAY_BUFFER)},
                'indices': self._accessor(p.indices, 'SCALAR', ctype, ELEMENT_ARRAY_BUFFER),
                'material': self.material(p.material, images.get(p.material), p.material in (cutouts or ()))})
        self.doc['meshes'].append({'name': name, 'primitives': out})
        return len(self.doc['meshes']) - 1

    def node(self, name: str, parent: int | None = None, **props: object) -> int:
        self.doc['nodes'].append({'name': name, **props})
        idx = len(self.doc['nodes']) - 1
        if parent is not None:
            self.doc['nodes'][parent].setdefault('children', []).append(idx)
        return idx

    def save(self, path: Path) -> None:
        bin_path = path.with_suffix('.bin')
        self.doc['buffers'] = [{'uri': bin_path.name, 'byteLength': len(self.blob)}]
        for key in ('textures', 'images', 'materials'):
            if not self.doc[key]:
                del self.doc[key]
        bin_path.write_bytes(bytes(self.blob))
        path.write_text(json.dumps(self.doc, indent=1), encoding='utf-8')


@dataclass
class Scene:
    meshes: dict[str, list[Primitive]]
    nodes: dict[str, tuple[str | None, list[float]]]   # node name -> (mesh name, local 4x4 column-major)


def _trs_matrix(node: dict) -> list[float]:
    if 'matrix' in node:
        return list(node['matrix'])
    tx, ty, tz = node.get('translation', [0, 0, 0])
    x, y, z, w = node.get('rotation', [0, 0, 0, 1])
    sx, sy, sz = node.get('scale', [1, 1, 1])
    r = [[1 - 2 * (y * y + z * z), 2 * (x * y + z * w), 2 * (x * z - y * w)],
         [2 * (x * y - z * w), 1 - 2 * (x * x + z * z), 2 * (y * z + x * w)],
         [2 * (x * z + y * w), 2 * (y * z - x * w), 1 - 2 * (x * x + y * y)]]
    # column-major: column k = rotation column k scaled by s[k]
    return [r[0][0] * sx, r[0][1] * sx, r[0][2] * sx, 0, r[1][0] * sy, r[1][1] * sy, r[1][2] * sy, 0,
            r[2][0] * sz, r[2][1] * sz, r[2][2] * sz, 0, tx, ty, tz, 1]


def column_scale(m: list[float]) -> tuple[float, float, float]:
    return tuple(math.sqrt(m[k * 4] ** 2 + m[k * 4 + 1] ** 2 + m[k * 4 + 2] ** 2) for k in range(3))


def load(path: Path) -> Scene:
    raw = path.read_bytes()
    if raw[:4] == b'glTF':
        jlen = struct.unpack_from('<I', raw, 12)[0]
        doc = json.loads(raw[20:20 + jlen])
        buffers = [raw[20 + jlen + 8:]]
    else:
        doc = json.loads(raw.decode('utf-8'))
        buffers = [(path.parent / b['uri']).read_bytes() for b in doc['buffers']]

    def accessor(i: int) -> list:
        acc = doc['accessors'][i]
        view = doc['bufferViews'][acc['bufferView']]
        n, fmt = COMPONENTS[acc['type']], FORMATS[acc['componentType']]
        size = struct.calcsize(fmt)
        stride = view.get('byteStride', n * size)
        start = view.get('byteOffset', 0) + acc.get('byteOffset', 0)
        buf = buffers[view['buffer']]
        out = [struct.unpack_from(f'<{n}{fmt}', buf, start + k * stride) for k in range(acc['count'])]
        if acc.get('normalized'):
            scale = {UBYTE: 255, USHORT: 65535}[acc['componentType']]
            out = [tuple(x / scale for x in v) for v in out]
        return [v[0] for v in out] if n == 1 else out

    materials = [m.get('name', f'mat{i}') for i, m in enumerate(doc.get('materials', []))]
    meshes = {}
    for mesh in doc.get('meshes', []):
        prims = []
        for p in mesh['primitives']:
            if p.get('mode', 4) != 4:
                raise ValueError(f"mesh {mesh.get('name')}: only triangle lists are supported")
            a = p['attributes']
            pos = accessor(a['POSITION'])
            nrm = accessor(a['NORMAL']) if 'NORMAL' in a else [(0.0, 1.0, 0.0)] * len(pos)
            uv = accessor(a['TEXCOORD_0']) if 'TEXCOORD_0' in a else [(0.0, 0.0)] * len(pos)
            idx = accessor(p['indices']) if 'indices' in p else list(range(len(pos)))
            prims.append(Primitive(materials[p['material']] if 'material' in p else '', pos, nrm, uv, idx))
        meshes[mesh.get('name', '')] = prims
    all_nodes = doc.get('nodes', [])
    parent_of = {c: i for i, n in enumerate(all_nodes) for c in n.get('children', [])}
    nodes = {}
    for i, node in enumerate(all_nodes):
        mesh_name = doc['meshes'][node['mesh']].get('name', '') if 'mesh' in node else None
        # Matrix relative to the LOD node: fold in group empties (wheel/door pivots) between them.
        m, p = _trs_matrix(node), parent_of.get(i)
        while p is not None and p in parent_of and not all_nodes[p].get('name', '').startswith('LOD'):
            m = _mat_mul(_trs_matrix(all_nodes[p]), m)
            p = parent_of.get(p)
        nodes[node.get('name', '')] = (mesh_name, m)
    return Scene(meshes, nodes)


def _mat_mul(a: list[float], b: list[float]) -> list[float]:
    """Column-major 4x4 product a*b."""
    return [sum(a[k * 4 + r] * b[c * 4 + k] for k in range(4)) for c in range(4) for r in range(4)]
