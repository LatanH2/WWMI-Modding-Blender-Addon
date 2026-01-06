# -*- coding: utf-8 -*-
bl_info = {
    "name": "WWMI Modding Tools",
    "author": "LatanH2",
    "version": (1, 0, 1),
    "blender": (3, 0, 0),
    "location": "View3D > Sidebar > WWMI Modding Tools",
    "description": "Integrated tools for WWMI reverse workflow",
    "category": "Mesh",
}

import bpy
import re
import os
import json
import urllib.request
import zipfile
import tempfile

GITHUB_API_LATEST = "https://api.github.com/repos/LatanH2/WWMI_VG_Fixer/releases/latest"

WWMI_MT_TOOL_ITEMS = (
    ("VG_FIXER", "VG Fixer", ""),
    ("UV_COLOR", "UV / COLOR Add", ""),
)

def parse_version_str(tag):
    if not tag:
        return None
    if tag.startswith(("v", "V")):
        tag = tag[1:]
    try:
        return tuple(int(p) for p in tag.split("."))
    except ValueError:
        return None

def compare_versions(a, b):
    if a is None or b is None:
        return 0
    la, lb = len(a), len(b)
    if la < lb:
        a += (0,) * (lb - la)
    elif lb < la:
        b += (0,) * (la - lb)
    for x, y in zip(a, b):
        if x < y:
            return -1
        if x > y:
            return 1
    return 0

def remove_zero_weight_vgroups(obj):
    to_delete = []
    for vg in obj.vertex_groups:
        used = False
        for v in obj.data.vertices:
            for g in v.groups:
                if g.group == vg.index:
                    used = True
                    break
            if used:
                break
        if not used:
            to_delete.append(vg)
    for vg in to_delete:
        obj.vertex_groups.remove(vg)

class WWMI_MT_SceneProps(bpy.types.PropertyGroup):
    tool_mode: bpy.props.EnumProperty(
        items=WWMI_MT_TOOL_ITEMS,
        default="VG_FIXER",
    )
    vg_metadata_path: bpy.props.StringProperty(subtype="FILE_PATH")
    vg_remove_zero: bpy.props.BoolProperty(default=True)
    vg_latest_tag: bpy.props.StringProperty(default="")
    vg_latest_version: bpy.props.StringProperty(default="")
    vg_latest_download_url: bpy.props.StringProperty(default="")
    vg_update_available: bpy.props.BoolProperty(default=False)

class WWMI_MT_OT_auto_fix_vgs(bpy.types.Operator):
    bl_idname = "wwmi_mt.auto_fix_vgs"
    bl_label = "Auto Fix Vertex Groups"
    bl_options = {"REGISTER", "UNDO"}

    def execute(self, context):
        scene = context.scene.wwmi_mt
        metadata_path = bpy.path.abspath(scene.vg_metadata_path)
        remove_zero = scene.vg_remove_zero

        if not metadata_path or not os.path.isfile(metadata_path):
            self.report({"ERROR"}, f"File not found: {metadata_path}")
            return {"CANCELLED"}

        with open(metadata_path, "r") as f:
            metadata = json.load(f)

        components = metadata.get("components")
        if not components:
            self.report({"ERROR"}, "Invalid metadata")
            return {"CANCELLED"}

        merged_max_vg = max(v for comp in components for v in comp["vg_map"].values())
        threshold = merged_max_vg - 256

        global_exception_vgs = set()
        for comp_id, comp in enumerate(components):
            if comp_id >= 3:
                global_exception_vgs |= set(comp["vg_map"].values())

        comp_name_regex = re.compile(r"Component\s*(\d+)")
        processed_count = 0

        for obj in context.selected_objects:
            if obj.type != "MESH":
                continue

            match = comp_name_regex.search(obj.name)
            if not match:
                continue

            comp_id = int(match.group(1))
            if comp_id >= len(components):
                continue

            local_vg_map = set(components[comp_id]["vg_map"].values())
            component_max_vg = max(local_vg_map)

            for vg in obj.vertex_groups:
                try:
                    vg_num = int(vg.name)
                except ValueError:
                    continue

                if vg_num > threshold:
                    continue

                if vg_num in global_exception_vgs or vg_num in local_vg_map:
                    if component_max_vg >= 256 and not vg.name.startswith("Check"):
                        vg.name = f"Check{vg.name}"
                    continue

                vg.name = str(vg_num + 256)

            if remove_zero:
                remove_zero_weight_vgroups(obj)

            processed_count += 1

        self.report({"INFO"}, f"Processed {processed_count} objects")
        return {"FINISHED"}

