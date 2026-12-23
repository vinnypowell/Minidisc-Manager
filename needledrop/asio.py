"""Minimal 64-bit ASIO capture host (ctypes), for PCM and DSD stereo input."""
import ctypes as C
import queue
import threading
import uuid
import winreg

PCM, DSD = 0, 1
_SET_IO_FORMAT = 0x23111961
_SUCCESS = 0x3F4847A0
# ASIO sample type -> bytes per sample (DSD types hold 8 samples per byte)
INT24, INT32, DSD_LSB, DSD_MSB = 17, 18, 32, 33


class _BufferInfo(C.Structure):
    _pack_ = 4
    _fields_ = [("isInput", C.c_long), ("channelNum", C.c_long), ("buffers", C.c_void_p * 2)]


class _ChannelInfo(C.Structure):
    _pack_ = 4
    _fields_ = [("channel", C.c_long), ("isInput", C.c_long), ("isActive", C.c_long),
                ("channelGroup", C.c_long), ("type", C.c_long), ("name", C.c_char * 32)]


class _IoFormat(C.Structure):
    _fields_ = [("formatType", C.c_long), ("future", C.c_char * 508)]


_SWITCH = C.CFUNCTYPE(None, C.c_long, C.c_long)
_RATE = C.CFUNCTYPE(None, C.c_double)
_MESSAGE = C.CFUNCTYPE(C.c_long, C.c_long, C.c_long, C.c_void_p, C.c_void_p)
_SWITCH_TIME = C.CFUNCTYPE(C.c_void_p, C.c_void_p, C.c_long, C.c_long)


class _Callbacks(C.Structure):
    _pack_ = 4
    _fields_ = [("bufferSwitch", _SWITCH), ("sampleRateDidChange", _RATE),
                ("asioMessage", _MESSAGE), ("bufferSwitchTimeInfo", _SWITCH_TIME)]


class AsioError(Exception):
    pass


def find_driver(match="Sony Turntable"):
    with winreg.OpenKey(winreg.HKEY_LOCAL_MACHINE, r"SOFTWARE\ASIO") as root:
        for i in range(winreg.QueryInfoKey(root)[0]):
            name = winreg.EnumKey(root, i)
            if match.lower() in name.lower():
                with winreg.OpenKey(root, name) as k:
                    return winreg.QueryValueEx(k, "CLSID")[0]
    raise AsioError("The Sony Turntable Driver is not installed.")


class Capture:
    """Open the driver, deliver (left_bytes, right_bytes, sample_type) to on_block.

    All driver calls happen on one private thread (ASIO drivers are COM
    apartment objects); on_block runs on a second worker thread.
    """

    def __init__(self, fmt, rate, on_block):
        self.fmt, self.rate, self.on_block = fmt, rate, on_block
        self.sample_type = None
        self.error = None
        self.reset_requested = False
        self._q = queue.Queue()
        self._stop = threading.Event()
        self._ready = threading.Event()
        self._driver = threading.Thread(target=self._run, daemon=True)
        self._worker = threading.Thread(target=self._drain, daemon=True)
        self._worker.start()
        self._driver.start()
        if not self._ready.wait(15):
            self.error = "The turntable driver did not respond."
        if self.error:
            self.close()
            raise AsioError(self.error)

    def close(self):
        self._stop.set()
        self._driver.join(10)
        self._q.put(None)
        if threading.current_thread() is not self._worker:
            self._worker.join(10)

    def _drain(self):
        while True:
            item = self._q.get()
            if item is None:
                return
            self.on_block(*item)

    def _run(self):
        ole32 = C.windll.ole32
        ole32.CoInitialize(None)
        obj = C.c_void_p()
        created = False
        try:
            clsid = (C.c_byte * 16).from_buffer_copy(uuid.UUID(find_driver()).bytes_le)
            hr = ole32.CoCreateInstance(C.byref(clsid), None, 1, C.byref(clsid), C.byref(obj))
            if hr:
                raise AsioError(f"Could not load the turntable driver (0x{hr & 0xffffffff:08x}).")
            vtbl = C.cast(C.cast(obj, C.POINTER(C.c_void_p))[0], C.POINTER(C.c_void_p))

            def call(index, restype, argtypes, *args):
                fn = C.WINFUNCTYPE(restype, C.c_void_p, *argtypes)(vtbl[index])
                return fn(obj, *args)

            def check(err, what):
                if err not in (0, _SUCCESS):
                    raise AsioError(f"{what} failed (ASIO {err}). Is the turntable on, "
                                    "and not in use by another program?")

            if not call(3, C.c_long, [C.c_void_p], None):
                msg = C.create_string_buffer(256)
                call(6, None, [C.c_char_p], msg)
                raise AsioError("Turntable not ready: " + msg.value.decode("mbcs", "replace"))

            # future(): switch between PCM and DSD before setting the rate
            io = _IoFormat(self.fmt)
            err = call(22, C.c_long, [C.c_long, C.c_void_p], _SET_IO_FORMAT, C.addressof(io))
            if self.fmt == DSD:
                check(err, "Switching to DSD")
            check(call(14, C.c_long, [C.c_double], float(self.rate)), "Setting the sample rate")

            mn, mx, pref, gran = (C.c_long() for _ in range(4))
            check(call(11, C.c_long, [C.c_void_p] * 4, C.byref(mn), C.byref(mx),
                       C.byref(pref), C.byref(gran)), "Reading the buffer size")
            frames = pref.value

            infos = (_BufferInfo * 2)(_BufferInfo(1, 0), _BufferInfo(1, 1))
            sizes = []

            def switch(index, _direct):
                blocks = [C.string_at(infos[c].buffers[index], sizes[c]) for c in (0, 1)]
                self._q.put((*blocks, self.sample_type))

            def message(selector, value, _m, _o):
                if selector == 1:           # selector supported?
                    return 1 if value in (2, 3) else 0
                if selector == 2:           # engine version
                    return 2
                if selector == 3:           # reset request
                    self.reset_requested = True
                    return 1
                return 0

            callbacks = _Callbacks(
                _SWITCH(switch), _RATE(lambda r: None), _MESSAGE(message),
                _SWITCH_TIME(lambda t, i, d: (switch(i, d), t)[1]))
            check(call(19, C.c_long, [C.c_void_p, C.c_long, C.c_long, C.c_void_p],
                       C.addressof(infos), 2, frames, C.addressof(callbacks)), "Creating buffers")
            created = True
            for c in (0, 1):
                ci = _ChannelInfo(c, 1)
                check(call(18, C.c_long, [C.c_void_p], C.addressof(ci)), "Reading channel info")
                self.sample_type = ci.type
                width = {INT24: 3, INT32: 4}.get(ci.type)
                if self.fmt == DSD:
                    if ci.type not in (DSD_LSB, DSD_MSB):
                        raise AsioError(f"Unexpected DSD sample type {ci.type}.")
                    sizes.append(frames // 8)
                elif width:
                    sizes.append(frames * width)
                else:
                    raise AsioError(f"Unsupported sample type {ci.type}.")
            check(call(7, C.c_long, []), "Starting capture")
            self._ready.set()
            msg = (C.c_byte * 48)()
            user32 = C.windll.user32
            while not self._stop.wait(0.02):
                while user32.PeekMessageW(C.byref(msg), None, 0, 0, 1):
                    user32.DispatchMessageW(C.byref(msg))
            call(8, C.c_long, [])
        except Exception as e:
            self.error = str(e)
        finally:
            if obj:
                if created:
                    call(20, C.c_long, [])
                call(2, C.c_ulong, [])
            ole32.CoUninitialize()
            self._ready.set()
