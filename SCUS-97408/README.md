# The Getaway: Black Monday (NTSC-U) - SCUS-97408 / CRC E78971DF

<!-- screenshot: add screenshot.png to this folder and show it here with ![Black Monday with the patch](screenshot.png) -->

File: [`SCUS-97408_E78971DF.pnach`](SCUS-97408_E78971DF.pnach). Install: see the [main README](../README.md). Requires your own, officially bought disc image.

## The menu

The patch has one section, **Menu by E75 - all options**; every option lives in it. Enable it in PCSX2 (`Properties > Patches`). In game press **R1 + D-pad up** to open or close the menu (Circle also closes). D-pad up/down = row, left/right or Cross = change. The game is paused while the menu is open. Choices last until the game restarts (savestates keep them).

| Menu row | What it does |
|---|---|
| CAR + SPAWN NOW | Pick a car model (CYCLE = next per press) for GET A CAR; SPAWN NOW (A / Cross) places it in front of you and closes the menu. |
| EXTRA FEATURES | Master switch. OFF = the original game (all rows below off/native and locked); ON brings your choices back. |
| DRIVING | REALISTIC (player car only): grip returns faster, no throttle slide, stronger brakes. |
| UNIQUE TRAFFIC | 22 rare, police and emergency cars join the traffic so you can take one. |
| GOD MODE / CAR INVINCIBLE | Player health stays full / the player car takes no damage or dents. |
| NO CLIP L3 R3 | Fly through walls on foot: click L3+R3 to toggle, left stick moves, RT up, LT down, A = faster. |
| GET A CAR SEL TRI | Select+Triangle on foot puts a new parked car (the chosen model) 6 m in front of you. |
| ORBIT CAMERA | GTA-style 360 camera: right stick turns it, hold R3 = look back, smooth return after aiming (R2 free aim). |
| WALL COLLISION | The camera no longer goes through walls. |
| CAM DISTANCE / HEIGHT / FOV | Camera distance, height and field of view on foot. |
| CAR CAM DISTANCE / HEIGHT / FOV | The same for driving. |
| CAM SPEED | Camera stick sensitivity. |
| INVERT Y | Invert the right stick up/down. |
| WIDESCREEN | Hor+ widescreen (16:9 / 21:9). Also set PCSX2's aspect ratio. |
| BUTTONS | Modern controls (car: RT gas, LT brake/reverse, X hard brake, A or RB handbrake, LB shoot). |
| TEXTURE LOAD | Sharper building textures when the camera looks away from the original direction. |

Starts with: orbit camera, wall collision, sharp textures, modern buttons and GET A CAR on; other cheats off.

## Known issue

Some unused or beta car bodies the menu can spawn carry a small "WRONG CAR" sign texture at the rear. It is only cosmetic. (No disc patching tool is needed for this game.)

## Controls (BUTTONS row)

The menu row **BUTTONS** has three settings: **DEFAULT** (original layout), **MODERN** (starts selected) and **CUSTOM** (your own layout).

Modern layout:

- **Car:** RT = accelerate, LT = brake (and reverse when standing still), A = handbrake, X = hard brake.
- **On foot:** RT = fire, LT = aim (lock-on), LB = free aim, B = reload, X = jump / vault, RB = arrest / grapple / drag / creep, D-pad up = CS gas.
- With **BUTTONS = DEFAULT** you get the original PlayStation layout back.

### Make your own layout

1. Open `SCUS-97408_*.pnach` in a text editor and find the 16 lines from `patch=1,EE,000F7D10,word,...` to `patch=1,EE,000F7D4C,word,...`. They are the CUSTOM layout.
2. Each line is one entry: the value is four hex bytes `EE CC DD SS`.
   - `EE` = `01` entry on, `00` off.
   - `CC` = context: `00` always, `01` only in a car, `02` only on foot.
   - `DD` = the game's own button for the action (leave as it is).
   - `SS` = **your** controller button (code below).
   - Example: `01010E09` = in a car, RT (`09`) presses the game's gas (`0E`). Change the last byte to use another button; set the first byte to `01` to switch an entry on (`00` = off).
   - Unused slots are `00000000`; fill one with `EE CC DD SS` to add your own mapping.
3. Save, restart the game **without a savestate**, open the menu (R1 + D-pad up) and set **BUTTONS** to **CUSTOM**.

The game's own buttons (the `DD` byte): car: gas Cross `0E`, brake / reverse Circle `0D`, handbrake R1 `0B`; on foot: fire Square `0F`, aim / lock-on R1 `0B`, free aim R2 `09`, reload L2 `08`, context action Triangle `0C`, arrest / grapple Circle `0D`, CS gas L1 `0A`.

Controller codes (two hex digits, Xbox / PlayStation):

| Code | Button | Code | Button | Code | Button |
|---|---|---|---|---|---|
| 00 | Back / Select | 06 | D-pad down | 0C | Y / Triangle |
| 01 | L3 (left stick click) | 07 | D-pad left | 0D | B / Circle |
| 02 | R3 (right stick click) | 08 | LT / L2 | 0E | A / Cross |
| 03 | Start | 09 | RT / R2 | 0F | X / Square |
| 04 | D-pad up | 0A | LB / L1 | | |
| 05 | D-pad right | 0B | RB / R1 | | |

Patch by **E75** - reuse is welcome, credit E75 by name.
