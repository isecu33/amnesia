"""Busto de un animal para su retrato de perfil (Blender 4.2 headless, D-076).

Uso (desde la raíz del repo):
  blender -b --python tools/portraits/portrait_render.py -- <animal> <salida.png>

Usa el FBX original (`assets/<animal>/<animal>.fbx`), nunca los rigs. Misma cámara,
giro y luces para los seis; solo cambia el encuadre (`FRAMING`), que iguala el
tamaño de la cabeza. Fondo transparente. `portrait_pixelate.py` hace el resto.
"""
import math
import os
import sys

import bpy
from mathutils import Vector

RENDER_PX = 768  # múltiplo de 32, 48 y 64: cada píxel final promedia un bloque entero
SAMPLES = 24
YAW_DEG = 20.0  # leve tres cuartos: se leen hocicos y picos sin perder los dos ojos
CAM_DIST = 4.0
CAM_RISE = 0.25

# lado del encuadre (m), margen sobre la coronilla (m) y desplazamiento horizontal (m).
FRAMING = {
    "oso": (0.36, 0.015, 0.0),
    "zorro": (0.32, 0.012, 0.0),
    "ciervo": (0.36, 0.010, 0.0),
    "buho": (0.27, 0.012, 0.0),
    "cuervo": (0.21, 0.012, 0.0),
    "serpiente": (0.25, 0.010, 0.0),
}

# nombre, energía, color, rotación (grados): clave cálida de vela, relleno y contraluz frío.
LIGHTS = (
    ("clave", 3.4, (1.0, 0.90, 0.76), (50, 0, -35)),
    ("relleno", 1.1, (0.78, 0.84, 1.0), (60, 0, 55)),
    ("contra", 4.0, (0.66, 0.80, 1.0), (-55, 0, 150)),
)
AMBIENT = 0.75


def load_mesh(animal: str) -> bpy.types.Object:
    bpy.ops.wm.read_factory_settings(use_empty=True)
    bpy.ops.import_scene.fbx(filepath=os.path.join("assets", animal, f"{animal}.fbx"))
    meshes = [o for o in bpy.data.objects if o.type == "MESH"]
    if len(meshes) != 1:
        raise SystemExit(f"{animal}: se esperaba una malla, hay {len(meshes)}")
    return meshes[0]


def matte_material(mesh: bpy.types.Object) -> None:
    """Solo color base, sin brillo: los reflejos se vuelven ruido al reducir."""
    for slot in mesh.material_slots:
        tree = slot.material.node_tree
        bsdf = next(n for n in tree.nodes if n.type == "BSDF_PRINCIPLED")
        base = bsdf.inputs["Base Color"].links[0].from_socket
        diffuse = tree.nodes.new("ShaderNodeBsdfDiffuse")
        out = next(n for n in tree.nodes if n.type == "OUTPUT_MATERIAL")
        tree.links.new(base, diffuse.inputs["Color"])
        tree.links.new(diffuse.outputs[0], out.inputs["Surface"])


def add_lights(scene: bpy.types.Scene) -> None:
    for name, energy, color, rot in LIGHTS:
        sun = bpy.data.lights.new(name, "SUN")
        sun.energy, sun.color, sun.angle = energy, color, math.radians(4)
        obj = bpy.data.objects.new(name, sun)
        obj.rotation_euler = [math.radians(a) for a in rot]
        scene.collection.objects.link(obj)
    world = bpy.data.worlds.new("w")
    world.use_nodes = True
    world.node_tree.nodes["Background"].inputs[1].default_value = AMBIENT
    world.node_tree.nodes["Background"].inputs[0].default_value = (1, 1, 1, 1)
    scene.world = world


def add_camera(scene: bpy.types.Scene, animal: str, top: float) -> None:
    side, margin, dx = FRAMING[animal]
    target = Vector((dx, 0, top + margin - side / 2))
    yaw = math.radians(YAW_DEG)
    cam = bpy.data.objects.new("cam", bpy.data.cameras.new("cam"))
    cam.data.type, cam.data.ortho_scale = "ORTHO", side
    cam.location = target + Vector((math.sin(yaw) * CAM_DIST, -math.cos(yaw) * CAM_DIST, CAM_RISE))
    cam.rotation_euler = (target - cam.location).to_track_quat("-Z", "Y").to_euler()
    scene.collection.objects.link(cam)
    scene.camera = cam


def main() -> None:
    animal, out = sys.argv[sys.argv.index("--") + 1 :][:2]
    mesh = load_mesh(animal)
    matte_material(mesh)
    scene = bpy.context.scene
    add_lights(scene)
    add_camera(scene, animal, max((mesh.matrix_world @ Vector(c)).z for c in mesh.bound_box))
    scene.render.engine = "CYCLES"
    scene.cycles.device, scene.cycles.samples, scene.cycles.seed = "CPU", SAMPLES, 0
    scene.cycles.use_denoising = False
    scene.view_settings.view_transform = "Standard"
    scene.render.film_transparent = True
    scene.render.resolution_x = scene.render.resolution_y = RENDER_PX
    scene.render.filepath = os.path.abspath(out)
    bpy.ops.render.render(write_still=True)


main()
