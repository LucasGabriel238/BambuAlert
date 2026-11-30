import ctypes
import sys
import tkinter as tk
from collections import deque
from ctypes import wintypes
from dataclasses import dataclass
from tkinter import font, ttk

from error_catalog import localize_task_title
from localization import Localizer
from notification_size import DEFAULT_NOTICE_SIZE
from notification_sounds import DEFAULT_SOUND, DEFAULT_VOLUME
from tasks import PRINT_FINISHED_MESSAGE, Task

if sys.platform == "win32":
    from windows_notification_audio import play_notification_sound
else:
    def play_notification_sound(sound: str, volume: int):
        pass


ALERT_DURATION_MS = 10_000


@dataclass(frozen=True)
class Notice:
    title: str
    message: str
    task_id: int | None = None


def shorten_notice(text: str, limit: int) -> str:
    text = " ".join(text.split())
    if len(text) <= limit:
        return text
    excerpt = text[:limit - 1]
    # Languages such as Chinese do not put spaces between words.
    end = excerpt.rfind(" ")
    if end > limit // 2:
        excerpt = excerpt[:end]
    return excerpt.rstrip() + "…"


def primary_work_area(root) -> tuple[int, int]:
    if sys.platform == "win32":
        area = wintypes.RECT()
        if ctypes.windll.user32.SystemParametersInfoW(0x0030, 0, ctypes.byref(area), 0):
            return area.right, area.bottom
    return root.winfo_screenwidth(), root.winfo_screenheight()


def prevent_activation(window):
    if sys.platform != "win32":
        return
    user32 = ctypes.windll.user32
    get_style = user32.GetWindowLongW
    get_style.argtypes = [wintypes.HWND, ctypes.c_int]
    get_style.restype = ctypes.c_long
    set_style = user32.SetWindowLongW
    set_style.argtypes = [wintypes.HWND, ctypes.c_int, ctypes.c_long]
    set_style.restype = ctypes.c_long
    handle = int(window.frame(), 0)
    extended_style = -20
    no_activate, tool_window = 0x08000000, 0x00000080
    set_style(handle, extended_style, get_style(handle, extended_style) | no_activate | tool_window)


