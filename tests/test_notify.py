import sys
import threading
import time
import types

import pytest

from flightradar.notify import Notification, Notifier


class FakeResponse:
    def __init__(self, status_code=200):
        self.status_code = status_code
        self.ok = status_code < 400


class FakeSession:
    def __init__(self, status_code=200, exc=None):
        self.calls = []
        self.status_code = status_code
        self.exc = exc

    def post(self, url, data=None, headers=None, timeout=None):
        self.calls.append({"url": url, "data": data, "headers": headers, "timeout": timeout})
        if self.exc:
            raise self.exc
        return FakeResponse(self.status_code)


def make_fake_winsound(calls, fail_play=False):
    mod = types.ModuleType("winsound")
    mod.SND_ALIAS = 0x10000
    mod.SND_ASYNC = 0x1
    mod.MB_ICONEXCLAMATION = 0x30

    def PlaySound(sound, flags):
        calls.append(("PlaySound", sound, flags))
        if fail_play:
            raise RuntimeError("no sound device")

    def MessageBeep(kind):
        calls.append(("MessageBeep", kind))

    mod.PlaySound = PlaySound
    mod.MessageBeep = MessageBeep
    return mod


def make_fake_desktop_notifier(sent, exc=None):
    mod = types.ModuleType("desktop_notifier")

    class DesktopNotifierSync:
        def __init__(self, app_name="Python", **kw):
            self.app_name = app_name

        def send(self, title, message, **kw):
            if exc:
                raise exc
            sent.append({"app_name": self.app_name, "title": title, "message": message, "kw": kw})
            return "id"

    mod.DesktopNotifierSync = DesktopNotifierSync
    return mod


N = Notification("Aircraft inside", "THY123 at 4.2 km", priority="high")


# --- desktop ---------------------------------------------------------------

def test_desktop_missing_package_reports_false(monkeypatch):
    monkeypatch.setitem(sys.modules, "desktop_notifier", None)  # import raises ImportError
    n = Notifier(desktop=True, sound=False)
    result = n.notify(N)
    assert result == {"desktop": False}


def test_desktop_failing_send_reports_false(monkeypatch):
    sent = []
    monkeypatch.setitem(sys.modules, "desktop_notifier",
                        make_fake_desktop_notifier(sent, exc=RuntimeError("dbus down")))
    n = Notifier(desktop=True, sound=False)
    assert n.notify(N) == {"desktop": False}


def test_desktop_success_sends_without_sound_from_other_thread(monkeypatch):
    sent = []
    threads = []
    fake = make_fake_desktop_notifier(sent)
    orig_send = fake.DesktopNotifierSync.send

    def send(self, title, message, **kw):
        threads.append(threading.current_thread())
        return orig_send(self, title, message, **kw)

    fake.DesktopNotifierSync.send = send
    monkeypatch.setitem(sys.modules, "desktop_notifier", fake)
    n = Notifier(desktop=True, sound=False, app_name="Flight-Radar")
    assert n.notify(N) == {"desktop": True}
    assert sent == [{"app_name": "Flight-Radar", "title": N.title, "message": N.message, "kw": {}}]
    assert threads[0] is not threading.current_thread()
    assert threads[0].daemon


# --- ntfy -------------------------------------------------------------------

def test_ntfy_posts_to_server_topic_with_headers():
    session = FakeSession()
    n = Notifier(desktop=False, sound=False, ntfy_topic="my-radar",
                 ntfy_server="https://ntfy.example.org/", session=session)
    assert n.notify(N) == {"ntfy": True}
    assert len(session.calls) == 1
    call = session.calls[0]
    assert call["url"] == "https://ntfy.example.org/my-radar"
    assert call["headers"]["Title"] == N.title
    assert call["headers"]["Priority"] == "high"
    assert call["headers"]["Tags"] == "airplane"
    body = call["data"]
    if isinstance(body, bytes):
        body = body.decode("utf-8")
    assert body == N.message
    assert call["timeout"] == 5


def test_ntfy_default_priority():
    session = FakeSession()
    n = Notifier(desktop=False, sound=False, ntfy_topic="t", session=session)
    n.notify(Notification("a", "b"))
    assert session.calls[0]["url"] == "https://ntfy.sh/t"
    assert session.calls[0]["headers"]["Priority"] == "default"


def test_ntfy_skipped_without_topic():
    session = FakeSession()
    n = Notifier(desktop=False, sound=False, ntfy_topic=None, session=session)
    assert n.notify(N) == {}
    assert session.calls == []


