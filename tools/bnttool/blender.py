"""Find a Blender install and run the preview renderer (`blender_shots.py`) in it."""
import os
import shutil
import subprocess
from pathlib import Path

SHOTS_SCRIPT = Path(__file__).with_name('blender_shots.py')
INSTALL_ROOT = Path(os.environ.get('ProgramFiles', 'C:/Program Files')) / 'Blender Foundation'


def find_blender() -> Path | None:
    """blender on PATH, else the newest `Blender Foundation/Blender x.y/blender.exe`."""
    on_path = shutil.which('blender')
    if on_path:
        return Path(on_path)
    found = sorted(INSTALL_ROOT.glob('Blender */blender.exe'),
                   key=lambda p: [int(v) for v in p.parent.name.split()[-1].split('.') if v.isdigit()])
    return found[-1] if found else None


def open_gltf(gltf: Path, blender: Path | None = None) -> None:
    """Start Blender (not waiting) with an empty scene and the glTF imported."""
    exe = blender or find_blender()
    if exe is None or not exe.exists():
        raise FileNotFoundError(f'Blender not found ({exe}): install it from blender.org')
    expr = ('import bpy\n'
            'for o in list(bpy.data.objects): bpy.data.objects.remove(o)\n'
            f'bpy.ops.import_scene.gltf(filepath={str(gltf.resolve())!r})')
    subprocess.Popen([str(exe), '--python-expr', expr])


def shots(target: Path, blender: Path | None = None, pose: bool = False) -> list[str]:
    """Render preview PNGs beside the glTF file(s) at target; returns Blender's SHOTS/EMPTY lines."""
    if not target.exists():
        raise FileNotFoundError(f'{target} does not exist')
    exe = blender or find_blender()
    if exe is None or not exe.exists():
        raise FileNotFoundError(f'Blender not found ({exe}): install it or pass --blender')
    cmd = [str(exe), '-b', '--factory-startup', '-P', str(SHOTS_SCRIPT), '--', str(target.resolve())]
    if pose:
        cmd.append('--pose')
    run = subprocess.run(cmd, capture_output=True, text=True, encoding='utf-8', errors='replace', check=False)
    lines = [ln for ln in run.stdout.splitlines() if ln.startswith(('SHOTS ', 'EMPTY '))]
    if run.returncode != 0 or not lines:
        raise ValueError(f'Blender failed ({run.returncode}): {(run.stderr or run.stdout)[-400:]}')
    return lines
