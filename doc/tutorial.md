# Tutorial: build the hexapod leg

This tutorial builds the leg that **Help > Open Sample Project** gives you, from its CAD, and takes it as far as MuJoCo: four links, three servo joints, masses, collision shapes, and all four export formats. It takes about half an hour. The [user guide](user-guide.md) describes each panel in full; this page walks one robot from start to finish.

You need RigidForge ([install](user-guide.md#install)) and four STEP files from the [ROBOTIS Dynamixel XL330](https://emanual.robotis.com/docs/en/dxl/x/xl330-m288/) leg kit that RigidForge's tests use. To fetch them:

```bash
for f in test-leg-link coxa-link femur-link tibia-link; do
  curl -LO https://raw.githubusercontent.com/sgstreet/RigidForge/main/tests/data/hexapod-leg/$f.step
done
```

Each file is **one link**, already assembled: two printed frame halves, the two horns (and their screws) of the joint *before* it, and the servo for the joint *after* it.

| File | Becomes | Holds |
| --- | --- | --- |
| `test-leg-link.step` | `base` | the test stand and the coxa servo |
| `coxa-link.step` | `coxa` | the coxa frames, the coxa servo's horns, the femur servo |
| `femur-link.step` | `femur` | the femur frames, the femur servo's horns, the tibia servo |
| `tibia-link.step` | `tibia` | the tibia frames, the tibia servo's horns, the shaft and foot |

The parts are modelled in millimetres; RigidForge converts them to metres and kilograms as they come in. The CAD of the XL330 is ROBOTIS's.

The finished leg matches the sample: the same four links, joint axes (coxa about z, femur and tibia about y), joint positions (the femur axis 43.5 mm and the tibia axis 91 mm along x from the coxa) and limits. It weighs about 95 g against the sample's 68 g, because these files also model the screws, nuts, brass inserts and the foot, which the sample leaves out.

## 1. New project and import

**File > New Project** (Ctrl+N), then **File > Import STEP** (Ctrl+I) and choose a file; repeat for each of the four. Save with **File > Save** (Ctrl+S) as `hexapod-leg-tutorial`.

![The four files imported: Unassigned parts, one node per file](images/tutorial-import.png)

All four land on top of each other, each in its own CAD coordinates: that is expected, the joints will put them in place. The **Project** tree lists the parts under **Unassigned parts**, one node per file. The tick box beside any row shows or hides it in the viewport only.

## 2. Make the links

Click a file's node in the tree (this selects every part under it), press **Ctrl+L** (Edit > Make Link from Selection), then **F2** to rename the new link. Do it for each file, naming the links `base`, `coxa`, `femur` and `tibia` as in the table above.

![The four links in the tree](images/tutorial-links.png)

## 3. Give the parts mass

### The 3D-printed parts: a material

**Edit > Materials** (Ctrl+Shift+M) lists the project's materials. Choose **Add**, name the new one `PETG 25 % infill` and give it the density 317.5 kg/m³ (PETG is 1270 kg/m³; 25 % infill leaves a quarter of that). Close the dialog.

![The materials dialog with the new material](images/tutorial-materials.png)

Now select one each of `test-fixture-frame`, `coxa-frame`, `femur-frame`, `tibia-frame` and `foot` (Ctrl+click in the tree, under their links) and in **Properties**, set **Source** to **Material** and choose `PETG 25 % infill`. A source you set applies to every part with the same name, so the second `coxa-frame` and the one in each other link follow, and Properties says so.

### Screws, nuts and plastic parts

The same way:

| Parts (one of each name) | Mass source |
| --- | --- |
| `XL330_DC15_A01_IDLE_CAP`, `XL330_BTS2_M2_6X8`, and the three `94387A5…-M2-…-JIS-Steel-PHS` screws | Material: **Steel** |
| `92095A106-…-Stainless-Button-Hex`, `91828A111-18-8 SS-Hex-Nut` | Material: **Stainless steel 304** |
| `94459A110-M2-Insert-Brass` | Material: **Brass** |
| `XL330l_DC15_A01_HORN_IDLE2` (the idle horn) | **Density (typed)**: 1200 kg/m³ |
| `tiba-shaft` (the carbon-fibre tube) | **Measured mass**: 1.137 g |

### The servos: datasheet values

The servo's maker gives its mass, centre of mass and inertia, which beat anything computed from a CAD model of its insides. First make the servo's parts weightless, so only the datasheet counts: select a servo's row in the tree (`xl330-servo:1`, or `coxa-servo:1` in the base: all 16 parts), set **Source** to **Massless**, and do the same for `XL330_DC15_A01_HORN` (the drive horn, whose mass is inside the servo's 18 g).

Then select the servo's main part, `XL330_DC15_A01_CASE_M`, scroll Properties down to **Override mass properties**, tick it, and enter the XL330-M288 values (ROBOTIS, reference only), in the part's own frame:

| Mass | CoM x, y, z | Ixx | Iyy | Izz | Ixy | Ixz | Iyz |
| --- | --- | --- | --- | --- | --- | --- | --- |
| 18 g | −9.240, 0.291, 1.378 mm | 1271.14 | 2555.53 | 2271.26 | 20.25 | −229.80 | 11.08 |

The inertia is in g·mm², about the centre of mass. Do this for the `CASE_M` of each of the three servos (the base's, the coxa's and the femur's).

![The override group with the datasheet values](images/tutorial-override.png)

Validation (below the viewport) should now say **No problems found** apart from the missing joints, which come next.

## 4. Joint origins and joints

A joint is made by joining two **joint origins**: named frames on the faces where two links meet. For each joint, one origin goes on the **servo's flat top** (on the parent link), the other on the **horn's flat inner face** (on the child link), which sits on that servo in the real leg. Joining them puts the child exactly where the horn goes.

### Place the origins

Work on one link at a time, so nothing is in the way:

1. Click the link in the tree and press **Shift+H** (Isolate Selected): only that link shows.
2. Select its two frame halves (`…-frame:1` and `:2`) and press **H** to hide them.
3. Turn the view with the view cube, so you look at the face you want (see the table).
4. **Edit > Add Joint Origin** (Ctrl+Shift+J), then click the face. The origin snaps to the spline's or bore's axis: click the flat face beside the round feature.
5. Select the new origin and press **F2** to name it.
6. Press **Shift+H** again to end the isolation, and **Ctrl+Shift+H** (Show All).

| Joint | Link | Click | View | Name |
| --- | --- | --- | --- | --- |
| coxa | `base` | the servo case's flat top, beside the round output spline | Top | `coxa_servo` |
| coxa | `coxa` | the horn's flat face, beside its hub | Top | `coxa_horn` |
| femur | `coxa` | the servo case's flat top | Front | `femur_servo` |
| femur | `femur` | the horn's flat face | Back | `femur_horn` |
| tibia | `femur` | the servo case's flat top | Front | `tibia_servo` |
| tibia | `tibia` | the horn's flat face | Back | `tibia_horn` |

![The servo case's top in the base, seen from above, with its face picked](images/tutorial-origin-servo.png)

![The coxa's horn seen from above, with its frames hidden](images/tutorial-origin-horn.png)

Check each origin: select it and read **Properties > Frame > Position in the link (mm)**. A face of the right kind but at the wrong depth (the horn has several flat rings) puts the child a few millimetres out, so compare:

| Origin | Position in its link (mm), to about 0.1 |
| --- | --- |
| `coxa_servo` | 0, 0, 11.5 |
| `coxa_horn` | −43.5, 0.05, −11.5 |
| `femur_servo` | 0, −11.5, 0 |
| `femur_horn` | −47.5, −11.5, −0.05 |
| `tibia_servo` | 0, −11.5, 0 |
| `tibia_horn` | 0, −11.5, −0.05 |

If one is off, **Ctrl+Z** undoes it: place it again on another face.

### Join them

**Edit > Add Joint** (Ctrl+J), then click the parent's origin (the small teal sphere; **View > Show Joint Origins**, J, if you cannot see it) and then the child's. A dialog opens and the viewport previews the result, with the child link moved onto the parent. Set:

| Joint | Parent origin | Child origin | Type | Lower | Upper |
| --- | --- | --- | --- | --- | --- |
| `coxa_joint` | `coxa_servo` | `coxa_horn` | revolute | −90° | 90° |
| `femur_joint` | `femur_servo` | `femur_horn` | revolute | −90° | 90° |
| `tibia_joint` | `tibia_servo` | `tibia_horn` | revolute | −90° | 150° |

Leave **Rotate** and **Offset** at 0 and the axis at **Mate axis**. Set **Effort** to 0.52 N·m and **Velocity** to 10.79 rad/s, the XL330-M288's stall torque and no-load speed at 5 V. The joint's **Name** is already `<child>_joint`. Choose **OK**.

![The Add Joint dialog and its live preview](images/tutorial-joint-dialog.png)

Do the three joints in order, and the links hang together in a straight leg.

![The assembled leg](images/tutorial-joints.png)

## 5. Pose it and check the physics

Open the **Joints** tab on the right and move the sliders. This is a preview only (it is not saved in the model), but it is the quickest check that each joint turns the right way about the right axis, and stops where its limits say.

![The leg posed with the joint sliders](images/tutorial-pose.png)

Then open the **Physics** tab, select a link and turn on **View > Show Mass Properties** (M): the pink dot is the link's centre of mass and the translucent ellipsoid its inertia.

![Mass, centre of mass and inertia of a link](images/tutorial-physics.png)

The **Validation** tab should report no problems. If it lists errors (a part without a mass source is the usual one), select the row to jump to the part.

## 6. Collision shapes and export

Each part's collision shape defaults to a **convex hull**. To see them, select a link, press **Compute** under **Export of its parts** in Properties, and do the same for the other links (exporting computes the hulls anyway, so you can skip this). **View > Show Collision Shapes** (C) draws the computed ones see-through.

![The collision hulls over the leg](images/tutorial-collision.png)

Now **File > Export** (Ctrl+E): tick all four formats, keep **Write visual and collision meshes** on, and choose a folder.

![The export dialog](images/tutorial-export.png)

## 7. Simulate it

The folder holds `hexapod-leg-tutorial.urdf`, `.xml` (MJCF), `.sdf`, a `usd/` folder and the meshes.

**MuJoCo:**

```bash
pip install mujoco
python -m mujoco.viewer --mjcf hexapod-leg-tutorial.xml
```

The base is fixed and the joints have no motors in this model, so the leg sags under gravity until the joints reach their limits. Drag the joint sliders in the viewer's control panel to move them yourself.

**Gazebo:** `gz sdf -k hexapod-leg-tutorial.sdf` checks the SDF, and Gazebo loads it as a model.

**Isaac Sim 6.2:** open `usd/hexapod-leg-tutorial.usda` (File > Open) and press play.

## Where next

- Open the shipped sample (**Help > Open Sample Project**) and compare: its joint settings, and the MJCF actuators that hold the servos' positions (in each joint's properties, under MJCF).
- If your CAD changes, **File > Re-import Source File** keeps your links, joints and masses and reports what moved ([Changed CAD](user-guide.md#changed-cad)).
- Build your own robot from your own STEP files: the steps are the same.