def test_ntfy_http_error_reports_false():
    session = FakeSession(status_code=500)
    n = Notifier(desktop=False, sound=False, ntfy_topic="t", session=session)
    assert n.notify(N) == {"ntfy": False}


def test_ntfy_exception_reports_false():
    session = FakeSession(exc=ConnectionError("offline"))
    n = Notifier(desktop=False, sound=False, ntfy_topic="t", session=session)
    assert n.notify(N) == {"ntfy": False}


def test_ntfy_non_ascii_title_does_not_fail():
    session = FakeSession()
    n = Notifier(desktop=False, sound=False, ntfy_topic="t", session=session)
    assert n.notify(Notification("Uçak yakında", "Kuzeydoğu, 4 km")) == {"ntfy": True}
    title = session.calls[0]["headers"]["Title"]
    title.encode("latin-1")  # header must be sendable


# --- sound ------------------------------------------------------------------

def test_sound_non_windows_uses_bell_callback(monkeypatch):
    rang = []
    monkeypatch.setitem(sys.modules, "winsound", None)
    n = Notifier(desktop=False, sound=True, bell=lambda: rang.append(1), platform="linux")
    assert n.notify(N) == {"sound": True}
    assert rang == [1]


def test_sound_non_windows_without_bell_writes_bel(monkeypatch, capsys):
    n = Notifier(desktop=False, sound=True, platform="darwin")
    assert n.notify(N) == {"sound": True}
    assert "\a" in capsys.readouterr().out


def test_sound_windows_uses_winsound(monkeypatch):
    calls = []
    fake = make_fake_winsound(calls)
    monkeypatch.setitem(sys.modules, "winsound", fake)
    rang = []
    n = Notifier(desktop=False, sound=True, bell=lambda: rang.append(1), platform="win32")
    assert n.notify(N) == {"sound": True}
    assert calls == [("PlaySound", "SystemExclamation", fake.SND_ALIAS | fake.SND_ASYNC)]
    assert rang == []


def test_sound_windows_falls_back_to_message_beep(monkeypatch):
    calls = []
    fake = make_fake_winsound(calls, fail_play=True)
    monkeypatch.setitem(sys.modules, "winsound", fake)
    n = Notifier(desktop=False, sound=True, platform="win32")
    assert n.notify(N) == {"sound": True}
    assert calls[-1] == ("MessageBeep", fake.MB_ICONEXCLAMATION)


def test_sound_bell_raising_reports_false():
    def bad_bell():
        raise RuntimeError("no terminal")

    n = Notifier(desktop=False, sound=True, bell=bad_bell, platform="linux")
    assert n.notify(N) == {"sound": False}


# --- muted / general --------------------------------------------------------

def test_muted_returns_empty_and_calls_nothing(monkeypatch):
    called = []
    monkeypatch.setitem(sys.modules, "desktop_notifier",
                        make_fake_desktop_notifier(called))
    session = FakeSession()
    n = Notifier(desktop=True, sound=True, ntfy_topic="t", session=session,
                 bell=lambda: called.append("bell"), platform="linux")
    n.muted = True
    assert n.notify(N) == {}
    time.sleep(0.05)
    assert called == []
    assert session.calls == []


def test_muted_default_false():
    assert Notifier(desktop=False, sound=False).muted is False


def test_backend_raising_is_caught(monkeypatch):
    n = Notifier(desktop=True, sound=True, ntfy_topic="t", session=FakeSession(), platform="linux")

    def boom(*a, **kw):
        raise ValueError("boom")

    monkeypatch.setattr(n, "_send_desktop", boom)
    monkeypatch.setattr(n, "_play_sound", boom)
    monkeypatch.setattr(n, "_send_ntfy", boom)
    assert n.notify(N) == {"desktop": False, "sound": False, "ntfy": False}


def test_notify_returns_within_two_seconds_when_backend_hangs(monkeypatch):
    release = threading.Event()

    def hang(*a, **kw):
        release.wait(10)
        return True

    rang = []
    n = Notifier(desktop=True, sound=True, bell=lambda: rang.append(1), platform="linux")
    monkeypatch.setattr(n, "_send_desktop", hang)
    try:
        start = time.monotonic()
        result = n.notify(N)
        elapsed = time.monotonic() - start
    finally:
        release.set()
    assert elapsed < 2.6
    assert result == {"desktop": False, "sound": True}
    assert rang == [1]


def test_notification_is_frozen():
    with pytest.raises(Exception):
        N.title = "x"
    assert Notification("a", "b").priority == "default"
