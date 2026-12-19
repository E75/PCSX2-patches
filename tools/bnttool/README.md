# bnttool — make every car in The Getaway enterable

The Getaway (USA, SCUS-97133) has 10 car bodies that the PCSX2 patch can spawn but you cannot get into:
BENTLEY, CORTINA, GOLF, GOLFMOD, GRANADA, LTRANSIT, MERC280, PARKLAG, VOYAGER and VR4. Their models lack door-handle
points. bnttool adds those points to the cars in **your own** disc image. Nothing from the game is shipped.

## What you need
- Your own disc image of The Getaway (USA), as an `.iso` file.
- Python 3.10 or newer (python.org; on Windows tick "tcl/tk" during install, it is on by default).
  No extra packages.
- This `bnttool` folder.
- About 4.5 GB of free disk space if you choose a copy (recommended).

## Option A: the window
1. Run `python bnttool` from the folder that holds `bnttool`. The bnttool window opens.
2. Click **Open game (ISO or PACK_EE.PAK)...** and pick your `.iso`.
3. Click **Make all cars enterable...** and choose a name for the copy, for example `Getaway_doors.iso`.
   Your original image is not changed.
4. Wait for "Done". Then add the copy to PCSX2's game list.

## Option B: the command line
Patch a copy (recommended):

    python bnttool doors "The Getaway.iso" -o "Getaway_doors.iso"

Or patch the image itself. An undo copy is kept in `Documents\bnttool\<image name>\undo\`:

    python bnttool doors "The Getaway.iso" --in-place
    python bnttool restore "The Getaway.iso"      (puts the original bytes back)

Running `doors` a second time is safe. It always starts again from the original cars.
The tool prints what it is doing and ends with `DONE: ... cars patched` (exit code 0) or `FAILED: <reason>` (exit code 1). Only trust the image after `DONE`.

## After patching
- **Cold boot** the patched image in PCSX2 (Boot ISO). A savestate holds the game's file table from before the
  patch, so without a fix the patched cars no longer load (`LOAD FAILED` in Menu by E75). The Menu by E75 section and
  the section `Fixes\Never freeze on a changed disc image (old savestates)` re-read the table, so old savestates work too.
- Make a new savestate after the cold boot. Memory-card saves are fine.
- Walk up to the driver's door and press the enter button, as with any other car. The car must stand still.

## Known issue
- BENTLEY: the left door swings around the wrong point while you get in. You can still enter and drive.

## More
The other commands (export a car to Blender, import or replace it, verify, inject) are listed by `python bnttool --help`.
