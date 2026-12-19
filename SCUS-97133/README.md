# The Getaway (NTSC-U) - SCUS-97133 / CRC E21404E2

<!-- screenshot: add screenshot.png to this folder and show it here with ![The Getaway with the patch](screenshot.png) -->

File: [`SCUS-97133_E21404E2.pnach`](SCUS-97133_E21404E2.pnach). Install: see the [main README](../README.md). Requires your own, officially bought disc image.

## Step 0 (recommended): patch your disc image so every spawned car is enterable

Ten car bodies the menu can spawn (BENTLEY, CORTINA, GOLF, GOLFMOD, GRANADA, LTRANSIT, MERC280, PARKLAG, VOYAGER, VR4) are unused or beta cars without door handles: you can see them but not get in. The tool [`tools/bnttool`](../tools/bnttool/) fixes this in a **copy of your own disc image** (Python 3.10+, no packages):

    python tools/bnttool doors "The Getaway.iso" -o "Getaway_doors.iso"

Then use `Getaway_doors.iso` in PCSX2 and **cold boot** it (an old savestate holds the old file table; make a new savestate afterwards). Your original image is not changed. Full instructions: [tools/bnttool/README.md](../tools/bnttool/README.md). The tool patches a copy of your own, officially bought image. **Optional:** without this step the menu works too, just a bit less (those ten cars can be spawned but not entered).

## The menu

The patch has one section, **Menu by E75 - all options**; every option lives in it. Enable it in PCSX2 (`Properties > Patches`). In game press **R1 + D-pad up** to open or close the menu (Circle also closes). D-pad up/down = row, left/right or Cross = change. The game is paused while the menu is open. Choices last until the game restarts (savestates keep them).

| Menu row | What it does |
|---|---|
| CAR + SPAWN NOW | Pick a car (102 known to work) and place it in front of you. The menu stays open as a loading screen until the car stands there. |
| PED + CHANGE PED | Re-skin the player as one of 110 cast models (ORIGINAL = back). A respawn or level load restores the original. In a busy scene a big model can show LOAD FAILED; try again in a quieter spot. |
| EXTRA FEATURES | Master switch. OFF = the original game (all rows below off/native and locked); ON brings your choices back. |
| DRIVING | REALISTIC: player car slides less, grip returns faster, steering is quicker, stronger brakes and pull-away. |
| UNIQUE TRAFFIC | Rare, unused, service and police cars (and prototype cars) join the traffic so you can steal one. |
| GOD MODE / CAR INVINCIBLE | Player health stays full / the player car takes no damage. |
| NO CLIP L3 R3 | Fly through walls on foot: click L3+R3 to toggle, left stick moves, RT up, LT down, A = faster. |
| ORBIT CAMERA | GTA-style 360 camera: right stick turns it, R3 = look back, L3 = reset behind the player. |
| WALL COLLISION | The camera no longer goes through walls. |
| CAM DISTANCE / HEIGHT / FOV | Camera distance, height and field of view on foot. |
| CAR CAM DISTANCE / HEIGHT / FOV | The same for driving. |
| CAM SPEED | Camera stick sensitivity. |
| INVERT Y | Invert the right stick up/down. |
| WIDESCREEN | Hor+ widescreen (16:9 / 21:9). Also set PCSX2's aspect ratio. |
| BUTTONS | Modern controls (car: RT gas, LT brake/reverse, RB handbrake, Y or B get out; on foot: LT lock-on, LB free aim, RT fire). |
| TARGET SWITCH | While locked on (LT), flick the right stick left/right to jump to the next target. |
| TEXTURE LOAD | Sharper building textures when the camera looks away from the original direction. |

Starts with: orbit camera, wall collision, modern buttons, target switch, sharp textures and unique traffic on; cheats off.

Patch by **E75** - reuse is welcome, credit E75 by name.
