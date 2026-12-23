"""Turntables other than the Sony (EXPERIMENTAL): an ordinary Windows recording input, through WASAPI.

Capture has the same shape as asio.Capture, so the recorder does not care which one it has.
Only real inputs are listed: "Stereo Mix" and its like record whatever the PC is playing, which
is not what a record recorder is for."""
import ctypes
import logging
import queue
import re
import threading

import numpy as np

import asio

SONY = "sony"                                     # the settings value for the PS-HX500's own driver
RATES = (44100, 48000, 88200, 96000, 176400, 192000)
HOST = "Windows WASAPI"
NOT_A_TURNTABLE = re.compile(
    r"stereo ?mix|what u hear|what you hear|wave ?out|loopback|voicemeeter|vb-audio|virtual|\bcable\b|"
    r"stereomix|mixage st|mezcla est|missaggio stereo|mixagem", re.I)


def sony_installed():
    try:
        asio.find_driver()
        return True
    except (asio.AsioError, OSError):
        return False


def _devices(host=HOST):
    """[(index, name, info)] of the recording inputs that could be a turntable."""
    import sounddevice as sd
    ctypes.windll.ole32.CoInitialize(None)              # WASAPI needs it on whichever thread asks
    apis = sd.query_hostapis()
    return [(i, d["name"], d) for i, d in enumerate(sd.query_devices())
            if d["max_input_channels"] > 0 and apis[d["hostapi"]]["name"] == host
            and not NOT_A_TURNTABLE.search(d["name"])]


def refresh():
    """PortAudio reads the device list once; read it again. Never while a capture is open."""
    import sounddevice as sd
    sd._terminate()
    sd._initialize()


def inputs():
    try:
        return [name for _, name, _ in _devices()]
    except Exception:
        logging.exception("listing the recording inputs")
        return []


def _settings(exclusive):
    import sounddevice as sd
    if exclusive:
        return sd.WasapiSettings(exclusive=True)          # straight from the device, no Windows processing
    return sd.WasapiSettings(auto_convert=True)


def _open_as(index, info, rate, host, **extra):
    """(dtype, exclusive) that the device will open at this rate, or None."""
    import sounddevice as sd
    channels = min(2, info["max_input_channels"])
    ways = [(True, t) for t in ("int24", "int32", "int16")] if host == HOST else []
    if host != HOST or rate == int(info["default_samplerate"]):
        ways += [(False, t) for t in ("int24", "int16")]
    for exclusive, dtype in ways:
        try:
            sd.check_input_settings(device=index, channels=channels, dtype=dtype, samplerate=rate,
                                    extra_settings=_settings(exclusive) if host == HOST else None)
            return dtype, exclusive
        except Exception:
            pass
    return None


def rates(name, host=HOST):
    for index, found, info in _devices(host):
        if found == name:
            return [r for r in RATES if _open_as(index, info, r, host)]
    return []


class Capture:
    """Deliver (left_bytes, right_bytes, sample_type) to on_block, from the input called name."""

    def __init__(self, name, rate, on_block, host=HOST):
        import sounddevice as sd
        self.on_block, self.reset_requested = on_block, False
        match = [(i, d) for i, n, d in _devices(host) if n == name]
        if not match:
            raise asio.AsioError(f"The turntable input “{name}” is not connected.")
        index, info = match[0]
        way = _open_as(index, info, rate, host)
        if not way:
            raise asio.AsioError(f"“{name}” cannot record at {rate / 1000:g} kHz. Choose another quality.")
        self.dtype, exclusive = way
        self.channels = min(2, info["max_input_channels"])
        self._q = queue.Queue()
        self._worker = threading.Thread(target=self._drain, daemon=True)
        self._worker.start()
        try:
            self.stream = sd.RawInputStream(
                device=index, channels=self.channels, dtype=self.dtype, samplerate=rate,
                blocksize=rate // 20, latency="high", callback=self._take,
                extra_settings=_settings(exclusive) if host == HOST else None)
            self.stream.start()
        except Exception as e:
            self._q.put(None)
            raise asio.AsioError(f"Could not open “{name}”: {e}")
        logging.info("capture (experimental): %s, %d Hz, %s, %d channel(s), %s",
                     name, rate, self.dtype, self.channels, "exclusive" if exclusive else "shared")

    def _take(self, data, frames, when, status):
        if status:
            logging.info("capture: %s", status)
        self._q.put(bytes(data))

    def _drain(self):
        while True:
            data = self._q.get()
            if data is None:
                return
            self.on_block(*split(data, self.dtype, self.channels))

    def close(self):
        stream, self.stream = getattr(self, "stream", None), None
        if stream:
            try:
                stream.stop()
                stream.close()
            except Exception:
                logging.exception("closing the input")
        self._q.put(None)
        if threading.current_thread() is not self._worker:
            self._worker.join(10)


def split(data, dtype, channels):
    """Interleaved driver bytes -> (left, right, sample_type). 16-bit is widened to 24; a mono
    input goes to both sides."""
    width = {"int16": 2, "int24": 3, "int32": 4}[dtype]
    a = np.frombuffer(data, np.uint8).reshape(-1, channels, width)
    if width == 2:
        a = np.concatenate([np.zeros(a.shape[:2] + (1,), np.uint8), a], axis=2)
    left, right = a[:, 0].tobytes(), a[:, channels - 1].tobytes()
    return left, right, asio.INT32 if width == 4 else asio.INT24
