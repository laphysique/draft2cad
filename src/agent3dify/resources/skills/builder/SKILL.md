---
name: cadquery-builder
description: Use this skill when you need to implement a 3D model from the drawing image with optional preprocessed views and verifier guidance.
---
# cadquery-builder

## Goal
Produce executable CadQuery code and CAD artifacts.

## Required inputs
- input/reference.png

## Optional inputs
- preprocessed/outline_only.png
- preprocessed/*.png
- review/fix_plan.json
- templates/model_template.py

## Required outputs
- generated/model.py
- artifacts/model.step

## Optional outputs
- artifacts/model.stl
- artifacts/projections/front.svg
- artifacts/projections/top.svg
- artifacts/projections/right.svg
- artifacts/projections/front.png
- artifacts/projections/top.png
- artifacts/projections/right.png
- artifacts/build_report.json

## Workflow
1. Read input/reference.png with read_file
2. Read optional preprocessed images when they exist
3. If review/fix_plan.json exists, read it before revising the model and treat it as the detailed source of revision edits
4. Either start from templates/model_template.py or write from scratch
5. Write generated/model.py
6. Call run_model
7. If it fails, read stderr, patch the code, and call run_model again
   - If a CadQuery operation fails (for example a fillet or chamfer raises an error), first get a working STEP export without that feature
   - Then add the feature back another way, for example by building it as its own solid and unioning it, or by changing the order of operations
   - If a boolean (cut, union, intersect) fails inside its clean() step, with errors such as "Courbes non jointives", pass clean=False to that one operation, for example body.cut(slot, clean=False)
   - If a feature from the drawing is still missing at the end, name it in your summary; never drop a feature silently
8. First make sure artifacts/model.step is produced
9. Add STL, projections, or reports only when they are clearly useful for the next step

## Important
- All paths are workspace paths without a leading slash, for example input/reference.png and generated/model.py
- Model axes: Z = height (up in the front and side views), X = towards the viewer of the front view, Y = to the right in the front view. The projections are rendered from these axes, so a model built another way renders sideways.
- Treat the drawing image as the primary source of truth
- Preprocessed images are optional guidance, not mandatory prerequisites
- If review/fix_plan.json exists, it is the primary source for detailed revision targets
- The supervisor task description may summarize the current revision focus, but it is not a substitute for reading review/fix_plan.json
- A first working STEP export matters more than polished reporting or full projection coverage
- The template is optional. Do not force yourself to fit the shape into it if starting fresh is simpler.
- Do not return success without a successful run_model call
