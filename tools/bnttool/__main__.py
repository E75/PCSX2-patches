"""bnttool - The Getaway (SCUS-97133) and Black Monday (SCES-52758) car .bnt <-> glTF + PNG.

What it is for: the PCSX2 menu can spawn unused/beta cars that the game never finished. `doors` patches a COPY of
your own, officially bought Getaway disc image so ten of them get door handles and can be entered and driven.
Optional: the menu patch works without it, but those ten cars then cannot be entered. Nothing from the game
is shipped; the tool only edits the image you give it. Python 3.10+, standard library only.

  python tools/bnttool                (no arguments: open the window)
  python tools/bnttool extract <PACK_EE.PAK|iso> "cars\\aston.bnt" -o DIR [--iso]
  python tools/bnttool export  aston.bnt -o DIR [--pack PACK_EE.PAK]
  python tools/bnttool import  aston.bnt edited.gltf -o new.bnt [--tex-dir DIR] [--limit 0x47400]
  python tools/bnttool replace aston.bnt mycar.gltf -o new.bnt [--limit 0x47400]
  python tools/bnttool handles cortina.bnt -o cortina_dh.bnt
  python tools/bnttool doors   <your Getaway iso> -o <copy.iso> | --in-place   (all non-enterable cars at once)
  python tools/bnttool restore <your Getaway iso>   (undo --in-place)
  python tools/bnttool verify  new.bnt [--base aston.bnt]
  python tools/bnttool inject  <copy of PACK_EE.PAK|iso> "cars\\aston.bnt" new.bnt [--iso]
  python tools/bnttool shots   <car.gltf|export folder> [--pose] [--blender EXE]

export/import/verify detect the game from the file; --game g1|bm overrides it.
"""
import argparse
import sys
from pathlib import Path

import blender
import convert
import project
from bnt import GAMES

LIMIT_HELP = "max file size (default: the game's car slot, none for bm)"


def door_summary(lines: list[str], image: Path) -> list[str]:
    """Final status of `doors`: DONE (exit 0) or FAILED (exit 1), so the player knows if it worked."""
    patched = sum('installed in' in line for line in lines)
    fine = sum('already has door handles' in line for line in lines)
    failed = [line for line in lines if ': skipped (' in line and 'already has door handles' not in line]
    if failed or patched + fine == 0:
        sys.exit('\n'.join(lines + ['FAILED: not every car could be patched (see the lines above).']))
    return [f'DONE: {patched} cars patched, {fine} already fine. Image: {image}',
            'Next: cold boot this image in PCSX2 (not from an old savestate).']


