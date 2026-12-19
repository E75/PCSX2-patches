# PCSX2-patches

PCSX2 patches (`.pnach`) and mods for PS2 games that I (**E75**) enjoy tinkering with: modern camera and controls, widescreen, in-game menus, cheats and quality-of-life fixes.

Made as a **hobby and for educational purposes only**.

## Games

| Game | Serial / CRC | Folder |
|---|---|---|
| The Getaway (NTSC-U) | SCUS-97133 / E21404E2 | [SCUS-97133](SCUS-97133/) |
| The Getaway: Black Monday (NTSC-U) | SCUS-97408 / E78971DF | [SCUS-97408](SCUS-97408/) |

Each game folder has the `.pnach` file and a README with a screenshot and a description of every option and menu row.

## Tools

| Tool | For | What it does |
|---|---|---|
| [bnttool](tools/bnttool/) | The Getaway (SCUS-97133) | **Optional but recommended; run it first.** Patches a copy of your own bought disc image: adds door handles to the ten unused/beta cars in a copy of your own disc image, so the cars you spawn with the menu can be entered and driven. |

## How to use

1. Buy the game and dump **your own disc** to an image. Use the exact serial/CRC from the table above (the CRC is shown in PCSX2's log and game properties).
2. The Getaway only (optional, recommended): run [bnttool](tools/bnttool/) on your image first (see [SCUS-97133](SCUS-97133/README.md)).
3. Download the `.pnach` of your game from this repo.
4. Copy it to the `patches` folder of PCSX2 (portable install: `PCSX2\patches`; otherwise open it via PCSX2 `Settings > Folders` or `Tools > Open Data Directory`, folder `patches`). Keep the file name as is.
5. In PCSX2: `Settings > Emulation > Enable Cheats` (patches), then right-click the game > `Properties > Patches` and switch on the sections you want.
6. For widescreen also set `Settings > Graphics > Aspect Ratio` to 16:9 (or 21:9 for ultrawide).

Each patch has a single section, **Menu by E75**, that bundles every option in an in-game menu (open it with R1 + D-pad up). Enable that one section; the README of the game lists every menu row.

## Legal

- **Games must be bought officially and you must use your own image (dump of your own disc).** No game files, ISO, ELF, BIOS or savestates are in this repo and none will be provided.
- We are **not responsible** for anything that was downloaded from the internet (images, BIOS, other patches). Do not ask for them.
- Use at your own risk; patches are provided as is, without warranty.

## Credit

You are welcome to reuse and adapt the `.pnach` files, but you **must credit E75 by name** (and link back to this repo).
