# Splinewright 0.2.0

[← Back to Aisjam's Blender Tools](https://github.com/Aisjam/Blender)

A rule-based procedural modelling add-on for Blender. Assemble modular meshes along splines and across two-dimensional grids using automatic segment fitting, corner-aware alignment, pattern variation and optional curve deformation.

![Splinewright demonstration](docs/preview.jpg)

**[Download Splinewright v0.2.0](dist/Splinewright_0.2.0.zip)** · **[Example scene](examples/Splinewright_Demo.blend)**

No external libraries or scripts are required to evaluate the generated modifiers.

## Install

1. Blender 4.3 or later: **Edit > Preferences > Add-ons**.
2. In the top-right menu, choose **Install from Disk** and select the Splinewright ZIP.
3. Enable **Splinewright** if it is not already enabled.
4. Select a curve or mesh and open Modifier Properties. The **Splinewright** panel has buttons for Linear and Grid.

Tested with Blender 4.3.2. Newer versions have not been runtime-tested.

## Make a source module

- Make a mesh in local coordinates, with **+X** as forward, **+Z** as up.
- Apply rotation and scale (Ctrl+A) before assigning it. Source object scene position does not matter.
- Linear modules automatically centre their local X bounds around the slot; Y and Z remain relative to the mesh origin. Set Z=0 at the base of the module for grounded objects.
- Grid modules automatically centre their X and Z bounds. The Y coordinate remains relative to origin.
- Use separate source objects; don't assign the host object as its own module.
- Sources can be hidden with the eye and render toggles; don't exclude them from the view layer.
- The demo's hidden source collection contains example meshes. Unhide a module to examine it.

## Linear modifier

Add to a Curve object. Edit its splines in Edit Mode; the modifier recomputes the assembly.
Each spline is evaluated independently, and cyclic splines omit start/end caps.

| Input | Behaviour |
|---|---|
| Default | Main module. Width calculated automatically from local X bounds. |
| Alternate | Second module; scaled along X to the default slot. |
| Start / End | Cap meshes, reserving their widths. If the path is too short for both, the caps are proportionally scaled. |
| Corner | Rigid module placed at sharp control points. In Corner Aware mode, its projected bounds reserve space on each adjoining run. |
| Evenly | Extra rigid module placed at interval midpoints between caps. |
| Filler | Optional module stretched into leftover length in Fill mode. |
| Fit | Fixed, Stretch, Distribute, Fill, Crop. |
| Spacing | Gap between main modules. |
| Pattern | Default only, Alternate, or seeded 50/50 Random between default and alternate. |
| Seed | Deterministic alternate-selection seed, reused for each spline. |
| Evenly Spacing | Interval length for extra evenly placed modules. |
| Corner Angle | Minimum adjacent control-polygon turn angle (degrees), inclusive of exact 90° turns. |
| Alignment | Follow Curve, Corner Aware (default), or Deform Along Curve. |
| Snap 90 | Quantise rigid module heading to 90° increments in host-local XY, preserving slope. |
| Corner Orientation | Incoming, Outgoing, or Bisector. Align the corner model's local +X axis. |
| Corner Clearance | 0 = auto projected bounds; positive value = override reservation on each side of each corner. |
| Realize | Output mesh geometry rather than retaining instances where possible. |
| Max Segments | Safety limit per fitted range (each section in Corner Aware) for main and evenly placements. |

### Fitting

- **Fixed:** preserve default width; fit as many as possible and leave residual space.
- **Stretch:** pick the nearest whole count, then scale slot widths to fit the available length.
- **Distribute:** preserve width and distribute leftover space into gaps, or centre a single module.
- **Fill:** use fixed modules and stretch a dedicated filler object into the residual length after the final gap.
- **Crop:** use fixed modules and intersect a copy of the default mesh with a clipping box to fill residual length. Best with closed, manifold meshes. Complex or overlapping geometry may produce Boolean artifacts.

### Alignment modes

- **Follow Curve:** whole modules rotate to the local tangent, distributed over the full spline. Corner models are overlays with no reserved space.
- **Corner Aware:** detected corners split the spline into separately fitted runs, whether or not a corner object is assigned. If a corner object is assigned, its bounding box is projected onto the incoming and outgoing tangents to calculate reserved space in both directions. Set Corner Clearance above zero for a manual distance per side. End caps only appear at actual open spline endpoints. Patterns and evenly spaced modules restart at each run.
- **Deform Along Curve:** realise main, cap and tail meshes and sample the path per vertex; use subdivided mesh geometry for smooth bending. Corner and evenly modules remain rigid. 

Snap 90 affects rigid headings, not point placement or the original curve. On a diagonal curve, it deliberately rotates the module away from the tangent: for best results, draw an orthogonal path. Corner Orientation controls the corner mesh's +X reference, using incoming, outgoing or the angle bisector. Orient L-shaped modules and posts accordingly.

Alignment uses host-local Z up with a local Y fallback on near-vertical tangents. Curve tilt is not used.
Sharp curves may still have overlaps, gaps or self-intersections. Automatic clearance is conservative and cannot guarantee exact mitres for asymmetric or unusually shaped corner pieces. Very short runs clamp the reservation to just under half their length. Bezier/NURBS corner detection uses control polygon angles, so Follow Curve or Deform is recommended for smoothly curved paths.

### Upgrade a 0.1 modifier

Install the updated add-on, select a curve with a legacy Splinewright linear modifier, and click **Upgrade 0.1 Linear** in the Splinewright modifier panel. Source objects, fitting, spacing, and other inputs are copied, as is the old Deform setting (mapped to the new alignment menu). Non-deformed modifiers switch to Corner Aware. The previous node graph is retained as a separate group; custom node edits are not transferred to the new graph. Existing grid modifiers do not need upgrading.

## Grid modifier

Add to any mesh (an empty mesh is ideal). Host mesh geometry is replaced by the generated result.

| Input | Behaviour |
|---|---|
| Default | Main module, whose X/Z bounds define the nominal cell size. |
| Alternate | Optional checkerboard replacement. |
| Left, Right, Bottom, Top, Corner | Optional border cell replacements, scaled to fill the default slot. |
| Width / Height | Total grid dimensions, measured in host-local units. |
| Gap X / Gap Z | Cell spacings. |
| Stretch to Fit | Scale cell widths and heights to exact dimensions; off preserves nominal size and allows leftover space. |
| Horizontal | Rotate the generated XZ grid onto XY for paving, flooring, etc. |
| Alternate Pattern | Enable the optional checkerboard replacement. |
| Realize | Output mesh geometry rather than instances. |
| Max per Axis | Safety limit on row and column counts. |

Missing border roles fall back to the next eligible role, then to the default. Priority:
corner > top > bottom > left > right > alternate > default.

The grid is positioned from the host local origin in +X and +Z (or +X and +Y with Horizontal).

## Node architecture

The modifiers are normal Geometry Nodes groups, not a Python-driven evaluator.
Open them in the Geometry Nodes editor; the linear generator uses a Repeat Zone to handle
individual splines and subgroups for segment bounds and path placement. The grid
calculates cell coordinates and role selection from each point's index.

After creation you can save, share, and evaluate the .blend without this add-on installed.
To edit the underlying group independently from other objects using the same node group,
make it single-user first.

For exported geometry, enable Realize, then use Blender's normal Convert to Mesh workflow
on a duplicate. Keep the original procedural curve or grid.

## Version 0.2 limitations / next steps

- Per-slot variable-width sequences, weighted collections, adaptive packing and automatic geometry mitres are not implemented yet.
- Random mode uses two modules with equal probability, not an arbitrary weighted list.
- Grid is planar, not projected onto a surface or deformed along a spline.
- Crop applies only to the final linear default segment.
- Source modules should be static mesh objects. There is no surface collision or automatic welding.
- A safety cap may intentionally leave unfilled space on unusually long paths.

## Verification

Run the included smoke tests from the directory containing the `splinewright` package:

```sh
blender -b --factory-startup --python-exit-code 1 --python splinewright/tests/smoke_test.py
```

Tests cover five fitting modes, deformation, alternating and random roles, multiple and
closed splines, corner/interval overlays, empty source geometry, horizontal and vertical
grids, and single-cell grids. Version 0.2 also tests exact 90° corners, independently stretched unequal spans, projected or manual corner clearances, corner orientation, endpoint-only caps, cyclic corners and optional heading snapping.

---

## Support & Connect

If you find this tool useful, consider giving the repository a ⭐ on GitHub. It helps others discover the project and supports the continued development of free creative tools.

- [Website](https://aisjam.com.au/)
- [GitHub](https://github.com/Aisjam)
- [YouTube — Aisjam](https://www.youtube.com/@Aisjam)
- [YouTube — Aisjam 3D](https://www.youtube.com/@aisjam3D)
- [YouTube — Aisjam Immersive](https://www.youtube.com/@AisjamImmersive)
- [Explore more Blender tools](https://github.com/Aisjam/Blender)

Created by [Aisjam](https://aisjam.com.au/)
