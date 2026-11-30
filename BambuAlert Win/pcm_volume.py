import io
import wave
from pathlib import Path

from notification_sounds import DEFAULT_VOLUME


def scaled_wave(path: Path, volume: int) -> bytes:
    gain = volume / DEFAULT_VOLUME
    with wave.open(str(path), "rb") as sound:
        params = sound.getparams()
        samples = sound.readframes(params.nframes)
    width = params.sampwidth
    if width == 1:
        table = bytes(min(255, max(0, 128 + round((sample - 128) * gain))) for sample in range(256))
        samples = samples.translate(table)
    else:
        limit = 1 << (width * 8 - 1)
        scaled = bytearray(len(samples))
        for offset in range(0, len(samples), width):
            value = int.from_bytes(samples[offset:offset + width], "little", signed=True)
            adjusted = min(limit - 1, max(-limit, round(value * gain)))
            scaled[offset:offset + width] = adjusted.to_bytes(width, "little", signed=True)
        samples = scaled
    with io.BytesIO() as output:
        with wave.open(output, "wb") as sound:
            sound.setparams(params)
            sound.writeframes(samples)
        return output.getvalue()
