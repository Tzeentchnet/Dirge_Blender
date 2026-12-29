# SPDX-License-Identifier: GPL-3.0-or-later
"""Images and node materials."""
from collections import namedtuple

import bpy

SOURCE = "dirge_source"            # custom property that ties data to the file it came from


def image(decoded, source, name, raw_alpha=False):
    """Blender image of a decoded texture; an image already made from ``source`` is reused.

    ``raw_alpha`` stores PS2 alpha bytes verbatim (0..255 -> 0..1) so shaders can multiply
    by ``255/128`` to keep additive brightness above 1.0 inside packed PNGs."""
    for im in bpy.data.images:
        if (im.get(SOURCE) == source and tuple(im.size) == decoded.size
                and bool(im.get("dirge_raw_alpha", False)) == bool(raw_alpha)):
            return im
    width, height = decoded.size
    im = bpy.data.images.new(name, width, height, alpha=True)
    im.alpha_mode = "CHANNEL_PACKED"                      # alpha never changes the colour
    pixels = decoded.rgba_float_packed() if raw_alpha else decoded.rgba_float()
    im.pixels.foreach_set(pixels.ravel())
    im.update()
    im.pack()
    im[SOURCE] = source
    im["dirge_raw_alpha"] = bool(raw_alpha)
    return im


def highlight(decoded):
    """Blender image of the reflection map that all models share, or None without it."""
    return image(decoded, "program/highlight", "dirge_highlight") if decoded is not None else None


def atlas_image(frames, source, name):
    """Pack a list of uint8 RGBA arrays ``[H, W, 4]`` side-by-side into one packed image."""
    import numpy as np
    for im in bpy.data.images:
        if im.get(SOURCE) == source and im.get("dirge_atlas_frames") == len(frames):
            return im
    h, w = frames[0].shape[:2]
    strip = np.concatenate(frames, axis=1)
    im = bpy.data.images.new(name, w * len(frames), h, alpha=True)
    im.alpha_mode = "CHANNEL_PACKED"
    rgba = strip[::-1].astype(np.float32)
    rgba[..., :3] /= 255.0
    rgba[..., 3] = np.minimum(rgba[..., 3] / 128.0, 1.0)
    im.pixels.foreach_set(rgba.ravel())
    im.update()
    im.pack()
    im[SOURCE] = source
    im["dirge_atlas_frames"] = len(frames)
    return im


class _Tree:
    """Small helper that lays nodes out from left to right."""

    def __init__(self, material):
        self.tree = material.node_tree
        self.tree.nodes.clear()

    def add(self, kind, x, y, **values):
        node = self.tree.nodes.new(kind)
        node.location = x, y
        for key, value in values.items():
            setattr(node, key, value)
        return node

    def link(self, a, b):
        self.tree.links.new(a, b)

    def gamma(self, colour, value, x, y):
        node = self.add("ShaderNodeGamma", x, y)
        node.inputs["Gamma"].default_value = value
        if hasattr(colour, "is_linked"):
            self.link(colour, node.inputs["Color"])
        else:
            node.inputs["Color"].default_value = colour
        return node.outputs[0]

    def math(self, operation, a, b, x, y, clamp=False):
        node = self.add("ShaderNodeMath", x, y, operation=operation, use_clamp=clamp)
        for socket, value in zip(node.inputs, (a, b)):
            if isinstance(value, (int, float)):
                socket.default_value = value
            else:
                self.link(value, socket)
        return node.outputs[0]

    def mix(self, mode, factor, a, b, x, y):
        node = self.add("ShaderNodeMix", x, y, data_type="RGBA", blend_type=mode, clamp_result=False)
        inputs = {s.identifier: s for s in node.inputs}
        pairs = (("Factor_Float", factor), ("A_Color", a), ("B_Color", b))
        for key, value in pairs:
            if hasattr(value, "is_linked"):
                self.link(value, inputs[key])
            else:
                inputs[key].default_value = value
        return next(s for s in node.outputs if s.identifier == "Result_Color"), node


MATCAP = "Dirge reflection"

# picture: the map. not_on_opaque: nothing shows where the texture is opaque.
# coloured: the vertex colours tint the reflection too. normal: mesh attribute to use as normal.
Reflection = namedtuple("Reflection", "picture strength not_on_opaque coloured normal", defaults=(False, True, None))


