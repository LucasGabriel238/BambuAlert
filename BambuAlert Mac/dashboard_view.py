import tkinter as tk
from collections import Counter
from math import hypot
from pathlib import Path
from tkinter import font, ttk

from appearance import DARK
from bambu import ACTIVE_PRINT_STATES
from localization import phrase
from printer_status import JOB_STATES, filament_slots, printer_condition, remaining_text, temperature_text


FILTERS = {
    "all": "Todas",
    "printing": "Imprimindo",
    "finished": "Finalizadas",
    "attention": "Atenção",
    "unavailable": "Sem conexão",
}


def rounded_points(width, height, radius):
    left, top, right, bottom = 1, 1, width - 1, height - 1
    return (
        left + radius, top, right - radius, top, right - radius, top, right, top,
        right, top + radius, right, top + radius, right, bottom - radius, right, bottom - radius, right, bottom,
        right - radius, bottom, right - radius, bottom, left + radius, bottom, left + radius, bottom, left, bottom,
        left, bottom - radius, left, bottom - radius, left, top + radius, left, top + radius, left, top,
        left + radius, top,
    )


def rounded_photo(master, width, height, background, layers):
    """Blend rounded shapes into their background at the final display size."""
    background_rgb = bytes.fromhex(background[1:])
    pixels = [[background_rgb] * width for _ in range(height)]
    center_x, center_y = width / 2, height / 2

    for inset, radius, color in layers:
        foreground = bytes.fromhex(color[1:])
        straight_x = center_x - inset - radius
        straight_y = center_y - inset - radius
        for y, row in enumerate(pixels):
            dy = abs(y + 0.5 - center_y) - straight_y
            for x, original in enumerate(row):
                dx = abs(x + 0.5 - center_x) - straight_x
                distance = hypot(max(dx, 0), max(dy, 0)) + min(max(dx, dy), 0) - radius
                coverage = 0.5 - distance
                if coverage >= 1:
                    row[x] = foreground
                elif coverage > 0:
                    row[x] = bytes(
                        round(base + (front - base) * coverage) for base, front in zip(original, foreground)
                    )

    image = tk.PhotoImage(master=master, width=width, height=height)
    image.put(" ".join("{" + " ".join(f"#{pixel.hex()}" for pixel in row) + "}" for row in pixels))
    return image


class StatusBadge(tk.Canvas):
    def __init__(self, parent):
        super().__init__(parent, width=1, height=1, borderwidth=0, highlightthickness=0)
        self.font = font.Font(root=self, family="Helvetica Neue", size=9, weight="bold")
        self.fill = self.create_image(0, 0, anchor="nw")
        self.shape = None
        self.label = self.create_text(0, 0, font=self.font)
        self.last_render = None

    def render(self, text, tone, palette, background):
        key = (text, tone, palette, background)
        if key == self.last_render:
            return
        self.last_render = key
        accent_colors = {
            "active": ("#8ab8ff", "#253758") if palette is DARK else ("#234fa0", "#e4edff"),
            "warning": (palette.warning, "#3b2d22" if palette is DARK else "#ffefd7"),
            "error": (palette.error, "#442630" if palette is DARK else "#ffe4e8"),
            "success": (palette.success, "#233b32" if palette is DARK else "#e2f3e9"),
            "neutral": (palette.muted, palette.control),
        }
        foreground, fill = accent_colors[tone]
        width = self.font.measure(text) + 18
        height = self.font.metrics("linespace") + 7
        self.configure(width=width, height=height, background=background)
        shape = rounded_photo(self, width, height, background, [(1, height / 2 - 1, fill)])
        self.itemconfigure(self.fill, image=shape)
        self.shape = shape
        self.coords(self.label, width / 2, height / 2)
        self.itemconfigure(self.label, text=text, fill=foreground)


