import subprocess
import tkinter as tk
import wave
from collections import deque
from dataclasses import dataclass
from pathlib import Path
from tempfile import TemporaryDirectory
from threading import Thread
from tkinter import font, ttk

from error_catalog import localize_task_title
from localization import Localizer
from notification_size import DEFAULT_NOTICE_SIZE
from notification_sounds import DEFAULT_SOUND, DEFAULT_VOLUME, SOUND_LABELS
from pcm_volume import scaled_wave
from tasks import PRINT_FINISHED_MESSAGE, Task

ALERT_DURATION_MS = 10_000


@dataclass(frozen=True)
class Notice:
    title: str
    message: str
    task_id: int | None = None


def play_notification_sound(root, sound: str = DEFAULT_SOUND, volume: int = DEFAULT_VOLUME):
    if volume == 0:
        return
    base = Path("/System/Library/Sounds")
    name = sound if sound in SOUND_LABELS else DEFAULT_SOUND
    path = base / f"{name}.aiff"
    if not path.is_file():
        path = base / f"{DEFAULT_SOUND}.aiff"
    if not path.is_file():
        if volume == DEFAULT_VOLUME:
            root.bell()
        return

    Thread(target=_play_sound_file, args=(path, volume), daemon=True).start()


def _play_sound_file(path: Path, volume: int):
    options = {
        "stdin": subprocess.DEVNULL, "stdout": subprocess.DEVNULL,
        "stderr": subprocess.DEVNULL, "timeout": 8,
    }
    try:
        if volume > DEFAULT_VOLUME:
            with TemporaryDirectory(prefix="bambu-alertas-sound-") as directory:
                pcm = Path(directory) / "notice.wav"
                try:
                    subprocess.run(
                        ["/usr/bin/afconvert", "-f", "WAVE", "-d", "LEI16", str(path), str(pcm)],
                        **options, check=True,
                    )
                    pcm.write_bytes(scaled_wave(pcm, volume))
                except (OSError, EOFError, wave.Error, subprocess.SubprocessError):
                    pass
                else:
                    subprocess.run(["/usr/bin/afplay", str(pcm)], **options, check=False)
                    return
        gain = min(volume, DEFAULT_VOLUME) / DEFAULT_VOLUME
        subprocess.run(["/usr/bin/afplay", "-v", f"{gain:.2f}", str(path)], **options, check=False)
    except (OSError, subprocess.SubprocessError):
        pass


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


def configure_popup(popup):
    popup.withdraw()
    if popup.tk.call("tk", "windowingsystem") == "aqua":
        try:
            popup.tk.call("::tk::unsupported::MacWindowStyle", "style", popup, "help", ("noActivates", "doesNotCycle"))
        except tk.TclError:
            popup.overrideredirect(True)
    else:
        popup.overrideredirect(True)
    popup.attributes("-topmost", True)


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
            play_notification_sound(self.root, self.sound, self.volume)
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
        play_notification_sound(self.root, self.sound, self.volume)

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
        configure_popup(popup)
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

    def apply_popup_size(self, popup):
        def scale(value):
            return max(1, round(value * self.size / DEFAULT_NOTICE_SIZE))

        left, edge = scale(5), scale(1)
        horizontal_padding = scale(13)
        self.outline.configure(padding=(left, edge, edge, edge))
        self.panel.configure(padding=(horizontal_padding, scale(10)))
        work_width = popup.winfo_screenwidth()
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
        x = max(0, self.root.winfo_screenwidth() - popup.winfo_reqwidth() - 20)
        popup.geometry(f"+{x}+48")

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
