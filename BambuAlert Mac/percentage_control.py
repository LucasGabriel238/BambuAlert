import sqlite3
import tkinter as tk
from tkinter import ttk


class PercentageControl(ttk.Frame):
    def __init__(self, parent, locale, *, label, bounds, initial, apply, save, feedback, error):
        super().__init__(parent, style="Panel.TFrame")
        self.scheduler = self.winfo_toplevel()
        self.apply = apply
        self.save = save
        self.feedback = feedback
        self.error = error
        self.saved = self.current = initial
        self.pending = None
        self.value = tk.DoubleVar(self, initial)
        self.display = tk.StringVar(self, f"{initial}%")

        locale.widget(ttk.Label, self, text=label).grid(row=0, column=0, columnspan=2, sticky="w")
        self.slider = ttk.Scale(
            self, from_=bounds[0], to=bounds[1], orient="horizontal", style="Volume.Horizontal.TScale",
            length=255, takefocus=True, variable=self.value, command=self.change,
        )
        self.slider.grid(row=1, column=0, sticky="w", pady=(3, 0))
        ttk.Label(self, textvariable=self.display, width=5, anchor="e").grid(row=1, column=1, padx=(9, 0), pady=(3, 0))

    def change(self, raw_value):
        percent = round(float(raw_value))
        if percent == self.current:
            return
        self.current = percent
        self.display.set(f"{percent}%")
        self.apply(percent)
        if self.pending is not None:
            self.scheduler.after_cancel(self.pending)
            self.pending = None
        if percent != self.saved:
            self.pending = self.scheduler.after(250, self.finish_change)

    def finish_change(self):
        self.pending = None
        self.flush()

    def flush(self, *, show_feedback=True):
        if self.pending is not None:
            self.scheduler.after_cancel(self.pending)
            self.pending = None
        if self.current == self.saved:
            return
        try:
            self.save(self.current)
        except (ValueError, sqlite3.Error):
            if show_feedback:
                self.current = self.saved
                self.value.set(self.saved)
                self.display.set(f"{self.saved}%")
                self.apply(self.saved)
                self.feedback.set(self.error)
        else:
            self.saved = self.current
            if show_feedback:
                self.feedback.set("")