class WWMI_MT_OT_remove_check_prefix(bpy.types.Operator):
    bl_idname = "wwmi_mt.remove_check_prefix"
    bl_label = "Remove 'Check' Prefix"
    bl_options = {"REGISTER", "UNDO"}

    def execute(self, context):
        regex = re.compile(r"^Check(\d+)$")
        processed = 0
        for obj in context.selected_objects:
            if obj.type != "MESH":
                continue
            changed = False
            for vg in obj.vertex_groups:
                m = regex.match(vg.name)
                if m:
                    vg.name = m.group(1)
                    changed = True
            if changed:
                processed += 1
        self.report({"INFO"}, f"Updated {processed} objects")
        return {"FINISHED"}

class WWMI_MT_OT_check_updates(bpy.types.Operator):
    bl_idname = "wwmi_mt.check_updates"
    bl_label = "Check for Updates"
    bl_options = {"REGISTER"}

    def execute(self, context):
        scene = context.scene.wwmi_mt
        req = urllib.request.Request(GITHUB_API_LATEST, headers={"User-Agent": "WWMI_VG_Fixer"})
        with urllib.request.urlopen(req, timeout=10) as resp:
            info = json.loads(resp.read().decode("utf-8"))

        tag = info.get("tag_name") or info.get("name") or ""
        latest_ver = parse_version_str(tag)
        current_ver = bl_info["version"]

        scene.vg_latest_tag = tag
        scene.vg_latest_version = ".".join(map(str, latest_ver)) if latest_ver else ""
        scene.vg_update_available = compare_versions(current_ver, latest_ver) == -1

        assets = info.get("assets") or []
        for asset in assets:
            url = asset.get("browser_download_url", "")
            if url.lower().endswith(".zip"):
                scene.vg_latest_download_url = url
                break

        return {"FINISHED"}

class WWMI_MT_OT_generate_texcoord(bpy.types.Operator):
    bl_idname = "wwmi_mt.generate_texcoord"
    bl_label = "Generate TEXCOORD"
    bl_options = {"REGISTER", "UNDO"}

    def execute(self, context):

        original_selection = context.selected_objects[:]
        original_active = context.view_layer.objects.active

        for obj in original_selection:
            if obj.type != "MESH":
                continue

            mesh = obj.data
            uvs = mesh.uv_layers
            if not uvs:
                continue

            for o in original_selection:
                o.select_set(False)

            obj.select_set(True)
            context.view_layer.objects.active = obj

            base_uv = uvs.active

            for uv in list(uvs):
                if uv != base_uv:
                    uvs.remove(uv)

            base_uv.name = "TEXCOORD.xy"

            uv1 = uvs.new(name="TEXCOORD1.xy")
            uv2 = uvs.new(name="TEXCOORD2.xy")

            src = []
            base_uv.data.foreach_get("uv", src)
            uv1.data.foreach_set("uv", src)
            uv2.data.foreach_set("uv", src)

            uvs.active = uv2

            bpy.ops.object.mode_set(mode="EDIT")
            bpy.ops.mesh.select_all(action="SELECT")

            projected = False
            for area in context.window.screen.areas:
                if area.type != "VIEW_3D":
                    continue

                region = next((r for r in area.regions if r.type == "WINDOW"), None)
                if not region:
                    continue

                override = {
                    "window": context.window,
                    "screen": context.window.screen,
                    "area": area,
                    "region": region,
                    "scene": context.scene,
                    "space_data": area.spaces.active,
                    "active_object": obj,
                    "object": obj,
                    "edit_object": obj,
                }

                bpy.ops.view3d.view_axis(override, type="FRONT")
                bpy.ops.uv.project_from_view(
                    override,
                    camera_bounds=False,
                    correct_aspect=True,
                    scale_to_bounds=False,
                )

                projected = True
                break

            bpy.ops.object.mode_set(mode="OBJECT")

            if not projected:
                self.report({"WARNING"}, f"Project From View failed: {obj.name}")
                continue

            ys = [l.uv.y for l in uv2.data]
            if not ys:
                continue

            min_y = min(ys)
            max_y = max(ys)
            h = max_y - min_y

            if h > 0.0:
                inv_h = 1.0 / h
                for l in uv2.data:
                    l.uv.y = (l.uv.y - min_y) * inv_h
                    l.uv.y = max(0.0, min(1.0, l.uv.y))
                    l.uv.x *= inv_h

        for o in original_selection:
            o.select_set(True)

        context.view_layer.objects.active = original_active

        return {"FINISHED"}




