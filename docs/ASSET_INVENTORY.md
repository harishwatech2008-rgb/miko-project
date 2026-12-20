# Project Miko — Asset Inventory (Phase 1 Audit)

> **Rule:** Never overwrite, delete, crop, or modify files inside `assets/original/`, `assets/body_parts/`, or `assets/expressions/`. All processed outputs go into `assets/processed/`.

| Filename | Folder | Dimensions | Bytes | Transparency | Visual Content | Category | Animation Use | Issues |
| :--- | :--- | :--- | :--- | :--- | :--- | :--- | :--- | :--- |
| `miko_master_reference.png` | `assets/original/full_body/` | `1024×935` | 952,734 | True RGBA (`A=0` corners, `A=253` center) | Full-body sitting Miko: winking, happy fang smile, blue paw hairclip, blue collar + bell + paw tag, blue-tipped tail, 2 floating blue accent marks | Master Full-Body Reference | Phase 2 placeholder sprite; design & proportion anchor | Winking pose (not neutral idle); 2 floating blue sparks at top-left |
| `miko_pose_concept_sheet.jpg` | `assets/original/full_body/` | `1024×682` | 174,440 | None (solid black RGB) | 22-pose AI concept sheet + mini assets & state legend | Pose Concept Reference | Behavior/state machine inspiration only | Missing blue paw hairclip & blue-tipped tail; ~150px per pose; JPEG artifacts; AI typos (`Ealling`, `Listaking`, `Speeking`) |
| `miko_body_parts_sheet.jpg` | `assets/body_parts/` | `1024×935` | 260,705 | None (solid black RGB) | Composite parts sheet: headless sitting body, winking head, detached ears, eyes, dark eyelashes, tiny mouths/nose, front/hind legs, fur tuft, blue-tipped tail, collar + detached bell & paw tag | Body Parts Sheet (Composite) | Source for sliced 2D puppet rig after Phase 3 processing | Flat JPEG on black (not separated PNGs); dark lashes blend into black; duplicate limbs; missing side-view/locomotion angles |
| `miko_expressions_sheet.jpg` | `assets/expressions/` | `1024×682` | 342,763 | None (solid black RGB) | `3×4` grid of 12 headshots matching master reference (wink, neutral, surprised, angry, sad, sleepy, joyful, starry, crying, blushing, curious `?`, begging heart-eyes) | Expression Sheet (Composite) | Sliceable into 12 swappable head PNGs for sitting rig | Solid black background; JPEG compression; ~250px per face; Cell 11 tilted with `?`, Cell 12 has paws over chin |

---

## Processed Assets (`assets/processed/`)

- **`assets/processed/body_parts/` (19 RGBA PNGs):** `bell.png`, `body_sitting.png`, `collar.png`, `ear_left.png`, `ear_right.png`, `eye_left.png`, `eye_right.png`, `fur_tuft.png`, `head_wink.png`, `leg_front_left.png`, `leg_front_right.png`, `leg_hind_left.png`, `leg_hind_right.png`, `mouth_fangs_a.png`, `mouth_fangs_b.png`, `mouth_surprised.png`, `nose.png`, `paw_tag.png`, `tail.png`.
- **`assets/processed/expressions/` (12 RGBA PNGs):** `01_happy_wink.png` through `12_begging_hearts.png`.

### Missing / Procedural Frame Notes (Miko 2.0)
- **Side-profile 4-legged walk/run/curl-sleep sprites:** Not present in the original sheets. Implemented via articulated sitting-rig transforms (squash-and-stretch, hop arcs, lean, horizontal `flip_x` facing, crouch/curl scaling, and dust/spark/note/heart/Zzz particles) without regenerating or replacing the original character design.
- **Extended expressions (`confused`, `naughty`, `shy`, `embarrassed`, `affectionate`, `mischievous`, `annoyed`, `playful`):** Mapped cleanly via `EXPRESSION_ALIASES` in `src/animation/animator.py` onto the 12 extracted expression heads with matching procedural head tilts, ear twitches, and particles.
