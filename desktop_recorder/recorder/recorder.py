from datetime import datetime, timezone
from time import perf_counter

from recorder.models import RECORDING_VERSION
from recorder.normalizer import normalize_events


class DesktopRecorder:
    def __init__(self, screen_provider=None, now_provider=None, stop_callback=None, stop_hotkey="f8"):
        self.screen_provider = screen_provider or _default_screen_provider
        self.now_provider = now_provider or _default_now_provider
        self.stop_callback = stop_callback
        self.stop_hotkey = stop_hotkey
        self.raw_events = []
        self.is_recording = False
        self._keyboard_listener = None
        self._mouse_listener = None
        self._start_time = None

    def start(self):
        if self.is_recording:
            return

        from pynput import keyboard, mouse

        self.clear()
        self._start_time = perf_counter()
        self._mouse_listener = mouse.Listener(
            on_click=self._on_click,
            on_scroll=self._on_scroll,
            on_move=self._on_move,
        )
        self._keyboard_listener = keyboard.Listener(
            on_press=self._on_key_press,
            on_release=self._on_key_release,
        )
        self._mouse_listener.start()
        self._keyboard_listener.start()
        self.is_recording = True

    def stop(self):
        if not self.is_recording:
            return

        if self._mouse_listener is not None:
            self._mouse_listener.stop()
            self._mouse_listener = None
        if self._keyboard_listener is not None:
            self._keyboard_listener.stop()
            self._keyboard_listener = None
        self.is_recording = False

    def clear(self):
        self.raw_events = []

    def build_recording(self):
        width, height = self.screen_provider()
        return {
            "version": RECORDING_VERSION,
            "created_at": self.now_provider().isoformat(),
            "screen": {"width": width, "height": height},
            "actions": normalize_events(self.raw_events),
        }

    def _elapsed(self):
        if self._start_time is None:
            return 0.0
        return round(perf_counter() - self._start_time, 4)

    def _on_click(self, x, y, button, pressed):
        button_name = getattr(button, "name", str(button))
        self.raw_events.append(
            {
                "kind": "mouse_down" if pressed else "mouse_up",
                "time": self._elapsed(),
                "x": x,
                "y": y,
                "button": button_name,
            }
        )

    def _on_scroll(self, x, y, dx, dy):
        self.raw_events.append(
            {
                "kind": "scroll",
                "time": self._elapsed(),
                "x": x,
                "y": y,
                "dx": dx,
                "dy": dy,
            }
        )

    def _on_move(self, x, y):
        self.raw_events.append(
            {
                "kind": "mouse_move",
                "time": self._elapsed(),
                "x": x,
                "y": y,
            }
        )

    def _on_key_press(self, key):
        key_data = _extract_key_data(key)
        if key_data["key"] == self.stop_hotkey:
            if self.stop_callback is not None:
                self.stop_callback()
            return
        key_data["kind"] = "key_down"
        key_data["time"] = self._elapsed()
        self.raw_events.append(key_data)

    def _on_key_release(self, key):
        key_data = _extract_key_data(key)
        key_data["kind"] = "key_up"
        key_data["time"] = self._elapsed()
        self.raw_events.append(key_data)


def _extract_key_data(key):
    char = getattr(key, "char", None)
    name = getattr(key, "name", None)
    if name is None:
        name = str(key)
    if name.startswith("Key."):
        name = name.split(".", 1)[1]
    return {"key": str(name).lower(), "char": char}


def _default_screen_provider():
    import tkinter as tk

    root = tk.Tk()
    root.withdraw()
    width = root.winfo_screenwidth()
    height = root.winfo_screenheight()
    root.destroy()
    return width, height


def _default_now_provider():
    return datetime.now().astimezone() if datetime.now().tzinfo else datetime.now(timezone.utc).astimezone()
