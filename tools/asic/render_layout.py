"""KLayout batch script: render one GDS to a PNG with fixed layer colours.

Run by `asic.py render` as `klayout -zz -r tools/asic/render_layout.py
-rd spec=<json file>`; it is not a standalone Python program. The spec names
the GDS, the output PNG, the image width (the height follows the view), the layers to draw (every other
layer, including metal fill, stays hidden), a regex of cells whose top-level
instances get a black outline (macros, pad cells) and the view box in
microns: "fit" (the whole die) or "corner" (a window of `corner.size_um`
centred on the `corner.anchor` corner of the lowest, then leftmost, instance
whose cell matches `corner.cells`). The same spec and GDS give the same
image: no timestamps, text or grid are drawn.
"""
import json
import re

import pya  # noqa: F401  (provided by KLayout)

# `spec` is injected by klayout -rd.
with open(spec) as handle:  # noqa: F821
    SPEC = json.load(handle)

view = pya.LayoutView()
view.set_config("background-color", "#ffffff")
view.set_config("grid-visible", "false")
view.set_config("text-visible", "false")
view.set_config("cell-box-visible", "false")
view.set_config("bitmap-oversampling", "1")
view.set_config("default-text-size", "0")
index = view.load_layout(SPEC["gds"], False)
cellview = view.cellview(index)
layout = cellview.layout()
top = cellview.cell
dbu = layout.dbu

# A corner view: the window centred on the chosen corner of the macro
# instance (by `corner_cells`) nearest the die origin.
corner_box = None
if SPEC["box"] == "corner":
    corner = SPEC["corner"]
    cells = re.compile(corner["cells"])
    boxes = sorted((i.dbbox() for i in top.each_inst() if cells.fullmatch(i.cell.name)),
                   key=lambda b: (b.bottom, b.left))
    if not boxes:
        raise RuntimeError(f"no instance matches {corner['cells']}")
    macro = boxes[0]
    x = macro.left if "left" in corner["anchor"] else macro.right
    y = macro.top if "top" in corner["anchor"] else macro.bottom
    half_w, half_h = corner["size_um"][0] / 2.0, corner["size_um"][1] / 2.0
    corner_box = pya.DBox(x - half_w, y - half_h, x + half_w, y + half_h)

# Outlines of the top-level macro and pad instances on a private layer.
outline = layout.layer(pya.LayerInfo(10000, 0, "n2a_outline"))
pattern = re.compile(SPEC["outline_cells"]) if SPEC.get("outline_cells") else None
outlined = 0
if pattern is not None:
    for instance in top.each_inst():
        if pattern.fullmatch(instance.cell.name):
            box = instance.bbox()
            top.shapes(outline).insert(pya.Path([
                pya.Point(box.left, box.bottom), pya.Point(box.right, box.bottom),
                pya.Point(box.right, box.top), pya.Point(box.left, box.top),
                pya.Point(box.left, box.bottom)], int(SPEC.get("outline_um", 2.0) / dbu)))
            outlined += 1

view.clear_layers()


def add(layer, datatype, color, hollow):
    node = pya.LayerPropertiesNode()
    node.source = f"{layer}/{datatype}@{index + 1}"
    node.fill_color = int(color.lstrip("#"), 16)
    node.frame_color = int(color.lstrip("#"), 16)
    node.dither_pattern = 1 if hollow else 0
    node.width = 1
    view.insert_layer(view.end_layers(), node)


view_box = top.dbbox() if SPEC["box"] == "fit" else corner_box
# On a view wider than detail_max_um the transistor-level layers (marked
# "detail") would only paint every pixel; they are drawn in closer views.
coarse = view_box.width() > SPEC.get("detail_max_um", float("inf"))

# Listed first is drawn on top: outlines, then the given layers in order.
add(10000, 0, "#000000", False)
for entry in SPEC["layers"]:
    if coarse and entry.get("detail"):
        continue
    layer, datatype = (int(part) for part in entry["layer"].split("/"))
    add(layer, datatype, entry["color"], entry.get("hollow", False))

view.max_hier()
if SPEC["box"] == "fit":
    view.zoom_fit()
    box = top.dbbox()
else:
    box = corner_box
    view.zoom_box(box)
# The height follows the view box aspect, so pixels stay square.
height = max(1, round(SPEC["width"] * box.height() / box.width()))
view.save_image_with_options(SPEC["out"], SPEC["width"], height, 1, 1, 0, box, False)
with open(SPEC["out"] + ".info.json", "w") as handle:
    json.dump({"top": top.name, "outlined": outlined,
               "box_um": [box.left, box.bottom, box.right, box.top],
               "die_um": [top.dbbox().left, top.dbbox().bottom, top.dbbox().right, top.dbbox().top]},
              handle)
