"""Player workflow behind the UI (no tkinter): open a game, list its cars, export one for Blender,
import the edited glTF, install the result into a copy of the game.

Work folder per car: `<work root>/<game file stem>/<car>/` with `<car>.bnt` (original from the
game), `export/` (glTF + PNG + previews for Blender) and `<car>_new.bnt` (the last import).
"""
import json
import shutil
from dataclasses import dataclass, replace
from pathlib import Path

import bnt
import convert
import pack

WORK_ROOT = Path.home() / 'Documents' / 'bnttool'
SETTINGS = WORK_ROOT / 'settings.json'
CAR_PREFIX = 'cars\\'
CAR_SUFFIX = '.bnt'
NO_LIMIT_CHECK = 1 << 30
# The Getaway bodies that spawn but cannot be entered: no door-handle tags.
DOOR_HANDLE_CARS = ('cortina', 'granada', 'golf', 'golfmod', 'bentley', 'merc280', 'voyager', 'ltransit', 'vr4',
                    'parklag')


@dataclass
class Game:
    path: Path              # PACK_EE.PAK or an .iso image
    base: int               # byte offset of the pack inside path
    cars: list[pack.PackFile]


@dataclass
class ImportResult:
    lines: list[str]        # import + verify log
    new_bnt: Path
    size: int
    room: int               # bytes the original file occupies in the pack (install limit)
    slot_limit: int | None  # the game's car-slot buffer, None when unknown
    ok: bool                # verify passed and the file fits both limits


def open_game(path: Path) -> Game:
    """Read the car list of a PACK_EE.PAK or a game ISO."""
    base = pack.base_offset(path)
    cars = [pf for pf in pack.list_files(path, base) if pf.name.startswith(CAR_PREFIX) and pf.name.endswith(CAR_SUFFIX)]
    if not cars:
        raise ValueError(f'{path.name}: no cars\\*.bnt files (not a Getaway / Black Monday pack?)')
    return Game(path, base, sorted(cars, key=lambda pf: pf.name))


def car_name(pf: pack.PackFile) -> str:
    return pf.name[len(CAR_PREFIX):-len(CAR_SUFFIX)]


def car_dir(game: Game, pf: pack.PackFile) -> Path:
    return WORK_ROOT / game.path.stem / car_name(pf)


def exported_gltf(game: Game, pf: pack.PackFile) -> Path:
    return car_dir(game, pf) / 'export' / f'{car_name(pf)}.gltf'


def export_car(game: Game, pf: pack.PackFile) -> list[str]:
    """Copy the car out of the game and convert it to glTF + PNG in its work folder."""
    d = car_dir(game, pf)
    d.mkdir(parents=True, exist_ok=True)
    original = d / f'{car_name(pf)}{CAR_SUFFIX}'
    original.write_bytes(pack.read(game.path, pf, game.base))
    return [convert.export(original, d / 'export', game.path)]


def import_car(game: Game, pf: pack.PackFile, gltf_path: Path) -> ImportResult:
    """Put an edited glTF (and edited tex_*.png) onto the original car and check the result."""
    d = car_dir(game, pf)
    original = d / f'{car_name(pf)}{CAR_SUFFIX}'
    if not original.exists():
        raise FileNotFoundError(f'{original} missing: export the car first')
    # Blender's "glTF Separate" writes the textures next to the .gltf; otherwise use the export folder.
    tex_dir = gltf_path.parent if any(gltf_path.parent.glob('tex_*.png')) else d / 'export'
    new = d / f'{car_name(pf)}_new{CAR_SUFFIX}'
    lines = convert.import_gltf(original, gltf_path, new, tex_dir, limit=NO_LIMIT_CHECK)
    lines += convert.verify(new, original, limit=NO_LIMIT_CHECK)
    size = new.stat().st_size
    room = (pf.size + pack.SECTOR - 1) // pack.SECTOR * pack.SECTOR
    slot = convert.SLOT_BUFFER.get(bnt.detect_game(bnt.read_chunks(original.read_bytes())))
    ok = lines[-1] == 'OK' and size <= room and (slot is None or size <= slot)
    return ImportResult(lines, new, size, room, slot, ok)


def undo_file(game: Game) -> Path:
    return WORK_ROOT / game.path.stem / 'undo' / 'undo.json'


