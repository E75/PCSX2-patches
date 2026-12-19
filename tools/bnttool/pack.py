"""Read and patch files in The Getaway's SceeWh pack (PACK_EE.PAK), by name.

Named files live in a front-coded name pool after the directory records and the entry
table. A name is stored lower case with backslashes and the extension replaced by one
byte: 1 + its index in the header's extension table. Each pool entry holds the start
sector (u24), the shared-prefix length, the suffix length, a skip word, the size (u32,
bits 30-31 are flags) and in 'C' packs a u32 hash (`checksum`), then the suffix bytes.
"""
import struct
from dataclasses import dataclass
from pathlib import Path

SECTOR = 2048
HEADER = 0x198
RECORD = 0x74
EXT_TABLE = 0x114
EXT_TABLE_END = 0x190
SIZE_MASK = 0x3FFFFFFF
POOL_ENTRY_MAX = 15  # pool entry header incl. the 'C'-pack hash


@dataclass
class PackFile:
    name: str          # e.g. 'cars\\aston.bnt'
    sector: int        # start sector inside the pack
    size: int          # bytes
    pool_pos: int      # absolute pack offset of the pool entry


def _entry_header_size(header: bytes) -> int:
    return 15 if header[7:8] == b'C' else 11


def list_files(pack: Path, base: int = 0) -> list[PackFile]:
    """All named files in a pack; `base` is the pack's byte offset inside an ISO (0 for a .PAK)."""
    with pack.open('rb') as f:
        f.seek(base)
        header = f.read(0x200)
        count, entry_bytes = struct.unpack_from('<II', header, 0x190)
        pool_bytes = struct.unpack_from('<I', header, 0x1C)[0]
        pool_off = HEADER + RECORD * count + entry_bytes
        f.seek(base + pool_off)
        pool = f.read(pool_bytes)
    exts = header[EXT_TABLE:EXT_TABLE_END]
    hs = _entry_header_size(header)
    out = []
    p, prev = 0, b''
    while p + hs <= len(pool):
        e = pool[p:p + hs]
        prefix, suffix = e[3] & 0x7F, e[4]
        if prefix == 0 and suffix == 0:
            break
        name = prev[:prefix] + pool[p + hs:p + hs + suffix]
        prev = name
        text = name.decode('latin1')
        if name and name[-1] < 32:
            ext = exts[(name[-1] - 1) * 4:(name[-1] - 1) * 4 + 4].split(b'\0')[0].decode('latin1')
            text = f'{text[:-1]}.{ext}'
        size = struct.unpack_from('<I', e, 7)[0] & SIZE_MASK
        out.append(PackFile(text, e[0] | e[1] << 8 | e[2] << 16, size, base + pool_off + p))
        p += hs + suffix
    return out


def find(pack: Path, name: str, base: int = 0) -> PackFile:
    key = name.lower().replace('/', '\\')
    for pf in list_files(pack, base):
        if pf.name == key:
            return pf
    raise FileNotFoundError(f'{name} not in {pack}')


def read(pack: Path, pf: PackFile, base: int = 0) -> bytes:
    with pack.open('rb') as f:
        f.seek(base + pf.sector * SECTOR)
        return f.read(pf.size)


def iso_file_offset(iso: Path, filename: str) -> int:
    """Byte offset of a root-directory file in an ISO9660 image."""
    with iso.open('rb') as f:
        f.seek(16 * SECTOR)
        pvd = f.read(SECTOR)
        root_lba, root_len = struct.unpack_from('<I', pvd, 156 + 2)[0], struct.unpack_from('<I', pvd, 156 + 10)[0]
        f.seek(root_lba * SECTOR)
        directory = f.read(root_len)
    p = 0
    while p < len(directory):
        n = directory[p]
        if n == 0:
            p = (p // SECTOR + 1) * SECTOR
            continue
        ident = directory[p + 33:p + 33 + directory[p + 32]].decode('latin1').split(';')[0]
        if ident.upper() == filename.upper():
            return struct.unpack_from('<I', directory, p + 2)[0] * SECTOR
        p += n
    raise FileNotFoundError(f'{filename} not in {iso}')


def base_offset(path: Path) -> int:
    """Byte offset of PACK_EE.PAK: 0 for the pack itself, its file offset inside an .iso image."""
    return iso_file_offset(path, 'PACK_EE.PAK') if path.suffix.lower() == '.iso' else 0


def checksum(data: bytes) -> int:
    """'C'-pack hash: size XOR every u32 word (tail zero padded). The game re-reads a file whose hash
    mismatches forever (FUN_002a1f60), so its load callback never fires."""
    x = len(data)
    for (word,) in struct.iter_unpack('<I', data + bytes(-len(data) % 4)):
        x ^= word
    return x


def inject(pack: Path, pf: PackFile, data: bytes, base: int = 0) -> None:
    """Overwrite a file in place; it must fit in the sectors the original occupies."""
    room = (pf.size + SECTOR - 1) // SECTOR * SECTOR
    if len(data) > room:
        raise ValueError(f'{pf.name}: {len(data)} bytes do not fit in the original {room}')
    with pack.open('r+b') as f:
        f.seek(base)
        has_hash = _entry_header_size(f.read(8)) == 15
        f.seek(base + pf.sector * SECTOR)
        f.write(data + bytes(room - len(data)))
        f.seek(pf.pool_pos + 7)
        flags = struct.unpack('<I', f.read(4))[0] & ~SIZE_MASK
        f.seek(pf.pool_pos + 7)
        f.write(struct.pack('<I', flags | len(data)))
        if has_hash:
            f.write(struct.pack('<I', checksum(data)))
