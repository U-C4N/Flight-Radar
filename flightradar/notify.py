"""Alert notifications: desktop toast, alert sound and optional ntfy push.

Optional platform modules (``desktop_notifier``, ``winsound``, ``requests``) are
imported lazily inside the backends so this module imports everywhere.
"""

from __future__ import annotations

import base64
import logging
import sys
import threading
import time
from dataclasses import dataclass
from typing import Any, Callable

log = logging.getLogger(__name__)

WAIT_S = 2.0           # notify() waits at most this long for threaded backends
NTFY_TIMEOUT_S = 5
USER_AGENT = "Flight-Radar/2.0"
_NTFY_PRIORITY = {"low": "low", "default": "default", "high": "high"}


@dataclass(frozen=True)
class Notification:
    title: str
    message: str
    priority: str = "default"     # "low" | "default" | "high"


def _header_text(text: str) -> str:
    """Make a header value sendable: ASCII as is, else RFC 2047 (ntfy decodes it)."""
    try:
        text.encode("ascii")
        return text
    except UnicodeEncodeError:
        encoded = base64.b64encode(text.encode("utf-8")).decode("ascii")
        return f"=?UTF-8?B?{encoded}?="


class Notifier:
    def __init__(self, *, desktop: bool = True, sound: bool = True, ntfy_topic: str | None = None,
                 ntfy_server: str = "https://ntfy.sh", bell: Callable[[], Any] | None = None,
                 app_name: str = "Flight-Radar", session: Any = None, platform: str | None = None):
        self.desktop = desktop
        self.sound = sound
        self.ntfy_topic = ntfy_topic or None
        self.ntfy_server = ntfy_server
        self.bell = bell
        self.app_name = app_name
        self.session = session
        self.platform = platform if platform is not None else sys.platform
        self.muted = False
        self._logged: set[str] = set()
        self._desktop_notifier: Any = None
        self._lock = threading.Lock()

    # -- public ---------------------------------------------------------------

    def notify(self, n: Notification) -> dict[str, bool]:
        """Run every enabled backend; return backend name -> success. Never raises."""
        if self.muted:
            return {}
        try:
            return self._notify(n)
        except Exception as exc:  # pragma: no cover - defensive
            self._log_once("notify", exc)
            return {}

    # -- internals ------------------------------------------------------------

    def _notify(self, n: Notification) -> dict[str, bool]:
        backends: list[tuple[str, Callable[[Notification], Any]]] = []
        if self.desktop:
            backends.append(("desktop", self._send_desktop))
        if self.sound:
            backends.append(("sound", self._play_sound))
        if self.ntfy_topic:
            backends.append(("ntfy", self._send_ntfy))

        results: dict[str, bool] = {}
        threads: list[tuple[str, threading.Thread, dict[str, bool]]] = []
        for name, fn in backends:
            if name == "sound" and self._sound_inline():
                # The bell callback (e.g. Textual's App.bell) belongs to the caller's thread.
                results[name] = self._run(name, fn, n)
                continue
            box: dict[str, bool] = {}
            t = threading.Thread(target=self._run_into, args=(name, fn, n, box),
                                 name=f"notify-{name}", daemon=True)
            t.start()
            threads.append((name, t, box))

        deadline = time.monotonic() + WAIT_S
        for name, t, box in threads:
            t.join(max(0.0, deadline - time.monotonic()))
            ok = box.get(name, False)
            if t.is_alive():
                self._log_once(name, TimeoutError(f"{name} backend did not finish in {WAIT_S} s"))
            results[name] = ok
        return {name: results[name] for name, _ in backends}

    def _sound_inline(self) -> bool:
        return not self._is_windows() and self.bell is not None

    def _run_into(self, name: str, fn: Callable[[Notification], Any], n: Notification,
                  box: dict[str, bool]) -> None:
        box[name] = self._run(name, fn, n)

    def _run(self, name: str, fn: Callable[[Notification], Any], n: Notification) -> bool:
        try:
            return bool(fn(n))
        except Exception as exc:
            self._log_once(name, exc)
            return False

    def _log_once(self, name: str, exc: BaseException) -> None:
        with self._lock:
            if name in self._logged:
                return
            self._logged.add(name)
        log.warning("notification backend %s failed: %s", name, exc)

    def _is_windows(self) -> bool:
        return self.platform.startswith("win")

    # -- backends -------------------------------------------------------------

    def _send_desktop(self, n: Notification) -> bool:
        from desktop_notifier import DesktopNotifierSync  # lazy: optional dependency

        if self._desktop_notifier is None:
            self._desktop_notifier = DesktopNotifierSync(app_name=self.app_name)
        # No sound argument: the sound backend plays the single alert sound.
        self._desktop_notifier.send(title=n.title, message=n.message)
        return True

    def _play_sound(self, n: Notification) -> bool:
        if self._is_windows():
            import winsound  # lazy: Windows only

            try:
                winsound.PlaySound("SystemExclamation", winsound.SND_ALIAS | winsound.SND_ASYNC)
            except Exception:
                winsound.MessageBeep(winsound.MB_ICONEXCLAMATION)
            return True
        if self.bell is not None:
            self.bell()
            return True
        sys.stdout.write("\a")
        sys.stdout.flush()
        return True

    def _send_ntfy(self, n: Notification) -> bool:
        session = self.session
        if session is None:
            import requests  # lazy

            session = requests
        url = f"{self.ntfy_server.rstrip('/')}/{self.ntfy_topic}"
        headers = {
            "Title": _header_text(n.title),
            "Priority": _NTFY_PRIORITY.get(n.priority, "default"),
            "Tags": "airplane",
            "User-Agent": USER_AGENT,
        }
        resp = session.post(url, data=n.message.encode("utf-8"), headers=headers,
                            timeout=NTFY_TIMEOUT_S)
        status = getattr(resp, "status_code", 200)
        if status >= 400:
            raise RuntimeError(f"ntfy answered HTTP {status}")
        return True
