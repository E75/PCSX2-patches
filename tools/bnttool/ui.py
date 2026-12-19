"""bnttool window: replace a car in The Getaway / Black Monday with an edited Blender model.

Steps top to bottom: 1 open the game, 2 pick a car, 3 export it and edit it in Blender,
4 import the edited .gltf, 5 install it into a copy of the game. Long jobs run on a worker
thread; the window polls their result so it never freezes.
"""
import os
import queue
import threading
import tkinter as tk
from collections.abc import Callable
from pathlib import Path
from tkinter import filedialog, messagebox, ttk

import blender
import pack
import project

POLL_MS = 100
PREVIEW_SUBSAMPLE = 2       # shots are 800x450, shown at 400x225
SHOT_ORDER = ('shot_side.png', 'shot_front.png', 'shot_rear.png')
PAD = {'padx': 8, 'pady': 4}
HINT_EDIT = ('Edit the car in Blender (move vertices, reshape; keep object and material names).\n'
             'Then File > Export > glTF 2.0, Format "glTF Separate", into any folder.\n'
             'Textures: edit the tex_*.png files in the export folder (same size).')


class App:
    def __init__(self, root: tk.Tk) -> None:
        self.root = root
        self.game: project.Game | None = None
        self.result: project.ImportResult | None = None
        self.settings = project.load_settings()
        self.jobs: queue.Queue = queue.Queue()
        self.preview: tk.PhotoImage | None = None
        self.buttons: list[ttk.Button] = []
        root.title('bnttool - car replacer for The Getaway / Black Monday')
        root.minsize(900, 680)
        self._build()
        self._refresh()
        root.after(POLL_MS, self._poll)

    # ---------- layout ----------
    def _step(self, row: int, title: str) -> ttk.LabelFrame:
        f = ttk.LabelFrame(self.root, text=title)
        f.grid(row=row, column=0, sticky='nsew', **PAD)
        return f

    def _button(self, parent: tk.Widget, text: str, command: Callable[[], None]) -> ttk.Button:
        b = ttk.Button(parent, text=text, command=command)
        b.pack(side='left', **PAD)
        self.buttons.append(b)
        return b

    def _build(self) -> None:
        self.root.columnconfigure(0, weight=1)
        self.root.rowconfigure(1, weight=1)
        self.root.rowconfigure(5, weight=1)

        f = self._step(0, '1  Game')
        self.b_open = self._button(f, 'Open game (ISO or PACK_EE.PAK)...', self.open_game)
        self.game_label = ttk.Label(f, text='No game opened')
        self.game_label.pack(side='left', **PAD)

        f = self._step(1, '2  Car')
        f.columnconfigure(1, weight=1)
        f.rowconfigure(1, weight=1)
        self.filter = tk.StringVar()
        self.filter.trace_add('write', lambda *_: self._fill_list())
        ttk.Entry(f, textvariable=self.filter).grid(row=0, column=0, sticky='ew', **PAD)
        self.cars = tk.Listbox(f, height=12, width=28, exportselection=False)
        self.cars.grid(row=1, column=0, sticky='ns', **PAD)
        self.cars.bind('<<ListboxSelect>>', lambda _: self._refresh())
        self.preview_label = ttk.Label(f, text='Type to filter. Pick a car.', anchor='center')
        self.preview_label.grid(row=0, column=1, rowspan=2, sticky='nsew', **PAD)

        f = self._step(2, '3  Edit in Blender')
        row = ttk.Frame(f)
        row.pack(fill='x')
        self.b_export = self._button(row, 'Export car for Blender', self.export_car)
        self.b_blender = self._button(row, 'Open in Blender', self.open_blender)
        self.b_folder = self._button(row, 'Open export folder', self.open_folder)
        ttk.Label(f, text=HINT_EDIT, foreground='#555').pack(anchor='w', **PAD)

        f = self._step(3, '4  Import the edited model')
        self.b_import = self._button(f, 'Import edited .gltf...', self.import_car)
        self.size_bar = ttk.Progressbar(f, length=220, maximum=1.0)
        self.size_bar.pack(side='left', **PAD)
        self.import_label = ttk.Label(f, text='')
        self.import_label.pack(side='left', **PAD)

        f = self._step(4, '5  Install into a copy of the game')
        self.b_install = self._button(f, 'Install into game copy...', lambda: self.install(restore=False))
        self.b_restore = self._button(f, 'Put original car back', lambda: self.install(restore=True))
        self.b_doors = self._button(f, 'Make all cars enterable...', self.add_door_handles)
        self.copy_label = ttk.Label(f, text=self.settings.get('copy', 'The original game file is never changed.'))
        self.copy_label.pack(side='left', **PAD)

        f = self._step(5, 'Log')
        self.log = tk.Text(f, height=8, wrap='word', state='disabled')
        bar = ttk.Scrollbar(f, command=self.log.yview)
        self.log['yscrollcommand'] = bar.set
        bar.pack(side='right', fill='y')
        self.log.pack(fill='both', expand=True)

    # ---------- state ----------
    def _car(self) -> pack.PackFile | None:
        sel = self.cars.curselection()
        if not self.game or not sel:
            return None
        name = self.cars.get(sel[0])
        return next(pf for pf in self.game.cars if project.car_name(pf) == name)

    def _fill_list(self) -> None:
        self.cars.delete(0, 'end')
        if self.game:
            text = self.filter.get().lower()
            for pf in self.game.cars:
                if text in project.car_name(pf):
                    self.cars.insert('end', project.car_name(pf))
        self._refresh()

    def _refresh(self, busy: bool = False) -> None:
        """Enable only the buttons whose step is ready; show the car preview."""
        car = self._car()
        exported = car is not None and project.exported_gltf(self.game, car).exists()
        imported = self.result is not None and car is not None and self.result.new_bnt.parent == project.car_dir(self.game, car)
        ready = {self.b_open: True, self.b_export: car is not None, self.b_blender: exported, self.b_folder: exported,
                 self.b_import: exported, self.b_install: imported and self.result.ok, self.b_restore: exported,
                 self.b_doors: self.game is not None}
        for b, on in ready.items():
            b.state(['!disabled'] if on and not busy else ['disabled'])
        self._show_preview(car)

    def _show_preview(self, car: pack.PackFile | None) -> None:
        self.preview = None
        text = 'Type to filter. Pick a car.'
        if car is not None:
            folder = project.exported_gltf(self.game, car).parent
            shot = next((folder / s for s in SHOT_ORDER if (folder / s).exists()), None)
            if shot is not None:
                self.preview = tk.PhotoImage(file=str(shot)).subsample(PREVIEW_SUBSAMPLE)
            text = f'{car.name}  {car.size:,} bytes' + ('' if shot else '\n\nExport the car to see a preview.')
        self.preview_label.configure(image=self.preview or '', text=text, compound='top')

    def say(self, *lines: str) -> None:
        self.log.configure(state='normal')
        for ln in lines:
            self.log.insert('end', ln + '\n')
        self.log.see('end')
        self.log.configure(state='disabled')

    # ---------- background jobs ----------
    def _run(self, title: str, job: Callable[[], object], done: Callable[[object], None]) -> None:
        self.say(f'> {title}...')
        self._refresh(busy=True)
        self.root.configure(cursor='watch')

        def work() -> None:
            try:
                self.jobs.put((done, job(), None))
            except Exception as e:  # noqa: BLE001 - thread boundary: any failure must reach the window, else it stays busy
                self.jobs.put((done, None, e))
        threading.Thread(target=work, daemon=True).start()

    def _poll(self) -> None:
        try:
            done, value, error = self.jobs.get_nowait()
        except queue.Empty:
            pass
        else:
            self.root.configure(cursor='')
            if error is not None:
                self.say(f'ERROR: {error}')
                messagebox.showerror('bnttool', str(error))
            else:
                done(value)
            self._refresh()
        self.root.after(POLL_MS, self._poll)

    # ---------- actions ----------
    def open_game(self) -> None:
        path = filedialog.askopenfilename(title='Open the game', initialdir=self.settings.get('game_dir'),
                                          filetypes=[('Game image or pack', '*.iso *.pak'), ('All files', '*.*')])
        if not path:
            return
        self.settings['game_dir'] = str(Path(path).parent)
        project.save_settings(self.settings)

        def done(game: project.Game) -> None:
            self.game, self.result = game, None
            self.game_label.configure(text=f'{game.path.name}: {len(game.cars)} cars')
            self.say(f'{game.path}: {len(game.cars)} cars')
            self._fill_list()
        self._run(f'reading {Path(path).name}', lambda: project.open_game(Path(path)), done)

    def export_car(self) -> None:
        car = self._car()
        gltf = project.exported_gltf(self.game, car)

        def job() -> list[str]:
            lines = project.export_car(self.game, car)
            try:
                lines += blender.shots(gltf)
            except (FileNotFoundError, ValueError) as e:
                lines.append(f'no preview: {e}')
            return lines
        self._run(f'exporting {car.name}', job, lambda lines: self.say(*lines, f'Ready: {gltf.parent}'))

    def open_blender(self) -> None:
        try:
            blender.open_gltf(project.exported_gltf(self.game, self._car()))
            self.say('Blender is starting with the car loaded.')
        except FileNotFoundError as e:
            messagebox.showerror('bnttool', str(e))

    def open_folder(self) -> None:
        os.startfile(project.exported_gltf(self.game, self._car()).parent)

    def import_car(self) -> None:
        car = self._car()
        path = filedialog.askopenfilename(title='Edited model (.gltf / .glb)', initialdir=self.settings.get('edit_dir'),
                                          filetypes=[('glTF', '*.gltf *.glb')])
        if not path:
            return
        self.settings['edit_dir'] = str(Path(path).parent)
        project.save_settings(self.settings)

        def done(r: project.ImportResult) -> None:
            self.result = r
            limit = min(r.room, r.slot_limit) if r.slot_limit else r.room
            self.size_bar['value'] = min(r.size / limit, 1.0)
            verdict = 'ready to install' if r.ok else 'NOT installable (see log)'
            self.import_label.configure(text=f'{r.size:,} of {limit:,} bytes - {verdict}')
            self.say(*r.lines)
            if r.size > r.room:
                self.say(f'Too big: {r.size:,} bytes, the original car occupies {r.room:,}. Remove detail and import again.')
        self._run(f'importing {Path(path).name}', lambda: project.import_car(self.game, car, Path(path)), done)

    def _ask_copy(self) -> Path | None:
        path = filedialog.asksaveasfilename(title='Game copy to install into (created when new)',
                                            initialfile=self.settings.get('copy', f'{self.game.path.stem}_mod{self.game.path.suffix}'),
                                            defaultextension=self.game.path.suffix, confirmoverwrite=False)
        if not path:
            return None
        self.settings['copy'] = path
        project.save_settings(self.settings)
        self.copy_label.configure(text=path)
        return Path(path)

    def install(self, restore: bool) -> None:
        car = self._car()
        path = self._ask_copy()
        if path is None:
            return
        data = project.car_dir(self.game, car) / f'{project.car_name(car)}.bnt' if restore else self.result.new_bnt
        self._run(f'installing into {path.name}', lambda: project.install(self.game, car, data, path),
                  lambda lines: self.say(*lines, 'Done. Start the copy in PCSX2.'))

    def add_door_handles(self) -> None:
        path = self._ask_copy()
        if path is None:
            return
        self._run(f'adding door handles in {path.name}', lambda: project.add_door_handles(self.game, path),
                  lambda lines: self.say(*lines, 'Done. Start the copy in PCSX2.'))


def main() -> None:
    root = tk.Tk()
    App(root)
    root.mainloop()


if __name__ == '__main__':
    main()