class DesktopAlerts:
    def __init__(
        self, root, on_show, on_hide, *, duration_ms: int = ALERT_DURATION_MS, sound: str = DEFAULT_SOUND,
        volume: int = DEFAULT_VOLUME, size: int = DEFAULT_NOTICE_SIZE, locale: Localizer | None = None,
    ):
        self.root = root
        self.on_show = on_show
        self.on_hide = on_hide
        self.duration_ms = duration_ms
        self.sound = sound
        self.volume = volume
        self.size = size
        self.locale = locale or Localizer()
        self.waiting: deque[Notice] = deque()
        self.popup = None
        self.timer = None
        self.current_notice: Notice | None = None

    def set_volume(self, volume: int):
        self.volume = volume

    def set_size(self, size: int):
        self.size = size
        if self.popup is not None:
            self.apply_popup_size(self.popup)
            self.position_popup(self.popup)

    def enqueue(self, tasks: list[Task]):
        self.waiting.extend(Notice(task.printer_name, task.title, task.id) for task in tasks)
        self.start_if_idle()

    def preview(self):
        if self.current_notice is not None and self.current_notice.task_id is None:
            play_notification_sound(self.sound, self.volume)
            return
        if any(notice.task_id is None for notice in self.waiting):
            return
        self.waiting.append(Notice("Notificação de teste", "Este é um aviso de exemplo do Bambu Alertas."))
        self.start_if_idle()

    def start_if_idle(self):
        if self.popup is None and self.timer is None and self.waiting:
            self.show_next()

    def show_next(self):
        self.timer = None
        notice = self.waiting.popleft()
        try:
            self.popup = self.open_popup(notice)
        except (OSError, tk.TclError, ValueError):
            self.finish_notice(notice)
            if self.waiting:
                self.timer = self.root.after_idle(self.show_next)
            return
        self.current_notice = notice
        if notice.task_id is not None:
            self.on_show(notice.task_id)
        self.timer = self.root.after(self.duration_ms, self.dismiss, notice)
        play_notification_sound(self.sound, self.volume)

    def open_popup(self, notice: Notice) -> tk.Toplevel:
        popup = tk.Toplevel(self.root)
        try:
            self.layout_popup(popup, notice)
            popup.deiconify()
        except (OSError, tk.TclError, ValueError):
            popup.destroy()
            raise
        return popup

    def layout_popup(self, popup: tk.Toplevel, notice: Notice):
        popup.withdraw()
        popup.overrideredirect(True)
        popup.attributes("-topmost", True)
        tone = "Preview"
        if notice.task_id is not None:
            tone = "Success" if notice.message == PRINT_FINISHED_MESSAGE else "Error"
        self.outline = ttk.Frame(popup, style=f"Alert.{tone}.TFrame")
        self.outline.pack(fill="both", expand=True)
        self.panel = ttk.Frame(self.outline, style="Panel.TFrame")
        self.panel.pack(fill="both", expand=True)

        title_style = f"Alert.{tone}.TLabel"
        styles = ttk.Style(popup)
        self.standard_title_font = font.Font(root=popup, font=styles.lookup(title_style, "font", default="TkDefaultFont"))
        self.standard_message_font = font.Font(root=popup, font=styles.lookup("TLabel", "font", default="TkDefaultFont"))
        self.title_font = self.standard_title_font.copy()
        self.message_font = self.standard_message_font.copy()
        self.title_label = ttk.Label(self.panel, style=title_style, font=self.title_font, justify="left")
        self.title_label.pack(anchor="w")
        self.message_label = ttk.Label(self.panel, font=self.message_font, justify="left")
        self.message_label.pack(anchor="w")
        self.render_notice(popup, notice)
        prevent_activation(popup)

    def apply_popup_size(self, popup):
        def scale(value):
            return max(1, round(value * self.size / DEFAULT_NOTICE_SIZE))

        left, edge = scale(5), scale(1)
        horizontal_padding = scale(13)
        self.outline.configure(padding=(left, edge, edge, edge))
        self.panel.configure(padding=(horizontal_padding, scale(10)))
        work_width = primary_work_area(popup)[0]
        maximum_wrap = work_width - 40 - left - edge - 2 * horizontal_padding
        for label, standard, scaled in (
            (self.title_label, self.standard_title_font, self.title_font),
            (self.message_label, self.standard_message_font, self.message_font),
        ):
            scaled.configure(size=round(standard.cget("size") * self.size / DEFAULT_NOTICE_SIZE))
            text = label.cget("text")
            standard_width = standard.measure(text)
            # Match the actual font metrics so rounding the point size does not add an extra line.
            wraplength = round(295 * scaled.measure(text) / standard_width) if standard_width else scale(295)
            label.configure(wraplength=min(wraplength, max(1, maximum_wrap)))
        self.message_label.pack_configure(pady=(scale(4), 0))

    def render_language(self):
        if self.popup is not None and self.current_notice is not None:
            self.render_notice(self.popup, self.current_notice)

    def render_notice(self, popup: tk.Toplevel, notice: Notice):
        if notice.task_id is None:
            title = self.locale.text(notice.title)
            message = self.locale.text(notice.message)
        else:
            title = notice.title
            message = localize_task_title(notice.message, self.locale.language)
        self.title_label.configure(text=shorten_notice(title, 48))
        self.message_label.configure(text=shorten_notice(message, 170))
        self.apply_popup_size(popup)
        self.position_popup(popup)

    def position_popup(self, popup):
        popup.update_idletasks()
        right, bottom = primary_work_area(self.root)
        x = max(0, right - popup.winfo_reqwidth() - 16)
        y = max(0, bottom - popup.winfo_reqheight() - 16)
        popup.geometry(f"+{x}+{y}")

    def dismiss(self, notice: Notice):
        self.timer = None
        self.popup.destroy()
        self.popup = None
        self.current_notice = None
        self.finish_notice(notice)
        self.start_if_idle()

    def finish_notice(self, notice: Notice):
        if notice.task_id is not None:
            self.on_hide(notice.task_id)

    def close(self):
        if self.timer is not None:
            self.root.after_cancel(self.timer)
            self.timer = None
        self.waiting.clear()
        self.current_notice = None
