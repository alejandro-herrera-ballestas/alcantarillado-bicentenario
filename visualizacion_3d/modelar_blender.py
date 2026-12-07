"""Genera una escena editable y una tapa FBX reutilizable por Unity."""

import argparse
import json
from math import cos, pi, sin, tau
from pathlib import Path
import sys

import bpy
from mathutils import Vector


def material(name, rgb, metallic=0.0, roughness=0.6):
    mat = bpy.data.materials.new(name)
    mat.diffuse_color = (*rgb, 1)
    mat.use_nodes = True
    bsdf = mat.node_tree.nodes.get("Principled BSDF")
    bsdf.inputs["Base Color"].default_value = mat.diffuse_color
    bsdf.inputs["Metallic"].default_value = metallic
    bsdf.inputs["Roughness"].default_value = roughness
    return mat


def add_grain(mat, scale, strength):
    nodes = mat.node_tree.nodes
    links = mat.node_tree.links
    texture = nodes.new("ShaderNodeTexNoise")
    texture.inputs["Scale"].default_value = scale
    texture.inputs["Detail"].default_value = 3
    bump = nodes.new("ShaderNodeBump")
    bump.inputs["Strength"].default_value = strength
    bump.inputs["Distance"].default_value = .035
    links.new(texture.outputs["Fac"], bump.inputs["Height"])
    links.new(bump.outputs["Normal"], nodes.get("Principled BSDF").inputs["Normal"])


def annulus(name, outer, inner, length, mat, opening=0, segments=64):
    """Construye dos paredes y sus bordes con una abertura longitudinal opcional."""
    vertices = []
    for i in range(segments + 1):
        angle = pi / 2 + opening / 2 + (tau - opening) * i / segments
        for radius, z in [(outer, 0), (outer, length), (inner, 0), (inner, length)]:
            vertices.append((radius * cos(angle), radius * sin(angle), z))
    faces = []
    for i in range(segments):
        a, b = i * 4, (i + 1) * 4
        faces.extend([(a, b, b+1, a+1), (a+2, a+3, b+3, b+2),
                      (a, a+2, b+2, b), (a+1, b+1, b+3, a+3)])
    if opening:
        faces.extend([(0, 1, 3, 2), tuple(segments * 4 + i for i in (0, 2, 3, 1))])
    mesh = bpy.data.meshes.new(name)
    mesh.from_pydata(vertices, [], faces)
    mesh.update()
    obj = bpy.data.objects.new(name, mesh)
    bpy.context.collection.objects.link(obj)
    obj.data.materials.append(mat)
    bevel = obj.modifiers.new("Cantos redondeados", "BEVEL")
    bevel.width = min(.018, (outer - inner) * .22)
    bevel.segments = 2
    bevel.limit_method = "ANGLE"
    return obj


def cylinder(name, radius, depth, location, mat):
    bpy.ops.mesh.primitive_cylinder_add(vertices=48, radius=radius, depth=depth, location=location)
    obj = bpy.context.object
    obj.name = name
    obj.data.materials.append(mat)
    return obj


def make_cover(fbx, metal):
    cover = cylinder("Tapa de fundición", 0.49, 0.09, (0, 0, 0), metal)
    bevel = cover.modifiers.new("Borde biselado", "BEVEL")
    bevel.width = 0.018
    bevel.segments = 3
    for x in range(-3, 4):
        for y in range(-3, 4):
            if x*x + y*y > 13:
                continue
            bpy.ops.mesh.primitive_cube_add(size=1, location=(x * 0.105, y * 0.105, 0.05))
            tile = bpy.context.object
            tile.dimensions = (0.078, 0.021, 0.019)
            tile.rotation_euler.z = pi / 4 if (x+y) % 2 else -pi / 4
            tile.data.materials.append(metal)
            tile.parent = cover
    bpy.ops.object.select_all(action="DESELECT")
    cover.select_set(True)
    for child in cover.children:
        child.select_set(True)
    bpy.ops.export_scene.fbx(filepath=str(fbx), use_selection=True, add_leaf_bones=False)
    return cover


def position(record):
    return Vector((record["x"], record["z"], record["y"]))


def aim(obj, target):
    obj.rotation_euler = (Vector(target) - obj.location).to_track_quat("-Z", "Y").to_euler()


