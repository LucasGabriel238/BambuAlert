import os
import wave
import winreg
import winsound
from pathlib import Path
from threading import Thread

from notification_sounds import DEFAULT_SOUND, DEFAULT_VOLUME
from pcm_volume import scaled_wave


FALLBACK_FILES = {
    DEFAULT_SOUND: "Windows Notify System Generic.wav",
    "Notification.IM": "Windows Notify Messaging.wav",
    "Notification.Reminder": "Windows Notify Calendar.wav",
}


def _sound_files(sound: str) -> tuple[Path, ...]:
    sound = sound if sound in FALLBACK_FILES else DEFAULT_SOUND
    media = Path(os.environ.get("SystemRoot", r"C:\Windows")) / "Media"
    fallback = media / FALLBACK_FILES[sound]
    try:
        key = fr"AppEvents\Schemes\Apps\.Default\{sound}\.Current"
        with winreg.OpenKey(winreg.HKEY_CURRENT_USER, key) as settings:
            filename, _ = winreg.QueryValueEx(settings, "")
    except OSError:
        return (fallback, media / "notify.wav")
    if filename == "":
        return ()
    if isinstance(filename, str):
        configured = Path(os.path.expandvars(filename.strip('"')))
        return (configured, fallback, media / "notify.wav")
    return (fallback, media / "notify.wav")


def _play(sound: str, volume: int):
    for path in _sound_files(sound):
        try:
            if volume == DEFAULT_VOLUME:
                winsound.PlaySound(str(path), winsound.SND_FILENAME | winsound.SND_NODEFAULT)
            else:
                data = scaled_wave(path, volume)
                winsound.PlaySound(data, winsound.SND_MEMORY | winsound.SND_NODEFAULT)
            return
        except (OSError, EOFError, wave.Error, RuntimeError):
            continue


def play_notification_sound(sound: str = DEFAULT_SOUND, volume: int = DEFAULT_VOLUME):
    if volume > 0:
        Thread(target=_play, args=(sound, volume), daemon=True).start()
