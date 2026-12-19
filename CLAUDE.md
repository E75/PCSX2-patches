# PCSX2-patches (public)

Public home of finished PCSX2 patches/mods by E75 for PS2 games he likes to tinker with. Hobby and educational use; the README states this, the "own bought disc image" rule and that credit to E75 is required.

## Rules
- Exception: `tools/bnttool` (run by players on their own disc image) is published; synced by `python tools/sync_public.py` in the private repo. No other source.
- bnttool is an optional extra for The Getaway: it patches the player's own bought image so the ten unused/beta cars become enterable; the menu patch works without it, a bit less. READMEs must say so. Every script starts with a short English intro docstring (what, how, optional or not).
- Only final, tested `<SERIAL>/<SERIAL>_<CRC>.pnach` + a per-game `README.md` per game. No source (`*.s`, generators, tools), notes, registry, plans, research, ISO/ELF/BIOS/savestates. All of that stays in the private repo `PCSX2-game-patches`.
- Every game README has: one screenshot (`screenshot.png`), short intro, install steps, and a table of every section and every menu row with what it does.
- Keep the root README game table in step when a game is added. Chat in Dutch; files, commits in English.
- Pushing/publishing here is outward-facing: ask before the first push of a session.
- Patches are synced here from the private repo with `python tools/sync_public.py` (run there) after the owner approves; never edit the `.pnach` by hand here.