def _matcap_group(attribute=None):
    """Texture coordinates of a reflection: half the normal as seen by the camera, plus a half.

    ``attribute``: mesh attribute that holds the normals, instead of those of the mesh."""
    name = "%s, %s" % (MATCAP, attribute) if attribute else MATCAP
    group = bpy.data.node_groups.get(name)
    if group:
        return group
    group = bpy.data.node_groups.new(name, "ShaderNodeTree")
    group.interface.new_socket("Vector", in_out="OUTPUT", socket_type="NodeSocketVector")
    nodes, links = group.nodes, group.links
    turn = nodes.new("ShaderNodeVectorTransform")
    turn.vector_type, turn.convert_from, turn.convert_to = "NORMAL", "WORLD", "CAMERA"
    if attribute:
        source = nodes.new("ShaderNodeAttribute")
        source.attribute_name, turn.convert_from = attribute, "OBJECT"
    else:
        source = nodes.new("ShaderNodeNewGeometry")
    scale = nodes.new("ShaderNodeVectorMath")
    scale.operation = "MULTIPLY_ADD"
    scale.inputs[1].default_value = 0.5, 0.5, 0.0
    scale.inputs[2].default_value = 0.5, 0.5, 0.0
    out = nodes.new("NodeGroupOutput")
    for i, node in enumerate((source, turn, scale, out)):
        node.location = 200 * i, 0
    links.new(source.outputs["Vector" if attribute else "Normal"], turn.inputs[0])
    links.new(turn.outputs[0], scale.inputs[0])
    links.new(scale.outputs[0], out.inputs[0])
    return group


