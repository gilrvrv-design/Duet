# KeyGlow dock

A 3D-printed dock for the Akai MPK mini play mk3. It holds a power bank, a WLED ESP32 controller and a USB hub under the keyboard, and an LED strip behind the keys that shows which key to press.

![The finished dock](docs/images/finished.jpg)

> **Status:** designed and checked on the computer. The parts are still being printed, so the full assembly has not been tested yet.

## Start here

1. Print the files in [`print/`](print).
2. Follow the picture guide: [`docs/assembly_guide.pdf`](docs/assembly_guide.pdf).
3. See which peg goes in which hole: [`docs/peg-map/`](docs/peg-map). Open `index.html` in a browser. It needs an internet connection.

## 3D viewer

[`viewer/`](viewer) is an interactive model of the whole dock with the keyboard on top: turn and zoom it, pull its levels apart, show or hide each level, cut it open from the top, look from each side, and tap a part to read what it does. To open it locally:

```bash
cd viewer && python3 -m http.server
```

then go to http://localhost:8000/. It loads three.js and the Poppins font from the web, so it needs an internet connection.

GitHub also shows each `.stl` file in `print/` in its own 3D preview when the file is clicked.

## What to print

Made for a Bambu Lab P2S with an AMS 2 Pro, in PLA. All parts are in millimeters.

| File | Makes | Filament |
|---|---|---|
| `box_left.3mf` | Left half of the box | Matte Charcoal + Translucent Cherry Pink stripe |
| `box_right.3mf` | Right half of the box | Matte Charcoal + Translucent Cherry Pink stripe |
| `deck_left.stl` | Left half of the lid | Tough+ Gray |
| `deck_right.stl` | Right half of the lid | Tough+ Gray |
| `bowtie_keys.stl` | 4 keys that join the box halves | Tough+ Gray |
| `pegs.stl` | 3 short, 2 medium and 2 long pegs | Tough+ Gray |
| `clamp_left.stl` | Left clamp | Translucent Cherry Pink |
| `clamp_right.stl` | Right clamp | Translucent Cherry Pink |
| `logo_and_labels.3mf` | KEYGLOW logo, PIANO / CHARGE and COMPUTER labels | Charcoal, Jade White, Cherry Pink |

- `print/tests/` has small fit tests. Print these first.
- `print/single_color/` has the box halves without the colored stripe.

## Electronics

| Part | Size used in the design |
|---|---|
| Akai MPK mini play mk3 | about 312 x 172 mm |
| Power bank | 142.3 x 72.7 x 28.3 mm |
| SP805E WLED ESP32 controller | 75 x 75 x 18 mm |
| j5create JCH342 USB hub | 100 x 30 x 10 mm |
| LED strip | 12.0 mm wide, 3.7 mm thick |

![Where the parts sit](docs/images/components_from_above.jpg)

## Screws

| Part | Quantity | McMaster-Carr |
|---|---|---|
| M3 x 12 mm flat head screw, box to lid | 7 | [91294A132](https://www.mcmaster.com/91294A132/) |
| M3 hex nut | 7 | [90592A085](https://www.mcmaster.com/90592A085/) |
| M2.5 x 14 mm thread-forming screw, lid to keyboard | 6 | [99461A934](https://www.mcmaster.com/99461A934/) |
| 9 mm wide M3 washer | 6 | [91100A120](https://www.mcmaster.com/91100A120/) |

Tools: 2 mm hex key and a PH1 Phillips screwdriver.

The M2.5 screws replace six of the keyboard's own screws. Hold a new one against an old one first. If the threads do not line up, do not use it.

## Change the design

`cad/keyglow_dock.blend` opens in Blender. `cad/scripts/keyglow_dock.py` builds the same model from code, and the sizes are at the top of the file.

Run these from the main folder, in this order:

```bash
python -m venv .venv && source .venv/bin/activate
pip install -r cad/requirements.txt

mkdir -p build
python cad/scripts/keyglow_dock.py      # the parts
python cad/scripts/check_insertion.py   # checks the parts go in, makes the fit tests
python cad/scripts/check_fit.py         # looks for parts that overlap
python cad/scripts/check_clamp.py       # estimates the force on the clips
python cad/scripts/color_parts.py       # the two-color 3MF files

python cad/scripts/guide/draw_steps.py  # booklet pictures, takes a few minutes
python cad/scripts/guide/make_pdf.py    # the booklet
```

Everything is written to `build/`, which Git ignores. `bpy` needs a specific Python version; these were last run with Python 3.13.

## Known issues

- The script also makes `8_optional_bracket.stl`. Do not print it. It blocks the groove for an LED strip at the front of the box.
- The hub, controller and logo fits are waiting on the test prints.

---

Not made by or connected to Akai Professional.

## In the Duet repository

The KeyGlow Dock is the printed casing that sits under the piano rig's small portable keyboard and holds its electronics: the SP805E board, its power bank, a USB hub and the LED strip that lights the keys.

- `cad/`: the Blender model (`keyglow_dock.blend`), a model of the keyboard to fit against (`piano_reference_model.blend`), and `scripts/`, which build the parts, check them and draw the guide (`scripts/guide/`).
- `print/`: the files to print; `print/tests/` the fit tests, `print/single_color/` the box halves in one color.
- `docs/`: the [assembly guide](docs/assembly_guide.pdf), the photos in it, and the peg map.
- `viewer/`: the interactive 3D model of the whole dock.

Rebuilding needs Python 3.13 and the packages in `cad/requirements.txt` (Blender as the `bpy` module, with trimesh, manifold3d, shapely, OpenCV, ReportLab and others); `python cad/scripts/keyglow_dock.py` writes the parts and `build/dock/keyglow_dock_v3.blend`, which the other scripts open. `color_parts.py` also needs the Poppins Bold font at `/usr/share/fonts/truetype/google-fonts/Poppins-Bold.ttf`. Nothing here is built or tested by Duet's checks.

Status: designed and checked on the computer, not printed or assembled yet.