class WWMI_MT_OT_generate_color(bpy.types.Operator):
    bl_idname = "wwmi_mt.generate_color"
    bl_label = "Generate COLOR"
    bl_options = {"REGISTER", "UNDO"}

    def execute(self, context):
        for obj in context.selected_objects:
            if obj.type != "MESH":
                continue
            ca = obj.data.color_attributes
            c0 = ca.new(name="COLOR", type="FLOAT_COLOR", domain="CORNER")
            for c in c0.data:
                c.color = (0.0, 0.05, 0.0, 1.0)
            c1 = ca.new(name="COLOR1", type="FLOAT_COLOR", domain="CORNER")
            for c in c1.data:
                c.color = (0.0, 0.0, 0.0, 1.0)
        return {"FINISHED"}

class VIEW3D_PT_wwmi_mt_panel(bpy.types.Panel):
    bl_label = "WWMI Modding Tools"
    bl_idname = "VIEW3D_PT_wwmi_mt_panel"
    bl_space_type = "VIEW_3D"
    bl_region_type = "UI"
    bl_category = "WWMI Modding Tools"

    def draw(self, context):
        layout = self.layout
        scene = context.scene.wwmi_mt

        layout.prop(scene, "tool_mode", expand=True)
        layout.separator()

        if scene.tool_mode == "VG_FIXER":
            layout.prop(scene, "vg_metadata_path", text="Metadata JSON")
            layout.prop(scene, "vg_remove_zero", text="Remove Zero-Weight VGs")
            layout.operator("wwmi_mt.auto_fix_vgs", icon="MOD_VERTEX_WEIGHT")
            layout.operator("wwmi_mt.remove_check_prefix", icon="BACK")
            layout.separator()
            layout.operator("wwmi_mt.check_updates", icon="FILE_REFRESH")
        else:
            layout.operator("wwmi_mt.generate_texcoord")
            layout.operator("wwmi_mt.generate_color")

classes = (
    WWMI_MT_SceneProps,
    WWMI_MT_OT_auto_fix_vgs,
    WWMI_MT_OT_remove_check_prefix,
    WWMI_MT_OT_check_updates,
    WWMI_MT_OT_generate_texcoord,
    WWMI_MT_OT_generate_color,
    VIEW3D_PT_wwmi_mt_panel,
)

def register():
    for c in classes:
        bpy.utils.register_class(c)
    bpy.types.Scene.wwmi_mt = bpy.props.PointerProperty(type=WWMI_MT_SceneProps)

def unregister():
    del bpy.types.Scene.wwmi_mt
    for c in reversed(classes):
        bpy.utils.unregister_class(c)

if __name__ == "__main__":
    register()
