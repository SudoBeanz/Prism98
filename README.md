# Prism98

A desktop 3D modelling and landscape studio in Python, inspired by the look and creative
workflow of classic **Bryce 3D**: procedural mountains, reflective oceans, skies with clouds
and haze, and one-button rendering. The interface stays easy to find your way around.

![workflow](https://img.shields.io/badge/workflow-create%20%E2%86%92%20model%20%E2%86%92%20material%20%E2%86%92%20light%20%E2%86%92%20render-3fb8b0)

## Running

```bash
pip install -r requirements.txt
python main.py                      # opens the welcome screen
python main.py myscene.prism98      # opens a project directly
```

In PyCharm, right-click `main.py` and choose **Run 'main'**. You need a GPU or driver with
**OpenGL 3.3** (any graphics hardware from roughly 2011 onward).

## A first scene in two minutes

1. On the welcome screen choose **New Landscape Scene**. You get mountains, water, a sky and a camera.
2. **Look around** by holding the right mouse button and moving the mouse; while holding it, **fly** with\n   W/A/S/D (Q/E down/up, Shift faster, Ctrl slower, wheel changes speed). **Orbit** with middle-drag or\n   Alt+left-drag, **pan** with Shift+middle-drag, **zoom** with the wheel. A plain right-click still opens\n   the context menu.
3. Click **Cube** in the left palette, then use **Move** (G), **Rotate** (R) or **Scale** (S).
4. Press **Tab** for Edit Mode, press **3** for faces, click a face and press **E** to extrude.
   Adjust the distance in *Adjust Last Operation* at the bottom-left.
5. Open the **Materials** tab and pick a preset (*Gold*, *Marble*…). Click **Apply to Selected Objects**.
6. Open **Sky & Atmosphere** and try *Golden Sunset*, or drag the sun on the dial.
7. Orbit to a nice view and choose **View > Align Active Camera to View** (Ctrl+Alt+Numpad 0).
8. Press **F12** to render, then **Save Image…** (PNG or JPEG).

Hover any button for a description; the Help panel at the bottom explains it in more detail.
Press **F3** to search every command by name.

## Navigation (Roblox Studio style)

| Input | Action |
|---|---|
| Hold right mouse + move | Look around (the camera turns in place; cursor hidden; pitch clamped) |
| Hold right mouse + W / A / S / D | Fly forward / left / back / right (horizontal, even when looking up or down) |
| Hold right mouse + Q / E | Fly down / up |
| Shift / Ctrl while flying | 3× faster / 4× slower |
| Mouse wheel while flying | Change fly speed (otherwise the wheel zooms) |
| Right-click without moving | Context menu, as before |

Fly keys only steer the camera while the right button is held in the viewport. The rest of the time
W, E, S, Q… keep their tool shortcuts, and typing in text fields is never captured. Movement is scaled by
elapsed frame time, so speed is the same on every computer. Set the base speed under
**View > Fly Speed** or in Tool Options (*Fly speed*); it's remembered between sessions.

## Snapping

Click **SNAP** on the toolbar (or press **Shift+Tab**) to turn snapping on. The arrow next to it opens the
settings: snap types, grid increment (0.1 / 0.25 / 0.5 / 1 / 2 / 5 or any value) with per-axis X/Y/Z,
rotation steps (5°–90°), scale steps, detection distance, surface offset, *align rotation to face/surface*,
and a priority list (drag to reorder). All settings persist between sessions.

| Type | What it does |
|---|---|
| Vertex | A corner of the moving object locks onto another object's vertex (cube corner to cube corner) |
| Edge | Vertices slide onto nearby edges; parallel edges line up |
| Face | The object sits flush against a nearby flat face; with *align* it turns to lie flat (a cylinder's end face onto a floor) |
| Centre | Object centres, origins and large face centres (cylinder caps, cube faces); sphere-to-sphere centre alignment |
| Surface | During a free move, the object follows the surface under the mouse (works on curved shapes), keeping the surface offset |
| Grid | Positions jump to grid increments on the enabled axes |

Snaps are computed from the real mesh geometry and world transforms, so rotated and scaled objects
work. Bounding boxes are only a broad-phase filter. Per-object KD-trees and feature caches are rebuilt
automatically when an object moves or its geometry changes. A small hysteresis keeps a locked target
from flickering between nearby candidates. While dragging, the viewport shows the target (point,
highlighted edge, outlined face, centre crosshair or contact ring), a dashed guide line and a label;
approaching targets appear faintly before they lock on. The markers are a 2D overlay, so they never
appear in renders. Axis- and plane-constrained moves keep their constraint and snap along it; free moves
(centre handle or dragging the object) snap fully. Snapping also applies to rotate and scale steps, to
edit-mode vertex moves (vertex/edge/centre/grid), to Duplicate (grid-sized offset) and to new-object
placement (objects land on the surface at the view centre). With SNAP off, Ctrl still gives a temporary
grid snap, and everything else behaves exactly as before.

## Animation workspace

Switch with the **Modeling | Animation** buttons at the top right of the menu bar (Ctrl+1 / Ctrl+2). It's the
same scene: objects, selection, camera and undo history carry across. The Animation workspace has its own
layout: a playback toolbar, the viewport, a resizable **Timeline** at the bottom and an **Animation** panel on
the right.

**Making an animation:** select an object, go to frame 1, press **K** (or *Insert Keyframe*), move the playhead
(drag the ruler, type a frame, or use the arrow keys), move/rotate/scale the object, press **K** again, then press
**Space** to play. With **Auto-Key** on (the red button), any change you make records a key on the current frame,
for the changed property only. With Auto-Key off, nothing is keyed silently.

| Area | What's included |
|---|---|
| Keyframes | Position, rotation and scale (per axis), visibility, material colour and opacity, light intensity and colour, camera focal length; camera position/rotation through its transform. Key everything at once (K), one property (buttons in the Animation panel or the Insert Keyframe menu), from the viewport's right-click menu, or with Auto-Key |
| Timeline (dope sheet) | One track per object, expandable to property groups and X/Y/Z channels; keys drawn per type (◆ eased, ■ stepped, ● spline). Click / Shift / Ctrl / box select, drag to retime (snaps to frames), Shift+D duplicate, Ctrl+C/V copy/paste at the playhead, Delete, right-click menu (interpolation, reverse, scale/shift timing, repeat, make loopable, range from selection). Rename, mute (M), hide (H) or delete tracks; markers; zoom (Ctrl+wheel, ± buttons, Fit), horizontal scroll bar, middle-drag pan |
| Tweening | Linear, Ease In, Ease Out, Ease In-Out, Constant (stepped), Cubic Bezier with editable handles, and Smooth (clamped spline: no overshoot, continuous velocity). Set per key segment. Rotation keys are unwrapped to take the short way round; there's an optional shortest-path quaternion (slerp) mode per object |
| Graph editor | Curves of the selected objects over time: drag keys to retime or change values (Ctrl = value only), drag Bezier handles, zoom/pan both axes, show/hide curves, F to fit |
| Playback | Play/pause (Space), stop, previous/next frame (←/→), previous/next key (↓/↑), first/last (Shift+←/→), loop, speed 0.25×–2×, 12/24/30/48/60 or custom FPS, start/end frames. Timing comes from elapsed time, so speed is correct at any viewport frame rate |
| Multiple animations | Any number of named animations (Idle, Walk, Door Open…), each with its own keys, FPS, range and markers. New, duplicate, rename, delete |
| Presets | Bounce, Shake, Rotate 360°, Move Forward/Backward, Scale Up/Down, Fade In/Out, Pulse. They write normal keys at the playhead that you can edit |
| Rendering | *Render Animation…* (Ctrl+F12): frame range, camera, resolution, quality, anti-aliasing; PNG sequence and/or MP4 (H.264 at the exact FPS) or GIF; progress, preview and cancel. Each frame is evaluated on a private copy of the scene |
| Saving | Animations, keys, interpolation and Bezier handles, FPS, range, loop/speed, markers, track names, mute/hide and the current frame are saved in the .prism98 file. Projects without animation still open unchanged |

Under the hood, keyframes are the source of truth. The evaluator (prism98/anim/evaluator.py) computes any
property at any fractional frame and writes only animated properties, so scrubbing, playback and rendering
always agree. Unanimated properties are never touched. Keyframe edits are ordinary undo steps.
## Features

| Area | What's included |
|---|---|
| Viewport | Orbit/pan/zoom, perspective & orthographic, front/back/left/right/top/bottom, look through camera, frame selected/all, adjustable grid, clickable XYZ axis indicator, on-screen navigation buttons, wireframe / solid / material preview / rendered shading, wireframe overlay, selection outlines |
| Primitives | Cube, Sphere (quad sphere), UV Sphere, Icosphere, Cylinder, Cone, Torus, Plane, Circle, Pyramid, Capsule, Empty group. New objects are placed at the view centre, resting on the ground |
| Transform | Move / rotate / scale gizmos (axis arrows, plane handles, rings, view ring, uniform scale), drag objects directly, exact numeric entry, global/local axes, geometry-aware snapping (see Snapping), duplicate, delete, rename, group/ungroup, align, mirror, land on surface, reset/apply transforms |
| Modelling | Object & Edit Mode; vertex/edge/face selection (click, Shift-click, box select); extrude, inset, face bevel, whole-object bevel (chamfer), interactive loop cut with preview, Catmull-Clark subdivision, boolean union/subtract/intersect, merge vertices, make face, delete elements, flip/recalculate normals, flat/smooth/auto-smooth shading. *Adjust Last Operation* re-runs the operation live |
| Scene | Hierarchy tree with collections, drag-and-drop parenting, inline rename, visibility and lock toggles, filter box, context menus |
| Materials | Base colour, roughness, metallic, opacity, emission; image textures, procedural noise / marble / checker / wood rings, bump, normal maps; triplanar mapping with scale/offset/rotation in object or world space; preview sphere; 18 presets; elevation-banded *Terrain* materials and *Ocean* materials |
| Landscapes | Procedural terrain (mountains, hills, valleys, flat plains, craters, islands) with height, roughness, erosion (river carving + thermal), mountain frequency/height, noise scale, resolution, smoothing, seed; live 2D preview and live viewport update; water planes with sky and scene reflections |
| Atmosphere | Procedural sky with automatic time-of-day colours, sun position dial, sun disc, clouds, height fog/haze, horizon offset, ambient light, exposure, 7 sky presets |
| Lights & cameras | Point, sun, spot and area lights (colour, intensity, range, cone, softness, shadows); multiple cameras with focal length/FOV, depth of field (aperture, focus distance), resolution and clipping |
| Rendering | Progressive multi-pass GPU renderer: anti-aliasing (1–64 samples), soft shadows, screen-space ambient occlusion, reflections, fog, depth of field; quality presets, progress bar, cancel, PNG/JPEG export |
| Files | Native `.prism98` projects (geometry, transforms, materials with embedded textures, lights, cameras, sky, render settings, view); import OBJ/STL/PLY/glTF/GLB; export OBJ/STL/PLY/glTF/GLB; autosave every 90 s with crash recovery |
| Usability | Labelled tool palette, quick-access toolbar, tooltips everywhere, context menus, command palette (F3), contextual help panel, undo history panel, welcome screen, keyboard-shortcut reference (Help menu) |

## Key shortcuts

| Key | Action | Key | Action |
|---|---|---|---|
| Q / G / R / S | Select / Move / Rotate / Scale tool | Tab | Object ↔ Edit Mode |
| 1 / 2 / 3 | Vertex / Edge / Face select | E / I | Extrude / Inset |
| Ctrl+B | Bevel | Ctrl+R | Loop Cut |
| Shift+S | Subdivision surface | M / Shift+F | Merge / Make Face |
| Shift+D | Duplicate | Delete / X | Delete |
| Ctrl+G / Ctrl+Shift+G | Group / Ungroup | End | Land on surface |
| F / Home | Frame selected / all | Numpad 1/3/7 (+Ctrl) | Front/Right/Top (opposite) views |
| Numpad 5 / Numpad 0 | Persp/Ortho / Camera view | F5–F8 | Wire / Solid / Material / Rendered |
| Shift+A | Add-object menu at cursor | F3 | Command palette |
| Shift+Tab | Snapping on/off | Right-drag + WASD/QE | Fly the camera |
| Ctrl+1 / Ctrl+2 | Modeling / Animation workspace | K / Alt+K | Insert / delete keyframe |
| Space (Animation) | Play / pause | ←/→, ↓/↑ | Frame step, jump between keys |
| F12 | Render | Ctrl+Z / Ctrl+Y | Undo / Redo |

Every command is also on a button or in a menu. **Help > Keyboard Shortcuts** lists them all.

## Architecture

```
main.py                     entry point (OpenGL format, theme, crash handler)
prism98/
  core/        mesh.py (CSR polygon mesh), scene.py (objects, hierarchy, snapshots),
               material.py, environment.py, mathutil.py, project_io.py, mesh_io.py
  modeling/    primitives.py, editops.py (extrude/inset/bevel/loop cut/Catmull-Clark…), booleans.py
  terrain/     noise.py (vectorised Perlin/fBm/ridged), generator.py (presets, erosion, preview)
  app/         document.py (selection, edit state, undo history), operations.py (every undoable command),
               snapping.py (snap settings + geometry snap engine with KD-tree caches),
               animation_controller.py (current frame, elapsed-time playback, Auto-Key, key commands)
  anim/        model.py (keyframes, channels, animations), interp.py (easing, Bezier, spline),
               evaluator.py (evaluate/apply at any frame, quaternion slerp), editing.py (move/copy/scale/
               reverse/repeat/loop), presets.py
  render/      shaders.py (GLSL), gl_utils.py, renderer.py (shared by viewport, final render, previews)
  ui/          main_window.py, viewport.py, gizmo.py, view_camera.py, commands.py (single command registry),
               tool_palette.py, timeline.py, graph_editor.py, animation_panel.py, anim_render.py, properties_panel.py, hierarchy_panel.py, material_editor.py,
               environment_panel.py, terrain_editor.py, render_window.py, bottom_panel.py,
               command_palette.py, welcome.py, icons.py (all icons drawn in code), theme.py, widgets.py
tests/         test_core.py (geometry/IO/undo), gl_smoke.py, gui_smoke.py, gui_interact.py, gui_extra.py
```

Design notes:

* **Meshes are immutable values.** Operations return new meshes, so undo snapshots share geometry
  and stay cheap. Undo covers object creation and deletion, transforms, geometry, materials, sky and terrain.
* **One command registry** feeds the menus, toolbars, context menus, palette buttons, shortcuts,
  the command palette and the help panel, so labels and tooltips always agree.
* **One renderer** draws the viewport, the final render and the material and sky previews,
  so what you see is what you render.

## Tests

```bash
python tests/test_core.py            # geometry, booleans, terrain, save/load, import/export, undo
python tests/test_snapping.py        # snap engine: corners, flush faces, centres, cylinders, rotated/scaled, perf
python tests/test_animation.py       # keys, all interpolation modes, editing ops, Auto-Key, undo, save/load, timing
python tests/gl_smoke.py OUT_DIR     # offscreen renderer smoke test
python tests/gui_smoke.py OUT_DIR    # drives the full window and takes screenshots
python tests/gui_interact.py OUT_DIR # simulated mouse/keyboard: picking, gizmo drags, shortcuts
python tests/gui_extra.py OUT_DIR    # welcome screen, context menus, DOF render, textures, recovery
python tests/gui_nav_snap.py OUT_DIR  # fly navigation + snapping through the real viewport
python tests/gui_gizmo_handles.py     # every gizmo handle, every tool, snap on/off
python tests/gui_animation.py OUT_DIR # animation workspace end to end, incl. rendered frames vs timeline
```

## Known limitations (not yet implemented)

* **Bevelling individual selected edges.** In Edit Mode, Bevel works on selected faces; whole-object
  bevel works in Object Mode. The app says so if you try an edge bevel.
* **Point-light shadows.** Sun, spot and area lights cast shadows; the shadow option is disabled
  for point lights, with an explanation.
* **Edge/vertex extrusion.** Extrude works on faces.
* The final renderer is a high-quality rasteriser (shadow maps, SSAO, planar water reflections),
  not a path tracer, so glass doesn't refract and objects don't show each other in reflections
  (they reflect the sky; water reflects the whole scene).
* Booleans need closed (watertight) meshes. Planes and circles are reported as open.
