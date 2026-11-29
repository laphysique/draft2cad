from __future__ import annotations

import argparse
import json
from pathlib import Path

import re

import cadquery as cq
import cadquery.occ_impl.exporters.svg as cq_svg
import cairosvg
from OCP.gp import gp_Ax2, gp_Dir, gp_Pnt, gp_Vec
from OCP.BRepLib import BRepLib
from OCP.TopoDS import TopoDS_Shape


# Axis convention for every model: Z = height (up), X = towards the viewer of the
# front view, Y = to the right in the front view. Views follow third-angle
# drafting: "direction" is where the camera sits, "up" is the part direction
# that must point to the top of the image.
VIEWS = {
    "front": {"direction": (1, 0, 0), "up": (0, 0, 1)},
    "top": {"direction": (0, 0, 1), "up": (-1, 0, 0)},
    "right": {"direction": (0, 1, 0), "up": (0, 0, 1)},
}


def upright_rotation_degrees(direction, up) -> float:
    """Angle to rotate the part about `direction` so that `up` is up in the SVG.

    CadQuery's SVG export only takes a viewing direction and lets OpenCascade
    pick the screen axes (gp_Ax2), which can turn a view sideways. This returns
    the rotation that lines the part's intended screen-right up with the one
    OpenCascade picks.
    """
    view = gp_Vec(*direction)
    wanted_right = view.Reversed().Crossed(gp_Vec(*up))  # camera looks along -direction
    occ_right = gp_Vec(gp_Ax2(gp_Pnt(), gp_Dir(*direction)).XDirection())
    return wanted_right.AngleWithRef(occ_right, view) * 180.0 / 3.141592653589793


# Drafting style for the projections, so they look like the input drawing:
# no lines where surfaces blend smoothly (fillet tangent edges), and hidden
# edges as dark dashes. CadQuery's SVG export has no option for either.
HIDDEN_DASH_MM = (2.0, 1.0)  # dash length, gap length
_HLRToShape = cq_svg.HLRBRep_HLRToShape


class _DraftingEdges:
    """Hidden-line result without smooth edges; everything else unchanged."""

    def __init__(self, hlr):
        self._shapes = _HLRToShape(hlr)

    def Rg1LineVCompound(self):
        return TopoDS_Shape()  # null shape: the exporter skips it

    def __getattr__(self, name):
        return getattr(self._shapes, name)


cq_svg.HLRBRep_HLRToShape = _DraftingEdges


def build_model() -> cq.Workplane | cq.Assembly:
    # TODO: the agent replaces this with a real implementation
    return cq.Workplane("XY").box(20, 10, 5)


def write_report(report_path: Path | None, payload: dict) -> None:
    if report_path is None:
        return
    report_path.parent.mkdir(parents=True, exist_ok=True)
    report_path.write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8")


def export_projection(shape: cq.Workplane | cq.Assembly, svg_path: Path, png_path: Path, view: dict):
    svg_path.parent.mkdir(parents=True, exist_ok=True)
    if isinstance(shape, cq.Assembly):
        shape = cq.Workplane("XY").add(shape.toCompound())
    direction = view["direction"]
    shape = shape.rotate((0, 0, 0), direction, upright_rotation_degrees(direction, view["up"]))
    # Mark edges where faces join smoothly (e.g. a fillet built as its own solid
    # and unioned on) as smooth, so the exporter leaves them out.
    for solid in shape.vals():
        BRepLib.EncodeRegularity_s(solid.wrapped, 1e-3)

    shape.export(
        str(svg_path),
        opt={
            "width": 1200,
            "height": 1200,
            "marginLeft": 20,
            "marginTop": 20,
            "showAxes": False,
            "projectionDir": direction,
            "strokeWidth": 0.35,
            "showHidden": True,
            "hiddenColor": (0, 0, 0),
        },
    )
    svg_text = svg_path.read_text(encoding="utf-8")
    dash = ",".join(str(value) for value in HIDDEN_DASH_MM)
    svg_path.write_text(re.sub(r'stroke-dasharray="[^"]*"', f'stroke-dasharray="{dash}"', svg_text), encoding="utf-8")
    cairosvg.svg2png(
        url=str(svg_path),
        write_to=str(png_path),
        output_width=1200,
        output_height=1200,
    )


def export_artifacts(
    shape: cq.Workplane | cq.Assembly,
    out_dir: Path,
    *,
    export_stl: bool = False,
    export_projections: bool = False,
) -> dict:
    out_dir.mkdir(parents=True, exist_ok=True)

    step_path = out_dir / "model.step"
    shape.export(str(step_path))

    artifacts = {
        "step": str(step_path),
    }
    if export_stl:
        stl_path = out_dir / "model.stl"
        shape.export(str(stl_path))
        artifacts["stl"] = str(stl_path)
    if export_projections:
        projections_dir = out_dir / "projections"
        projections_dir.mkdir(parents=True, exist_ok=True)
        projection_paths = {}
        for name, view in VIEWS.items():
            svg_path = projections_dir / f"{name}.svg"
            png_path = projections_dir / f"{name}.png"
            export_projection(shape, svg_path, png_path, view)
            projection_paths[name] = {
                "svg": str(svg_path),
                "png": str(png_path),
            }
        artifacts["projections"] = projection_paths
    return artifacts


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--out-dir", required=True)
    parser.add_argument("--export-stl", action="store_true")
    parser.add_argument("--export-projections", action="store_true")
    parser.add_argument("--report-path")
    args = parser.parse_args()

    try:
        shape = build_model()
        artifacts = export_artifacts(
            shape,
            Path(args.out_dir),
            export_stl=args.export_stl,
            export_projections=args.export_projections,
        )
        payload = {
            "ok": True,
            "summary": "Model build completed.",
            "artifacts": artifacts,
        }
        write_report(Path(args.report_path) if args.report_path else None, payload)
        print(json.dumps(payload, ensure_ascii=False))
        return 0
    except Exception as exc:  # noqa: BLE001
        payload = {
            "ok": False,
            "summary": "Model build failed.",
            "error": str(exc),
        }
        write_report(Path(args.report_path) if args.report_path else None, payload)
        print(json.dumps(payload, ensure_ascii=False))
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