def build(name, texture, blend="OPAQUE", shading="LIT", second_colour=None, reflection=None,
          two_sided=True, vertex_colour=True, scroll=False, alpha_scale=1.0, alpha_ref=None,
          flipbook=None):
    """Material that multiplies the texture with the vertex colours like the console did.

    blend: OPAQUE, ALPHA, ADD or SUBTRACT. shading: LIT (Principled) or UNLIT (emission).
    second_colour: colour attribute that the vertex colours fade to with the "Crossfade" value.
    scroll: add a "Scroll" mapping.
    reflection: a ``Reflection``. The texture's alpha masks it.
    alpha_scale: multiply texture alpha (e.g. 255/128 for raw PS2 additive alpha > 0x80).
    alpha_ref: GS alpha-test reference in [0, 2], recorded as custom property metadata.
    flipbook: optional ``(atlas_image, tile_count)`` for ``texanm.tad`` UV frame switching. The
    "Expression" value picks a tile, counted from 1; while it is 0, the "TadFrame" value does,
    counted from 0. Both start at 0, the untouched picture."""
    material = bpy.data.materials.new(name)
    if material.node_tree is None:
        material.use_nodes = True
    material.use_backface_culling = not two_sided
    material.surface_render_method = "BLENDED" if blend in ("ADD", "SUBTRACT") else "DITHERED"
    material["dirge_blend"] = blend
    if alpha_scale != 1.0:
        material["dirge_alpha_scale"] = float(alpha_scale)
    if alpha_ref is not None:
        material["dirge_alpha_ref"] = float(alpha_ref)
    t = _Tree(material)

    vector = None
    if flipbook is not None:
        atlas_im, frame_count = flipbook
        texture = atlas_im
        coordinates = t.add("ShaderNodeUVMap", -1560, 0, uv_map="UVMap")
        sep = t.add("ShaderNodeSeparateXYZ", -1380, 0)
        t.link(coordinates.outputs[0], sep.inputs[0])
        # Wrap U into [0, 1] and select a tile in a horizontal strip of frame_count tiles
        wrap_u = t.add("ShaderNodeMath", -1220, 80, operation="WRAP")
        wrap_u.inputs[1].default_value = 0.0
        wrap_u.inputs[2].default_value = 1.0
        t.link(sep.outputs["X"], wrap_u.inputs[0])
        frame_val = t.add("ShaderNodeValue", -1720, 200, name="TadFrame", label="TadFrame")
        chosen = t.add("ShaderNodeValue", -1720, 340, name="Expression", label="Expression")
        frame_val.outputs[0].default_value = chosen.outputs[0].default_value = 0.0
        pick = t.add("ShaderNodeMix", -1380, 260, data_type="FLOAT", clamp_factor=True)
        sockets = {s.identifier: s for s in pick.inputs}
        t.link(chosen.outputs[0], sockets["Factor_Float"])
        t.link(frame_val.outputs[0], sockets["A_Float"])
        t.link(t.math("SUBTRACT", chosen.outputs[0], 1.0, -1550, 340), sockets["B_Float"])
        tile = next(s for s in pick.outputs if s.identifier == "Result_Float")
        tile_u = t.math("ADD", wrap_u.outputs[0], tile, -1080, 120)
        scaled_u = t.math("MULTIPLY", tile_u, 1.0 / max(1, frame_count), -980, 120)
        comb = t.add("ShaderNodeCombineXYZ", -900, 40)
        t.link(scaled_u, comb.inputs["X"])
        t.link(sep.outputs["Y"], comb.inputs["Y"])
        vector = comb.outputs[0]
    elif scroll:
        coordinates = t.add("ShaderNodeUVMap", -1300, 0, uv_map="UVMap")
        mapping = t.add("ShaderNodeMapping", -1120, 0, name="Scroll", label="Scroll")
        t.link(coordinates.outputs[0], mapping.inputs["Vector"])
        vector = mapping.outputs[0]

    def sample(picture, x, y, uv):
        node = t.add("ShaderNodeTexImage", x, y, image=picture, width=240)
        if uv is not None:
            t.link(uv, node.inputs[0])
        return node

    def put(value, socket):
        if hasattr(value, "is_linked"):
            t.link(value, socket)
        else:
            socket.default_value = value

    colour, alpha = (1.0, 1.0, 1.0, 1.0), 1.0
    if texture is not None:
        node = sample(texture, -900, 0, vector)
        colour, alpha = node.outputs["Color"], node.outputs["Alpha"]
        t.tree.nodes.active = node
        if alpha_scale != 1.0:
            alpha = t.math("MULTIPLY", alpha, float(alpha_scale), -380, -200, clamp=(blend != "ADD"))
    if vertex_colour:
        attribute = t.add("ShaderNodeVertexColor", -620, -480, layer_name="Color")
        tint, tint_alpha = attribute.outputs["Color"], attribute.outputs["Alpha"]
        if second_colour is not None:
            attribute.location.x = -1500
            other = t.add("ShaderNodeVertexColor", -1500, -640, layer_name=second_colour)
            fade = t.add("ShaderNodeValue", -1500, -340, name="Crossfade", label="Crossfade").outputs[0]
            fade.default_value = 0.0
            # The console mixes what the screen shows, not light.
            tint, _n = t.mix("MIX", fade, t.gamma(tint, 1 / 2.2, -1300, -480),
                             t.gamma(other.outputs["Color"], 1 / 2.2, -1300, -640), -1120, -480)
            tint = t.gamma(tint, 2.2, -940, -480)
            change = t.math("SUBTRACT", other.outputs["Alpha"], tint_alpha, -1300, -800)
            tint_alpha = t.math("ADD", tint_alpha, t.math("MULTIPLY", change, fade, -1120, -800), -940, -800)
        colour, _n = t.mix("MULTIPLY", 1.0, colour, tint, -300, 60)
        alpha = t.math("MULTIPLY", alpha, tint_alpha, -120, -200, clamp=(blend != "ADD"))
    if reflection is not None:
        strength = float(reflection.strength)
        material["dirge_reflection"] = strength
        group = t.add("ShaderNodeGroup", -1120, 420, node_tree=_matcap_group(reflection.normal))
        shine = sample(reflection.picture, -900, 480, group.outputs[0]).outputs["Color"]
        if vertex_colour and reflection.coloured:
            shine, _n = t.mix("MULTIPLY", 1.0, shine, tint, -600, 420)
        # Blending by alpha masks the reflection along with the texture; otherwise it has to be done here.
        amount = t.math("MULTIPLY", 1.0 if blend == "ALPHA" else alpha, strength, -300, 620)
        amount.node.label = "Reflection Strength"
        if reflection.not_on_opaque:
            amount = t.math("MULTIPLY", amount, t.math("LESS_THAN", alpha, 0.999, -300, 780), -120, 620)
        # The console adds what the screen shows, not light.
        total, node = t.mix("ADD", amount, t.gamma(colour, 1 / 2.2, -300, 260), t.gamma(shine, 1 / 2.2, -300, 420), -120, 260)
        node.label = "Reflection"
        colour = t.gamma(total, 2.2, 60, 260)

    out = t.add("ShaderNodeOutputMaterial", 760, 0)
    if blend == "SUBTRACT":                                # darkens what is behind it
        amount, _n = t.mix("MIX", alpha, (0.0, 0.0, 0.0, 1.0), colour, 60, 0)
        invert = t.add("ShaderNodeInvert", 260, 0)
        t.link(amount, invert.inputs["Color"])
        surface = t.add("ShaderNodeBsdfTransparent", 440, 0)
        t.link(invert.outputs[0], surface.inputs[0])
        surface = surface.outputs[0]
    elif blend == "ADD" or shading == "UNLIT":
        emission = t.add("ShaderNodeEmission", 260, 0)
        put(colour, emission.inputs["Color"])
        surface = emission.outputs[0]
        if blend != "OPAQUE":
            clear = t.add("ShaderNodeBsdfTransparent", 260, 140)
            if blend == "ADD":
                put(alpha, emission.inputs["Strength"])
                join = t.add("ShaderNodeAddShader", 500, 0)
                t.link(clear.outputs[0], join.inputs[0])
                t.link(surface, join.inputs[1])
            else:
                join = t.add("ShaderNodeMixShader", 500, 0)
                put(alpha, join.inputs[0])
                t.link(clear.outputs[0], join.inputs[1])
                t.link(surface, join.inputs[2])
            surface = join.outputs[0]
    else:
        shader = t.add("ShaderNodeBsdfPrincipled", 260, 0)
        put(colour, shader.inputs["Base Color"])
        shader.inputs["Roughness"].default_value = 0.8
        shader.inputs["Specular IOR Level"].default_value = 0.1
        if blend != "OPAQUE":
            put(alpha, shader.inputs["Alpha"])
        surface = shader.outputs[0]
    t.link(surface, out.inputs["Surface"])
    return material
