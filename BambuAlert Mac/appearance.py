import sqlite3
from contextlib import closing
from dataclasses import dataclass
from pathlib import Path


@dataclass(frozen=True)
class Palette:
    canvas: str
    panel: str
    field: str
    text: str
    muted: str
    control: str
    hover: str
    border: str
    accent: str
    accent_hover: str
    selection: str
    success: str
    error: str
    warning: str


LIGHT = Palette(
    canvas="#eef2f4", panel="#ffffff", field="#ffffff", text="#18272b", muted="#55676e",
    control="#e8eef0", hover="#dae8e2", border="#788b91", accent="#17694e", accent_hover="#0d523b",
    selection="#dceee6", success="#126345", error="#a52d33", warning="#825009",
)
DARK = Palette(
    canvas="#111217", panel="#1b1d24", field="#171920", text="#f3f4f8", muted="#a9aebc",
    control="#282b35", hover="#34394a", border="#383c49", accent="#2858b1", accent_hover="#356bcb",
    selection="#25365a", success="#6cdfa0", error="#ff818e", warning="#ffca73",
)


class AppearancePreferences:
    def __init__(self, path: Path):
        self.path = path
        with closing(sqlite3.connect(path)) as db, db:
            db.execute("""
                CREATE TABLE IF NOT EXISTS app_preferences (
                    name TEXT PRIMARY KEY,
                    enabled INTEGER NOT NULL CHECK (enabled IN (0, 1))
                )
            """)

    def dark_enabled(self) -> bool:
        with closing(sqlite3.connect(self.path)) as db:
            row = db.execute("SELECT enabled FROM app_preferences WHERE name = 'dark_theme'").fetchone()
        return bool(row[0]) if row else True

    def set_dark_enabled(self, enabled: bool) -> None:
        with closing(sqlite3.connect(self.path)) as db, db:
            db.execute("""
                INSERT INTO app_preferences (name, enabled) VALUES ('dark_theme', ?)
                ON CONFLICT(name) DO UPDATE SET enabled = excluded.enabled
            """, (enabled,))