def save_undo(game: Game, pf: pack.PackFile) -> None:
    """Keep the original sectors and pool entry of a file before the first in-place write; later writes keep
    that first copy, so `restore` always returns the untouched game."""
    path = undo_file(game)
    records = json.loads(path.read_text(encoding='utf-8')) if path.exists() else {}
    if pf.name in records:
        return
    path.parent.mkdir(parents=True, exist_ok=True)
    room = (pf.size + pack.SECTOR - 1) // pack.SECTOR * pack.SECTOR
    data_file = path.parent / f'{car_name(pf)}.bin'
    with game.path.open('rb') as f:
        f.seek(game.base + pf.sector * pack.SECTOR)
        data_file.write_bytes(f.read(room))
        f.seek(pf.pool_pos)
        entry = f.read(pack.POOL_ENTRY_MAX)
    records[pf.name] = {'offset': game.base + pf.sector * pack.SECTOR, 'data': data_file.name,
                        'pool_pos': pf.pool_pos, 'pool': entry.hex()}
    path.write_text(json.dumps(records, indent=1), encoding='utf-8')


def restore(game: Game) -> list[str]:
    """Undo every in-place install into this game file."""
    path = undo_file(game)
    if not path.exists():
        raise FileNotFoundError(f'no in-place changes recorded for {game.path.name}')
    records = json.loads(path.read_text(encoding='utf-8'))
    with game.path.open('r+b') as f:
        for name, r in records.items():
            f.seek(r['offset'])
            f.write((path.parent / r['data']).read_bytes())
            f.seek(r['pool_pos'])
            f.write(bytes.fromhex(r['pool']))
    path.replace(path.with_suffix('.restored.json'))   # a second restore overwrites the old record
    return [f'{name}: restored' for name in records] + [f'{game.path.name}: original again ({path.parent})']


def install(game: Game, pf: pack.PackFile, data_path: Path, copy_path: Path, in_place: bool = False) -> list[str]:
    """Write a car file into a copy of the game (created from the game file when missing), or with `in_place`
    into the game file itself after recording an undo copy."""
    if copy_path.resolve() == game.path.resolve() and not in_place:
        raise ValueError('choose a copy, or --in-place (keeps an undo copy for `restore`)')
    lines = []
    if in_place:
        save_undo(game, pf)
    elif not copy_path.exists():
        shutil.copyfile(game.path, copy_path)
        lines.append(f'copied {game.path.name} -> {copy_path}')
    base = pack.base_offset(copy_path)
    data = data_path.read_bytes()
    target = pack.find(copy_path, pf.name, base)
    # An earlier install may have shrunk the size field; the room is what the original file occupied.
    target = replace(target, size=max(target.size, pf.size))
    pack.inject(copy_path, target, data, base)
    return lines + [f'{pf.name}: {len(data):#x} bytes installed in {copy_path.name}']


def add_door_handles(game: Game, copy_path: Path | None, in_place: bool = False) -> list[str]:
    """Make the non-enterable bodies enterable: each car is read from the player's own game, gets door-handle
    tags and is installed into the copy (created when missing), or with `in_place` into the game itself."""
    copy_path = game.path if in_place else copy_path
    if copy_path is None or (copy_path.resolve() == game.path.resolve() and not in_place):
        raise ValueError('choose a copy (-o), or --in-place (keeps an undo copy for `restore`)')
    lines = []
    todo = [pf for pf in game.cars if car_name(pf) in DOOR_HANDLE_CARS]
    if not todo or bnt.detect_game(bnt.read_chunks(pack.read(game.path, todo[0], game.base))) != bnt.GAME_G1:
        raise ValueError(f'{game.path.name}: not The Getaway (the door-handle list is for its cars only)')
    for pf in todo:
        d = car_dir(game, pf)
        d.mkdir(parents=True, exist_ok=True)
        original, new = d / f'{car_name(pf)}{CAR_SUFFIX}', d / f'{car_name(pf)}_doors{CAR_SUFFIX}'
        original.write_bytes(pack.read(game.path, pf, game.base))
        try:
            lines += convert.add_door_handles(original, new)
        except ValueError as e:
            lines.append(f'{pf.name}: skipped ({e})')
            continue
        lines += install(game, pf, new, copy_path, in_place)
    return lines


def load_settings() -> dict[str, str]:
    try:
        with SETTINGS.open(encoding='utf-8') as f:
            return json.load(f)
    except (FileNotFoundError, json.JSONDecodeError):
        return {}


def save_settings(values: dict[str, str]) -> None:
    WORK_ROOT.mkdir(parents=True, exist_ok=True)
    with SETTINGS.open('w', encoding='utf-8') as f:
        json.dump(values, f, indent=1)