def main() -> None:
    if len(sys.argv) == 1:
        import ui  # tkinter loads only for the window
        ui.main()
        return
    ap = argparse.ArgumentParser(prog='bnttool', description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = ap.add_subparsers(dest='cmd', required=True)
    p = sub.add_parser('extract', help='copy files out of the pack (wildcards * allowed)')
    p.add_argument('pack', type=Path)
    p.add_argument('names', nargs='+')
    p.add_argument('-o', '--out', type=Path, required=True)
    p.add_argument('--iso', action='store_true', help='pack is inside this ISO image')
    p = sub.add_parser('export', help='.bnt -> glTF + PNG')
    p.add_argument('bnt', type=Path)
    p.add_argument('-o', '--out', type=Path, required=True)
    p.add_argument('--pack', type=Path, help='PACK_EE.PAK for shared cars\\<id>.gim textures')
    p.add_argument('--game', choices=GAMES)
    p = sub.add_parser('import', help='edited glTF + PNG onto a base .bnt')
    p.add_argument('base', type=Path)
    p.add_argument('gltf', type=Path)
    p.add_argument('-o', '--out', type=Path, required=True)
    p.add_argument('--tex-dir', type=Path, help='folder with tex_<id>*.png (default: the glTF folder)')
    p.add_argument('--limit', type=lambda s: int(s, 0), help=LIMIT_HELP)
    p.add_argument('--game', choices=GAMES)
    p = sub.add_parser('replace', help='free Blender car (body, glass, wheel, door_L/R) into the slots of a base .bnt')
    p.add_argument('base', type=Path)
    p.add_argument('gltf', type=Path)
    p.add_argument('-o', '--out', type=Path, required=True)
    p.add_argument('--limit', type=lambda s: int(s, 0), help=LIMIT_HELP)
    p.add_argument('--game', choices=GAMES)
    p = sub.add_parser('handles', help='add door-handle tags DH01/DH02 so the player can enter the car')
    p.add_argument('bnt', type=Path)
    p.add_argument('-o', '--out', type=Path, required=True)
    p.add_argument('--game', choices=GAMES)
    p = sub.add_parser('doors', help='copy of your game where the 10 non-enterable Getaway cars get door handles')
    p.add_argument('game', type=Path, help='your game ISO or PACK_EE.PAK (written only with --in-place)')
    out = p.add_mutually_exclusive_group(required=True)
    out.add_argument('-o', '--out', type=Path, help='the copy (created when missing)')
    out.add_argument('--in-place', action='store_true', help='patch the game file itself; `restore` undoes it')
    p = sub.add_parser('restore', help='undo every --in-place change to a game file')
    p.add_argument('game', type=Path)
    p = sub.add_parser('verify', help='walk a .bnt like the game loader')
    p.add_argument('bnt', type=Path)
    p.add_argument('--base', type=Path)
    p.add_argument('--limit', type=lambda s: int(s, 0), help=LIMIT_HELP)
    p.add_argument('--game', choices=GAMES)
    p = sub.add_parser('inject', help='overwrite a pack file in place (work on a copy!)')
    p.add_argument('target', type=Path)
    p.add_argument('name')
    p.add_argument('data', type=Path)
    p.add_argument('--iso', action='store_true')
    p = sub.add_parser('shots', help='render front/rear/side PNGs beside exported glTFs (needs Blender)')
    p.add_argument('target', type=Path)
    p.add_argument('--pose', action='store_true', help='one 3/4 shot with the left door open, wheels steered')
    p.add_argument('--blender', type=Path, help='blender.exe (default: PATH, then Program Files)')
    a = ap.parse_args()
    try:
        if a.cmd == 'extract':
            lines = convert.extract(a.pack, a.names, a.out, a.iso)
        elif a.cmd == 'export':
            lines = [convert.export(a.bnt, a.out, a.pack, a.game)]
        elif a.cmd == 'import':
            lines = convert.import_gltf(a.base, a.gltf, a.out, a.tex_dir or a.gltf.parent, a.limit, a.game)
        elif a.cmd == 'replace':
            lines = convert.replace_car(a.base, a.gltf, a.out, a.limit, a.game)
        elif a.cmd == 'handles':
            lines = convert.add_door_handles(a.bnt, a.out, a.game)
        elif a.cmd == 'doors':
            print(f'Reading {a.game} and adding door handles to the unused/beta cars (this can take a minute)...', flush=True)
            lines = project.add_door_handles(project.open_game(a.game), a.out, a.in_place)
            lines += door_summary(lines, a.game if a.in_place else a.out)
        elif a.cmd == 'restore':
            print(f'Restoring the original cars in {a.game}...', flush=True)
            lines = project.restore(project.open_game(a.game))
            lines.append('DONE: the original cars are back.')
        elif a.cmd == 'verify':
            lines = convert.verify(a.bnt, a.base, a.limit, a.game)
        elif a.cmd == 'shots':
            lines = blender.shots(a.target, a.blender, a.pose)
        else:
            lines = [convert.inject(a.target, a.name, a.data, a.iso)]
    except (ValueError, FileNotFoundError, OSError) as e:
        sys.exit(f'FAILED: {e}')
    print('\n'.join(lines))


if __name__ == '__main__':
    main()