def build(data_path, scene_path, fbx_path):
    data = json.loads(data_path.read_text(encoding="utf-8-sig"))
    bpy.ops.wm.read_factory_settings(use_empty=True)
    concrete = material("Hormigón", (0.40, 0.43, 0.46))
    clay = material("Tubería vitrificada", (0.57, 0.24, 0.11), roughness=0.36)
    metal = material("Fundición", (0.10, 0.13, 0.15), metallic=0.62)
    source = material("Entrada de escorrentía", (0.11, 0.51, 0.63))
    sink = material("Descarga PTAR", (0.36, 0.27, 0.58))
    ground = material("Base de exposición", (0.10, 0.15, 0.18))
    add_grain(concrete, 32, .46)
    add_grain(clay, 18, .19)
    cover = make_cover(fbx_path, metal)
    for node in data["nodes"]:
        xy = position(node)
        mat = source if node["source"] else sink if node["sink"] else concrete
        shaft = annulus("Pozo " + node["id"], 0.57, 0.45, 2.1, mat, pi * 0.54)
        shaft.location = (xy.x, xy.y, -2.05)
        shaft["node_id"] = node["id"]
        cylinder("Fondo " + node["id"], 0.57, 0.14, (xy.x, xy.y, -2.05), concrete)
        collar = annulus("Brocal " + node["id"], 0.64, 0.43, 0.13, metal)
        collar.location = (xy.x, xy.y, 0.03)
        for index in range(5):
            bpy.ops.mesh.primitive_cube_add(size=1, location=(xy.x, xy.y - .37, -.33 - index * .29))
            rung = bpy.context.object
            rung.name = "Peldaño " + node["id"]
            rung.dimensions = (.27, .15, .055)
            rung.data.materials.append(metal)
        lid = cover.copy()
        bpy.context.collection.objects.link(lid)
        lid.location = (xy.x + 0.77, xy.y + 0.12, 0.13)
        for stud in cover.children:
            copy = stud.copy()
            bpy.context.collection.objects.link(copy)
            copy.parent = lid
    for child in list(cover.children):
        bpy.data.objects.remove(child, do_unlink=True)
    bpy.data.objects.remove(cover, do_unlink=True)

    for pipe in data["pipes"]:
        points = [position(point) for point in pipe["points"]]
        radius = max(0.16, pipe["diameter_m"] * 0.85)
        for index, (a, b) in enumerate(zip(points, points[1:])):
            direction = b - a
            if direction.length < 0.001:
                continue
            barrel = annulus(f'{pipe["id"]} · tramo {index+1}', radius, radius * 0.83,
                             direction.length, clay, pi * 0.70)
            barrel.location = a
            barrel.rotation_euler = direction.to_track_quat("Z", "Y").to_euler()
            barrel["pipe_id"] = pipe["id"]
            barrel["diameter_m"] = pipe["diameter_m"]
            fitting = annulus("Manguito " + barrel.name, radius * 1.16, radius * 0.84, 0.34, metal)
            fitting.location = a.lerp(b, 0.40)
            fitting.rotation_euler = barrel.rotation_euler
            seal = annulus("Junta " + barrel.name, radius * 1.21, radius * .88, .08, concrete)
            seal.location = fitting.location + direction.normalized() * .12
            seal.rotation_euler = barrel.rotation_euler

    bpy.ops.mesh.primitive_cube_add(size=1, location=(0, 0, -2.45))
    slab = bpy.context.object
    slab.name = "Base de maqueta"
    slab.dimensions = (95, 58, .6)
    slab.data.materials.append(ground)
    world = bpy.data.worlds.new("Estudio")
    bpy.context.scene.world = world
    world.color = (0.27, 0.27, 0.27)
    bpy.ops.object.light_add(type="SUN", location=(12, -22, 32))
    light = bpy.context.object
    light.data.energy = 2.1
    light.data.angle = 0.3
    aim(light, (0, 5, 0))
    bpy.ops.object.camera_add(location=(45, -71, 72))
    camera = bpy.context.object
    camera.data.type = "ORTHO"
    camera.data.ortho_scale = 111
    aim(camera, (0, 0, -1))
    scene = bpy.context.scene
    scene.camera = camera
    scene.render.resolution_x = 2560
    scene.render.resolution_y = 1600
    scene.render.resolution_percentage = 100
    for screen in bpy.data.screens:
        for area in screen.areas:
            if area.type == "VIEW_3D":
                area.spaces.active.region_3d.view_perspective = "CAMERA"
                area.spaces.active.shading.color_type = "MATERIAL"
    bpy.ops.wm.save_as_mainfile(filepath=str(scene_path))
    print(f"MAQUETA_OK {len(data['nodes'])} pozos / {len(data['pipes'])} tuberías")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("network", type=Path)
    parser.add_argument("scene", type=Path)
    parser.add_argument("cover", type=Path)
    arguments = parser.parse_args(sys.argv[sys.argv.index("--") + 1:])
    build(arguments.network.resolve(), arguments.scene.resolve(), arguments.cover.resolve())
