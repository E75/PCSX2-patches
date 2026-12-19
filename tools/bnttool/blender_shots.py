"""Runs inside Blender: render front/rear/side previews of LOD0 next to each exported car glTF.

  blender -b -P blender_shots.py -- <car.gltf | folder> [--pose]

A folder renders every `*.gltf` in it and in its sub-folders. Output: `shot_front/rear/side.png`
(or `shot_pose.png` with the left door open and the front wheels steered) beside the glTF.
"""
import argparse
import math
import sys
from pathlib import Path

import bpy
from mathutils import Vector

WIDTH, HEIGHT = 800, 450
DISTANCE = 1.7          # camera distance in car lengths
DOOR_OPEN_DEG = 60
STEER_DEG = 25
# Blender after glTF import: car front = -Y, car left = +X.
VIEWS = {'front': (0, -1, 0.15), 'rear': (0, 1, 0.15), 'side': (1, 0, 0.1)}
POSE_VIEW = {'pose': (0.8, -1, 0.5)}


def _pose() -> None:
    for o in bpy.data.objects:
        if o.name.startswith('L0_door_L'):
            o.rotation_mode = 'XYZ'
            o.rotation_euler.z -= math.radians(DOOR_OPEN_DEG)
        if o.name in ('L0_wheel_FL', 'L0_wheel_FR'):
            o.rotation_mode = 'XYZ'
            o.rotation_euler.z += math.radians(STEER_DEG)


def render(gltf: Path, pose: bool) -> bool:
    """Render one car; False when LOD0 has no geometry."""
    bpy.ops.wm.read_factory_settings(use_empty=True)
    bpy.ops.import_scene.gltf(filepath=str(gltf))
    for o in bpy.data.objects:
        if o.name.startswith(('L1_', 'L2_', 'LOD1', 'LOD2')):
            o.hide_render = True
    if pose:
        _pose()
    bpy.context.view_layer.update()
    pts = [o.matrix_world @ Vector(c) for o in bpy.data.objects
           if o.type == 'MESH' and o.name.startswith('L0_') for c in o.bound_box]
    if not pts:
        return False
    lo = Vector([min(p[k] for p in pts) for k in range(3)])
    hi = Vector([max(p[k] for p in pts) for k in range(3)])
    ctr, size = (lo + hi) / 2, hi - lo
    sc = bpy.context.scene
    sc.render.engine = 'BLENDER_WORKBENCH'
    sc.display.shading.light = 'STUDIO'
    sc.display.shading.color_type = 'TEXTURE'
    sc.render.resolution_x, sc.render.resolution_y = WIDTH, HEIGHT
    sc.world = bpy.data.worlds.new('w')
    cam = bpy.data.objects.new('cam', bpy.data.cameras.new('cam'))
    sc.collection.objects.link(cam)
    sc.camera = cam
    cam.data.lens = 50
    for name, direction in (POSE_VIEW if pose else VIEWS).items():
        d = Vector(direction).normalized()
        cam.location = ctr + d * max(size) * DISTANCE
        cam.rotation_euler = (-d).to_track_quat('-Z', 'Y').to_euler()
        sc.render.filepath = str(gltf.parent / f'shot_{name}.png')
        bpy.ops.render.render(write_still=True)
    return True


def main() -> None:
    ap = argparse.ArgumentParser(prog='blender_shots')
    ap.add_argument('target', type=Path)
    ap.add_argument('--pose', action='store_true')
    a = ap.parse_args(sys.argv[sys.argv.index('--') + 1:] if '--' in sys.argv else [])
    target = a.target.resolve()  # Blender's working directory is not the caller's
    files = [target] if target.is_file() else sorted(target.glob('*.gltf')) + sorted(target.glob('*/*.gltf'))
    for g in files:
        print('SHOTS' if render(g, a.pose) else 'EMPTY', g.stem, flush=True)


if __name__ == '__main__':
    main()