class PrinterCard(tk.Canvas):
    INSET = 14

    def __init__(self, parent, serial, locale, open_printer, show_on_focus, image):
        super().__init__(parent, width=1, height=164, borderwidth=0, highlightthickness=0)
        self.locale = locale
        self.rendered = None
        self.group = "other"
        self.slots = ()
        self.filament_images = {}
        self.palette = None
        self.tone = "neutral"
        self.badge_text = ""
        self.border = self.create_polygon(0, 0, 0, 0, smooth=True, splinesteps=16)
        surface = ttk.Frame(self, style="Dashboard.Card.TFrame")
        surface.columnconfigure(1, weight=1)
        self.inner = self.create_window(self.INSET, self.INSET, window=surface, anchor="nw")
        self.bind("<Configure>", self.resize)
        surface.bind("<Configure>", self.fit_height)
        thumbnail = ttk.Label(surface, image=image, style="Dashboard.Thumbnail.TLabel")
        thumbnail.grid(row=0, column=0, rowspan=3, sticky="nw", padx=(0, 12))
        body = ttk.Frame(surface, style="Dashboard.Card.TFrame")
        body.columnconfigure(0, weight=1)
        body.grid(row=0, column=1, sticky="ew")

        self.name = ttk.Label(body, style="Dashboard.Name.TLabel", width=1)
        self.name.grid(row=0, column=0, sticky="ew", padx=(0, 8))
        self.badge = StatusBadge(body)
        self.badge.grid(row=0, column=1, sticky="e")
        self.file = ttk.Label(body, style="Dashboard.File.TLabel", width=1)
        self.file.grid(row=1, column=0, columnspan=2, sticky="ew", pady=(3, 6))

        self.bar = ttk.Progressbar(body, mode="determinate", style="Dashboard.Horizontal.TProgressbar")
        self.bar.grid(row=2, column=0, columnspan=2, sticky="ew")
        self.progress = ttk.Label(body, style="Dashboard.Secondary.TLabel")
        self.progress.grid(row=3, column=0, sticky="w", pady=(3, 0))
        self.remaining = ttk.Label(body, style="Dashboard.Secondary.TLabel")
        self.remaining.grid(row=3, column=1, sticky="e", pady=(3, 0))

        self.nozzle = ttk.Label(body, style="Dashboard.Secondary.TLabel")
        self.nozzle.grid(row=4, column=0, sticky="w", pady=(5, 0))
        self.bed = ttk.Label(body, style="Dashboard.Secondary.TLabel")
        self.bed.grid(row=4, column=1, sticky="e", pady=(5, 0))
        self.filaments = tk.Canvas(body, height=20, width=121, borderwidth=0, highlightthickness=0)
        self.filaments.grid(row=5, column=0, sticky="w", pady=(5, 0))
        self.details = locale.widget(
            ttk.Button, body, text="Ver detalhes", style="Dashboard.Detail.TButton",
            command=lambda: open_printer(serial),
        )
        self.details.grid(row=5, column=1, sticky="e", pady=(5, 0))
        self.details.bind("<FocusIn>", lambda _event: show_on_focus(self))

    def resize(self, event):
        self.itemconfigure(self.inner, width=max(1, event.width - 2 * self.INSET))
        self.coords(self.border, *rounded_points(event.width, event.height, 10))

    def fit_height(self, event):
        height = max(151, event.height + 2 * self.INSET)
        if height != int(self.cget("height")):
            self.configure(height=height)

    def set_palette(self, palette):
        self.palette = palette
        self.configure(background=palette.canvas)
        self.color_border()
        self.draw_filaments(palette)

    def color_border(self):
        palette = self.palette
        border = {"warning": palette.warning, "error": palette.error}.get(self.tone, palette.border)
        self.itemconfigure(self.border, fill=palette.panel, outline=border)
        self.badge.render(self.badge_text, self.tone, palette, palette.panel)

    def refresh(self, printer, snapshot, connection, unreachable, palette):
        language = self.locale.language
        key = (printer, snapshot, connection, unreachable, language)
        if key == self.rendered:
            return
        if self.palette is None:
            self.set_palette(palette)
        self.rendered = key
        t = self.locale.text
        condition = printer_condition(printer, snapshot, connection, unreachable)
        self.group = condition.group
        self.name.configure(text=printer.name)
        if (self.badge_text, self.tone) != (t(condition.label), condition.tone):
            self.badge_text, self.tone = t(condition.label), condition.tone
            self.color_border()
        state = snapshot.print_state if snapshot else ""
        file = snapshot.job_name if state in JOB_STATES else ""
        self.file.configure(text=file or t(condition.note))

        progress = snapshot.progress if state in ACTIVE_PRINT_STATES else None
        remaining = snapshot.remaining_minutes if state in ACTIVE_PRINT_STATES else None
        if progress is None:
            self.bar.grid_remove()
        else:
            self.bar.configure(value=progress)
            self.bar.grid()
        self.progress.configure(text=f"{progress}%" if progress is not None else "")
        time = remaining_text(remaining, language) if remaining is not None else ""
        self.remaining.configure(text=t(phrase("Restam {time}", time=time)) if time else "")
        if progress is None and not time:
            self.progress.grid_remove()
            self.remaining.grid_remove()
        else:
            self.progress.grid()
            self.remaining.grid()

        nozzle = temperature_text(snapshot.nozzle_temperature if snapshot else None, language, "—")
        bed = temperature_text(snapshot.bed_temperature if snapshot else None, language, "—")
        self.nozzle.configure(text=t(phrase("Bico {temperature}", temperature=nozzle)))
        self.bed.configure(text=t(phrase("Mesa {temperature}", temperature=bed)))
        slots = filament_slots(snapshot) if snapshot else ()
        if slots != self.slots:
            self.slots = slots
            self.draw_filaments(palette)

    def draw_filaments(self, palette):
        self.filaments.configure(background=palette.panel, height=max(1, (len(self.slots) + 6) // 7) * 18)
        self.filaments.delete("all")
        self.filament_images.clear()
        for index, slot in enumerate(self.slots):
            row, column = divmod(index, 7)
            if slot not in self.filament_images:
                layers = []
                if slot.active:
                    layers.extend(((0.5, 8, palette.success), (1.75, 6.75, palette.panel)))
                layers.extend(((2.65, 5.85, palette.border), (3.4, 5.1, slot.color or palette.panel)))
                self.filament_images[slot] = rounded_photo(self.filaments, 17, 17, palette.panel, layers)
            self.filaments.create_image(column * 17, row * 18, image=self.filament_images[slot], anchor="nw")


class DashboardView(ttk.Frame):
    def __init__(self, parent, locale, open_printer, add_printer):
        super().__init__(parent, padding=(3, 14, 3, 0))
        self.locale = locale
        self.open_printer = open_printer
        self.cards = {}
        self.visible = ()
        self.columns = 1
        self.busy = False
        self.online = 0
        self.filter = tk.StringVar(self, "all")
        asset = Path(__file__).with_name("assets") / "a1.png"
        self.thumbnail = tk.PhotoImage(master=self, file=asset).subsample(6, 6)

        filter_bar = ttk.Frame(self)
        filter_bar.pack(fill="x", pady=(1, 13))
        self.summary = StatusBadge(filter_bar)
        self.summary.pack(side="right", padx=(8, 7))
        self.filters = {}
        for name in FILTERS:
            button = ttk.Radiobutton(
                filter_bar, style="Dashboard.Filter.TRadiobutton", variable=self.filter, value=name,
                command=self.change_filter,
            )
            button.pack(side="left", padx=(3, 6))
            self.filters[name] = button

        viewport = ttk.Frame(self)
        viewport.pack(fill="both", expand=True)
        self.canvas = tk.Canvas(
            viewport, width=1, height=1, borderwidth=0, highlightthickness=0, yscrollincrement=20, takefocus=True,
        )
        self.canvas.pack(side="left", fill="both", expand=True)
        scroll = ttk.Scrollbar(viewport, orient="vertical", command=self.canvas.yview)
        scroll.pack(side="right", fill="y")
        self.canvas.configure(yscrollcommand=scroll.set)
        self.deck = ttk.Frame(self.canvas)
        self.deck.columnconfigure(0, weight=1, uniform="printers")
        self.window = self.canvas.create_window(0, 0, window=self.deck, anchor="nw")
        self.deck.bind("<Configure>", self.update_scrollregion)
        self.canvas.bind("<Configure>", self.resize)
        self.canvas.bind("<Prior>", lambda _event: self.canvas.yview_scroll(-1, "pages"))
        self.canvas.bind("<Next>", lambda _event: self.canvas.yview_scroll(1, "pages"))
        self.winfo_toplevel().bind("<MouseWheel>", self.scroll_with_mouse, add="+")

        self.empty = ttk.Frame(self.canvas)
        self.empty_label = ttk.Label(self.empty, style="Dashboard.Summary.TLabel")
        self.empty_label.pack()
        self.add_button = locale.widget(ttk.Button, self.empty, text="Nova impressora", command=add_printer)

    def set_palette(self, palette):
        self.palette = palette
        self.canvas.configure(background=palette.canvas)
        self.render_summary()
        for card in self.cards.values():
            card.set_palette(palette)

    def render_summary(self):
        text = self.locale.text(phrase("{online}/{count} ao vivo", online=self.online, count=len(self.cards)))
        self.summary.render(text, "success" if self.online else "neutral", self.palette, self.palette.canvas)

    def set_busy(self, busy):
        self.busy = busy
        state = ["disabled" if busy else "!disabled"]
        self.add_button.state(state)
        for card in self.cards.values():
            card.details.state(state)

    def refresh(self, printers, snapshots, monitor_status, offline):
        for serial in self.cards.keys() - printers.keys():
            self.cards.pop(serial).destroy()
        for serial, printer in printers.items():
            if serial not in self.cards:
                card = PrinterCard(self.deck, serial, self.locale, self.open_printer, self.reveal_card, self.thumbnail)
                if self.busy:
                    card.details.state(["disabled"])
                self.cards[serial] = card
            _, connection = monitor_status.get(serial, (False, ""))
            self.cards[serial].refresh(printer, snapshots.get(serial), connection, serial in offline, self.palette)
        self.cards = {serial: self.cards[serial] for serial in printers}
        self.online = sum(active for active, _ in monitor_status.values())
        self.render_summary()
        counts = Counter(card.group for card in self.cards.values())
        counts["all"] = len(self.cards)
        for name, label in FILTERS.items():
            self.filters[name].configure(text=f"{self.locale.text(label)} ({counts[name]})")
        self.update_grid()

    def change_filter(self):
        self.canvas.yview_moveto(0)
        self.update_grid()

    def update_grid(self, *, resized=False):
        group = self.filter.get()
        visible = tuple(serial for serial, card in self.cards.items() if group == "all" or group == card.group)
        if resized or visible != self.visible:
            for serial in self.visible:
                if serial in self.cards and serial not in visible:
                    self.cards[serial].grid_remove()
            for index, serial in enumerate(visible):
                row, column = divmod(index, self.columns)
                self.cards[serial].grid(row=row, column=column, sticky="nsew", padx=7, pady=7)
            self.visible = visible
        if visible:
            self.empty.place_forget()
        else:
            message = "Nenhuma impressora neste filtro." if self.cards else "Cadastre uma A1 para receber alertas."
            self.empty_label.configure(text=self.locale.text(message))
            if self.cards:
                self.add_button.pack_forget()
            else:
                self.add_button.pack(pady=(10, 0))
            self.empty.place(relx=0.5, rely=0.5, anchor="center")

    def resize(self, event):
        self.canvas.itemconfigure(self.window, width=event.width)
        columns = max(1, min(4, event.width // 325))
        if columns != self.columns:
            self.columns = columns
            for index in range(4):
                self.deck.columnconfigure(index, weight=int(index < columns), uniform="printers" if index < columns else "")
            self.update_grid(resized=True)
        self.update_scrollregion()

    def update_scrollregion(self, _event=None):
        if self.visible:
            self.canvas.configure(scrollregion=self.canvas.bbox(self.window))
        else:
            self.canvas.configure(scrollregion=(0, 0, 0, 0))

    def scroll_with_mouse(self, event):
        target = self.winfo_containing(event.x_root, event.y_root)
        if event.delta and (target is self.canvas or str(target).startswith(f"{self.canvas}.")):
            self.canvas.yview_scroll(-1 if event.delta > 0 else 1, "units")
            return "break"

    def reveal_card(self, card):
        top = self.canvas.canvasy(0)
        height = self.canvas.winfo_height()
        bottom = card.winfo_y() + card.winfo_height()
        total = max(1, self.deck.winfo_height())
        if card.winfo_y() < top:
            self.canvas.yview_moveto(card.winfo_y() / total)
        elif bottom > top + height:
            self.canvas.yview_moveto((bottom - height + 20) / total)