def apply_widget_styles(root, style, colors: Palette):
    root.configure(background=colors.canvas)
    style.configure(
        ".", background=colors.canvas, foreground=colors.text, bordercolor=colors.border,
        lightcolor=colors.border, darkcolor=colors.border, troughcolor=colors.field,
        selectbackground=colors.accent, selectforeground="#ffffff", insertcolor=colors.text,
        focuscolor=colors.success,
    )
    style.map(
        ".", background=[("disabled", colors.canvas), ("active", colors.hover)],
        foreground=[("disabled", colors.muted)], selectbackground=[("!focus", colors.selection)],
        selectforeground=[("!focus", colors.text)],
    )
    style.configure("TFrame", background=colors.canvas)
    style.configure("Panel.TFrame", background=colors.panel)
    style.configure("TLabel", background=colors.panel, foreground=colors.text, font=("Helvetica Neue", 10))
    style.configure("Header.TLabel", background=colors.canvas, font=("Helvetica Neue", 20, "bold"))
    style.configure("Section.TLabel", font=("Helvetica Neue", 13, "bold"))
    style.configure("Result.TLabel", foreground=colors.success, font=("Helvetica Neue", 11, "bold"))
    style.configure("Error.TLabel", foreground=colors.error, font=("Helvetica Neue", 11, "bold"))
    for tone, color in (("Success", colors.success), ("Error", colors.error), ("Preview", colors.accent)):
        style.configure(f"Alert.{tone}.TFrame", background=color)
        foreground = "#9abaff" if tone == "Preview" and colors is DARK else color
        style.configure(f"Alert.{tone}.TLabel", foreground=foreground, font=("Helvetica Neue", 10, "bold"))

    for name in ("TRadiobutton", "TCheckbutton"):
        style.configure(name, background=colors.panel, foreground=colors.text,
                        indicatorbackground=colors.field, indicatorforeground=colors.success,
                        upperbordercolor=colors.border, lowerbordercolor=colors.border, font=("Helvetica Neue", 10))
        style.map(name, background=[("active", colors.panel)],
                  indicatorbackground=[("disabled", colors.control), ("pressed", colors.hover)])
    style.configure("TButton", background=colors.control, padding=(11, 7), font=("Helvetica Neue", 10))
    style.map("TButton", background=[("disabled", colors.panel), ("pressed", colors.hover), ("active", colors.hover)],
              lightcolor=[], darkcolor=[], bordercolor=[("focus", colors.success)])
    style.configure("Action.TButton", background=colors.accent, foreground="#ffffff")
    style.map("Action.TButton", background=[("disabled", colors.control), ("active", colors.accent_hover)])
    style.configure("TEntry", fieldbackground=colors.field, foreground=colors.text, padding=(7, 4))
    style.map("TEntry", fieldbackground=[("disabled", colors.panel)], background=[("readonly", colors.panel)],
              bordercolor=[("focus", colors.success)], lightcolor=[("focus", colors.success)])
    style.configure("TCombobox", fieldbackground=colors.field, background=colors.control, foreground=colors.text,
                    arrowcolor=colors.text, padding=(7, 4))
    style.map("TCombobox", fieldbackground=[("readonly", colors.field)],
              background=[("pressed", colors.hover), ("active", colors.hover)],
              bordercolor=[("focus", colors.success)], lightcolor=[("focus", colors.success)])
    style.configure("Volume.Horizontal.TScale", background=colors.accent, troughcolor=colors.control,
                    bordercolor=colors.border, lightcolor=colors.accent, darkcolor=colors.accent,
                    sliderlength=18)
    style.map("Volume.Horizontal.TScale", background=[("active", colors.accent_hover)],
              focuscolor=[("focus", colors.success)])
    style.configure("ComboboxPopdownFrame", bordercolor=colors.border, background=colors.field)
    style.configure("Vertical.TScrollbar", background=colors.control, arrowcolor=colors.text)
    style.map("Vertical.TScrollbar", background=[("active", colors.hover), ("pressed", colors.hover)])
    style.configure("TSeparator", background=colors.border)

    style.configure("Treeview", background=colors.field, fieldbackground=colors.field, foreground=colors.text,
                    font=("Helvetica Neue", 10), rowheight=31)
    style.configure("Treeview.Heading", background=colors.control, foreground=colors.text,
                    font=("Helvetica Neue", 9, "bold"))
    style.map("Treeview", background=[("selected", colors.accent)], foreground=[("selected", "#ffffff")],
              bordercolor=[("focus", colors.success)])
    # The printer's red offline text stays visible when the row is selected.
    style.map("Printers.Treeview", background=[("selected", colors.selection)], foreground=[])
    style.configure("Navigation.TNotebook", background=colors.canvas, borderwidth=0)
    style.configure("Navigation.TNotebook.Tab", background=colors.control, foreground=colors.text,
                    padding=(16, 7), font=("Helvetica Neue", 10, "bold"))
    style.map("Navigation.TNotebook.Tab", background=[("selected", colors.accent), ("active", colors.hover)],
              foreground=[("selected", "#ffffff")], lightcolor=[])
    style.configure("Dashboard.Summary.TLabel", background=colors.canvas, foreground=colors.muted)
    style.configure("Dashboard.Card.TFrame", background=colors.panel)
    style.configure("Dashboard.Thumbnail.TLabel", background="#ffffff", padding=3)
    style.configure("Dashboard.Name.TLabel", font=("Helvetica Neue", 12, "bold"))
    style.configure("Dashboard.File.TLabel", foreground=colors.muted)
    style.configure("Dashboard.Secondary.TLabel", foreground=colors.muted, font=("Helvetica Neue", 9))
    style.configure("Dashboard.Detail.TButton", padding=(8, 4), font=("Helvetica Neue", 9))
    style.layout("Dashboard.Filter.TRadiobutton", [
        ("Button.border", {"sticky": "nswe", "children": [
            ("Button.focus", {"sticky": "nswe", "children": [
                ("Button.padding", {"sticky": "nswe", "children": [("Radiobutton.label", {"sticky": "nswe"})]}),
            ]}),
        ]}),
    ])
    style.configure("Dashboard.Filter.TRadiobutton", padding=(11, 6), background=colors.control,
                    bordercolor=colors.canvas, lightcolor=colors.control, darkcolor=colors.control)
    style.map("Dashboard.Filter.TRadiobutton", background=[("selected", colors.selection), ("active", colors.hover)],
              bordercolor=[("selected", colors.accent), ("focus", colors.text), ("!selected", colors.border)],
              lightcolor=[], darkcolor=[])
    progress = "#538dff" if colors is DARK else "#2b63ce"
    style.configure("Dashboard.Horizontal.TProgressbar", background=progress, troughcolor=colors.control,
                    bordercolor=colors.control, lightcolor=progress, darkcolor=progress, thickness=6)


def apply_combobox_list_style(widget, colors: Palette):
    # Tk creates the drop-down as a classic Listbox, outside the ttk style system.
    popup = widget.tk.call("ttk::combobox::PopdownWindow", widget)
    widget.tk.call(f"{popup}.f.l", "configure", "-font", ("Helvetica Neue", 10),
                   "-background", colors.field, "-foreground", colors.text,
                   "-selectbackground", colors.accent, "-selectforeground", "#ffffff")


def apply_text_style(widget, colors: Palette):
    widget.configure(background=colors.panel, foreground=colors.text, insertbackground=colors.text,
                     selectbackground=colors.accent, selectforeground="#ffffff")
