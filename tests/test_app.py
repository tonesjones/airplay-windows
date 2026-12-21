import json
import sys
import time
import tkinter as tk
from pathlib import Path

import pytest

from airmirror import icon
from airmirror.app import (
    ENCODERS,
    PROBE_RETRY_S,
    App,
    display_names,
    error_text,
    load_settings,
    tv_id,
)

FAKE = str(Path(__file__).with_name("fake_sender.py"))


def test_load_settings_defaults_and_bad_files(tmp_path):
    missing = load_settings(tmp_path / "none.json")
    assert missing["sound"] and missing["mute_pc"] and missing["keep_awake"]
    assert missing["encoder"] in ENCODERS

    broken = tmp_path / "broken.json"
    broken.write_text("{not json", "utf-8")
    assert load_settings(broken) == missing

    saved = tmp_path / "saved.json"
    saved.write_text(json.dumps({"quality": "Smooth", "unknown": 1}), "utf-8")
    loaded = load_settings(saved)
    assert loaded["quality"] == "Smooth" and "unknown" not in loaded

    bad = {
        "quality": [],
        "encoder": "turbo",
        "sound": "yes",
        "tv_ip": 5,
        "display": True,
        "recent_tvs": {},
    }
    saved.write_text(json.dumps(bad), "utf-8")
    assert load_settings(saved) == missing

    saved.write_text(json.dumps({"display": 1, "mute_pc": False}), "utf-8")
    loaded = load_settings(saved)
    assert loaded["display"] == 1 and loaded["mute_pc"] is False


def test_tv_id_prefers_device_id():
    assert tv_id({"device_id": "a", "name": "TV"}) == "a"
    assert tv_id({"name": "TV"}) == "TV"


def test_display_names_follow_where_each_screen_sits():
    main = {"index": 0, "x": 0, "y": 0, "width": 2048, "height": 1152, "primary": True}
    left = {"index": 1, "x": -1920, "y": 989, "width": 1920, "height": 1080}
    above = {"index": 2, "x": 0, "y": -1080, "width": 1920, "height": 1080}
    assert display_names([main, left, above]) == {0: "Main", 1: "Left", 2: "Above"}
    other_left = {**left, "index": 3, "y": -500}
    assert display_names([main, left, other_left]) == {0: "Main", 1: "Screen 2", 3: "Screen 4"}
    assert display_names([{**left, "primary": False}]) == {1: "Screen 2"}


def test_committed_icon_matches_the_drawing():
    assert icon.ICON_PATH.read_bytes() == icon.ico()


def test_error_text_never_shows_raw_kinds():
    assert error_text("wrong_code", "TV") == "That code didn't work. Press Start to get a new one."
    assert error_text("something_new", "") == "Couldn't mirror to the TV."


def pump(root, pred, timeout=5.0):
    end = time.monotonic() + timeout
    while time.monotonic() < end:
        root.update()
        if pred():
            return True
        time.sleep(0.02)
    return False


def enter_code(app, code):
    widgets = app.pin_dialog.winfo_children()
    next(w for w in widgets if w.winfo_class() == "Entry").insert(0, code)
    buttons = next(w for w in widgets if w.winfo_class() == "Frame").winfo_children()
    next(b for b in buttons if b.cget("text") == "Connect").invoke()


@pytest.fixture(scope="module")
def tk_root():
    # One Tk per process: a second Tk() in the same process can fail to find init.tcl.
    try:
        root = tk.Tk()
    except tk.TclError as exc:
        pytest.skip(f"no display: {exc}")
    root.withdraw()
    yield root
    root.destroy()


@pytest.fixture
def app(tk_root, tmp_path):
    app = App(
        tk.Toplevel(tk_root),
        argv=[sys.executable, FAKE],
        auto_refresh=False,
        settings_path=tmp_path / "settings.json",
    )
    app.events_seen = []
    app.on_streaming_started = lambda: app.events_seen.append("up")
    app.on_streaming_stopped = lambda: app.events_seen.append("down")
    yield app
    if not app.closing:
        app.close()


def test_gui_pairs_streams_and_stops(app):
    root = app.root
    assert pump(root, lambda: app.tv is not None)  # the only TV is picked automatically
    assert app.audio_capable
    assert json.loads(app.settings_path.read_text("utf-8"))["tv"] == "a"

    app._press_start()
    assert pump(root, lambda: app.pin_dialog is not None)
    enter_code(app, "1234")
    assert pump(root, lambda: app.streaming)
    assert app.events_seen == ["up"]
    assert app.active

    app._press_start()  # the bar reads "Stop mirroring" now
    assert pump(root, lambda: not app.active)
    assert app.events_seen == ["up", "down"]
    saved = json.loads(app.settings_path.read_text("utf-8"))
    assert saved["recent_tvs"] == [{"name": "TV", "ip": "10.0.0.5", "device_id": "a"}]


def test_gui_wrong_code_shows_friendly_error(app):
    root = app.root
    assert pump(root, lambda: app.tv is not None)
    app.start()
    assert pump(root, lambda: app.pin_dialog is not None)
    enter_code(app, "0000")
    assert pump(root, lambda: app._error_text is not None)
    assert "secret" not in app._error_text
    assert not app.active and not app.streaming


def test_setting_tiles_lock_while_mirroring(app):
    root = app.root
    assert pump(root, lambda: app.tv is not None)
    app.start()
    assert pump(root, lambda: app.active)
    enabled = {t.key: t.enabled for t in app._tiles()}
    assert enabled == {
        "sound": False,
        "mute_pc": True,
        "keep_awake": True,
        "quality": False,
        "encoder": False,
        "display": False,
    }


def test_gui_options_follow_settings(app):
    root = app.root
    assert pump(root, lambda: app.displays and app.audio_capable)
    app._set(quality="Weak Wi-Fi")
    app._set(encoder="none")
    app._set(sound=False)
    opts = app._options()
    assert opts == {
        "fps": 30,
        "bitrate_kbps": 3000,
        "latency_ms": 170,
        "hwaccel": "none",
        "display": 0,
        "audio": False,
    }
    saved = json.loads(app.settings_path.read_text("utf-8"))
    assert saved["quality"] == "Weak Wi-Fi" and saved["encoder"] == "none"


def test_gui_scans_a_remembered_tv_that_mdns_doesnt_list(tk_root, tmp_path, monkeypatch):
    settings = tmp_path / "settings.json"
    settings.write_text(
        json.dumps({"tv": "old", "tv_ip": "10.9.9.9", "tv_name": "Old TV"}), "utf-8"
    )
    scanned = []
    monkeypatch.setattr(
        "airmirror.app.probe.find_port", lambda ip, last=0: scanned.append(ip) or 4242
    )
    app = App(
        tk.Toplevel(tk_root),
        argv=[sys.executable, FAKE],
        auto_refresh=False,
        settings_path=settings,
    )
    app.on_streaming_started = app.on_streaming_stopped = lambda: None
    try:
        assert app.tv["name"] == "Old TV"  # shown before any mDNS reply
        assert pump(app.root, lambda: app.searched)
        assert app.tv["ip"] == "10.9.9.9"  # the fake's other TV doesn't replace it
        app.start()
        assert pump(app.root, lambda: app.pin_dialog is not None)
        assert scanned == ["10.9.9.9"]
        assert app.probed == ("10.9.9.9", 4242)
        assert app.target == "10.9.9.9"
    finally:
        app.close()


def test_gui_uses_a_typed_ip_and_learns_its_id_from_mdns(app, monkeypatch):
    scanned = []
    monkeypatch.setattr(
        "airmirror.app.probe.find_port", lambda ip, last=0: scanned.append(ip) or 4242
    )
    assert pump(app.root, lambda: app.searched)
    assert not app.use_tv_ip("my tv")
    assert app.use_tv_ip(" 10.9.9.9 ")
    assert app.tv == {"name": "10.9.9.9", "ip": "10.9.9.9"}
    assert pump(app.root, lambda: app.probed == ("10.9.9.9", 4242))
    assert scanned == ["10.9.9.9"]

    app.use_tv_ip("10.0.0.5")  # the address the fake lists as device "a"
    app._set_receivers(app.receivers)
    assert app.tv["device_id"] == "a"
    assert json.loads(app.settings_path.read_text("utf-8"))["tv"] == "a"


def test_gui_recovers_from_a_scan_that_raises(app, monkeypatch):
    def broken(ip, last=0):
        raise OSError("no route")

    monkeypatch.setattr("airmirror.app.probe.find_port", broken)
    assert pump(app.root, lambda: app.searched)
    app.use_tv_ip("10.9.9.9")
    app.start()
    assert pump(app.root, lambda: not app.probing and not app.active)
    assert not app.start_when_found
    assert any("scan of 10.9.9.9 failed: no route" in line for line in app.logs)

    monkeypatch.setattr("airmirror.app.probe.find_port", lambda ip, last=0: 4242)
    app.start()
    assert pump(app.root, lambda: app.pin_dialog is not None)  # a later Start scans again
    assert app.probed == ("10.9.9.9", 4242)


def test_menu_offers_tvs_that_worked_before(tk_root, tmp_path, monkeypatch):
    settings = tmp_path / "settings.json"
    recent = [
        {"name": "Old TV", "ip": "10.9.9.9", "device_id": "old"},
        {"name": "TV", "ip": "10.0.0.5", "device_id": "a"},
        "junk",
    ]
    settings.write_text(json.dumps({"recent_tvs": recent}), "utf-8")
    monkeypatch.setattr("airmirror.app.probe.find_port", lambda ip, last=0: 4242)
    app = App(
        tk.Toplevel(tk_root),
        argv=[sys.executable, FAKE],
        auto_refresh=False,
        settings_path=settings,
    )
    app.on_streaming_started = app.on_streaming_stopped = lambda: None
    try:
        assert len(app.settings["recent_tvs"]) == 2
        assert pump(app.root, lambda: app.searched)
        menu = app._tv_menu()
        items = [
            (menu.entrycget(i, "label"), menu.entrycget(i, "accelerator"))
            for i in range(menu.index("end") + 1)
            if menu.type(i) in ("command", "checkbutton")
        ]
        assert ("Worked before", "") in items
        assert sum(ip == "10.0.0.5" for _, ip in items) == 1  # listed once, by mDNS
        assert ("Old TV", "10.9.9.9") in items

        assert app.use_tv_ip("10.9.9.9")  # a typed IP keeps the name it had before
        assert app.tv["name"] == "Old TV"
        assert pump(app.root, lambda: app.probed == ("10.9.9.9", 4242))
    finally:
        app.close()


def test_gui_switches_screens_while_mirroring(app):
    root = app.root
    assert pump(root, lambda: app.tv is not None and len(app.displays) == 2)
    assert app._error_text is None  # a failed sound-device listing only goes to the log
    app.start()
    assert pump(root, lambda: app.pin_dialog is not None)
    enter_code(app, "1234")
    assert pump(root, lambda: app.streaming)
    assert next(t for t in app._tiles() if t.key == "display").enabled

    sent = []
    connect = app.sender.connect
    app.sender.connect = lambda target, port, opts: sent.append(opts) or connect(target, port, opts)
    app.choose_display(1)
    assert app.switching
    assert pump(root, lambda: app.pin_dialog is not None)  # the fake asks for a code every time
    enter_code(app, "1234")
    assert pump(root, lambda: app.streaming and not app.switching)
    assert sent[0]["display"] == 1
    assert app.events_seen == ["up", "up"]  # the PC stayed muted through the switch
    assert app._display_label() == "Left"


def test_locked_tile_explains_itself(app):
    root = app.root
    assert pump(root, lambda: app.tv is not None)
    app.start()
    assert pump(root, lambda: app.active)
    app._press_tile("quality", None)
    assert app.hint == "Stop mirroring to change Quality."
    assert app._status()[0] == app.hint


def test_quiet_controller_disclosure_and_visible_toggles(app):
    assert pump(app.root, lambda: app.audio_capable and app.displays)
    assert not app.details.winfo_ismapped()
    app.details_button.invoke()
    app.root.update()
    assert app.details.winfo_ismapped()
    assert app.details.winfo_rooty() + app.details.winfo_height() <= app.start_button.winfo_rooty()
    app.controls["sound"].invoke()
    assert not app.settings["sound"]
    assert not app._options()["audio"]
    app.controls["mute_pc"].invoke()
    assert not app.settings["mute_pc"]
    app.render()  # Sender updates must not collapse the user's settings.
    assert app.details.winfo_ismapped()
    app.details_button.invoke()
    app.root.update()
    assert not app.details.winfo_ismapped()


def test_quiet_controller_buttons_follow_session_state(app):
    assert pump(app.root, lambda: app.audio_capable and app.displays)
    app.start_button.invoke()
    assert pump(app.root, lambda: app.pin_dialog is not None)
    assert app.start_button.cget("text") == "Cancel"
    assert app.tv_button.cget("state") == "disabled"
    assert app.controls["quality"].cget("state") == "disabled"
    assert app.controls["audio"].cget("state") == "disabled"
    enter_code(app, "1234")
    assert pump(app.root, lambda: app.streaming)
    assert app.start_button.cget("text") == "Stop mirroring"
    assert app.controls["display"].cget("state") == "normal"
    assert app.controls["mute_pc"].cget("state") == "normal"
    app.start_button.invoke()
    assert pump(app.root, lambda: not app.active)
    assert app.start_button.cget("text") == "Start mirroring"
    assert app.controls["quality"].cget("state") == "normal"


class FakeSpeaker:
    muted = False

    def mute(self):
        FakeSpeaker.muted = True

    def restore(self):
        FakeSpeaker.muted = False


@pytest.fixture
def muting_app(app, monkeypatch):
    """The app with its real mute rules, but no real speakers or power requests."""
    FakeSpeaker.muted = False
    monkeypatch.setattr("airmirror.app.SpeakerMute", FakeSpeaker)
    monkeypatch.setattr("airmirror.app.keepawake.hold", lambda: None)
    monkeypatch.setattr("airmirror.app.keepawake.release", lambda: None)
    del app.on_streaming_started, app.on_streaming_stopped
    return app


def stream(app):
    assert pump(app.root, lambda: app.tv and app.displays and app.audio_capable)
    app.start()
    assert pump(app.root, lambda: app.pin_dialog is not None)
    enter_code(app, "1234")
    assert pump(app.root, lambda: app.streaming)


def test_label_names_the_screen_being_mirrored_when_the_saved_one_appears(app):
    assert pump(app.root, lambda: app.displays)
    both = app.displays
    app._set(display=1)
    app._set_displays(both[:1])  # the saved screen is asleep
    stream(app)
    assert app._display_label() == "Main"
    app._set_displays(both)
    assert app._display_label() == "Main"
    app.choose_display(1)
    assert app.switching and app._display_label() == "Left"


def test_pc_is_muted_only_while_the_tv_plays_its_sound(muting_app):
    app = muting_app
    stream(app)
    assert FakeSpeaker.muted
    streaming = {"device_ip": app.target, "device": "TV", "state": "streaming"}
    app._on_state({"streams": [{**streaming, "audio_error": "capture failed"}]})
    assert not FakeSpeaker.muted
    assert "isn't getting sound" in app._status()[0]
    assert "no sound" in app._stream_summary()
    app._on_state({"streams": [streaming]})
    assert FakeSpeaker.muted


def test_pc_keeps_its_sound_when_tv_sound_is_off(muting_app):
    muting_app._set(sound=False)
    stream(muting_app)
    assert not FakeSpeaker.muted


def test_refused_screen_switch_ends_cleanly(muting_app):
    app = muting_app
    stream(app)
    app.sender.connect = lambda *_: {"ok": False, "error_kind": "failed"}
    app.choose_display(1)
    assert pump(app.root, lambda: app._error_text is not None)
    assert not app.switching and not app.active and not FakeSpeaker.muted
    assert app.start_button.cget("text") == "Start mirroring"


def test_sender_crash_forgets_a_start_that_was_waiting_for_the_tv(app, monkeypatch):
    monkeypatch.setattr(app, "_probe", lambda: None)
    assert pump(app.root, lambda: app.searched)
    app.tv = {"name": "Old TV", "ip": "10.9.9.9", "device_id": "old"}
    app.start()
    assert app.start_when_found
    app.sender._proc.kill()
    assert pump(app.root, lambda: app.sender_dead)
    app._press_start()  # reads "Restart sender"
    assert pump(app.root, lambda: app.last_state != "starting")
    app._probed("10.9.9.9", 4242)
    assert not app.active


def test_start_scans_a_tv_picked_during_another_scan(app, monkeypatch):
    assert pump(app.root, lambda: app.searched)
    scanned = []
    monkeypatch.setattr(app, "_probe", lambda: scanned.append(app.tv["ip"]))
    app.tv = {"name": "New TV", "ip": "10.8.8.8"}
    app.start()
    app._probed("10.9.9.9", None)  # the older scan ends
    assert scanned == ["10.8.8.8", "10.8.8.8"]


def test_an_unexpected_error_is_logged_and_the_window_keeps_working(app):
    def boom():
        raise RuntimeError("surprise")

    app.events.put((app.generation, "call", boom))
    app.events.put((app.generation, "log", "later"))
    assert pump(app.root, lambda: "later" in app.logs)
    assert "RuntimeError: surprise" in app.logs
    app.root.after(0, boom)
    assert pump(app.root, lambda: list(app.logs).count("RuntimeError: surprise") == 2)


def test_idle_scans_back_off_and_start_from_the_last_port(app, monkeypatch):
    calls = []
    monkeypatch.setattr("airmirror.app.probe.find_port", lambda ip, last=0: calls.append(last))
    assert pump(app.root, lambda: app.searched)
    app.settings["tv_port"] = 41887
    app.settings["tv_ip"] = "10.9.9.9"
    app.tv = {"name": "Old TV", "ip": "10.9.9.9", "device_id": "old"}
    waits = []
    for _ in range(6):
        app._probe()
        assert pump(app.root, lambda: not app.probing)
        waits.append(app.probe_wait / PROBE_RETRY_S)
    assert calls == [41887] * 6
    assert waits == [2, 4, 8, 16, 20, 20]  # 20 x 15 s is the 5 minute cap


def test_quick_reconnects_keep_one_redraw_timer(app):
    stream(app)
    for _ in range(5):
        app._set_streaming(False)
        app._set_streaming(True)
    redraws = []
    render = app.render
    app.render = lambda: redraws.append(1) or render()
    pump(app.root, lambda: False, 2.5)
    assert len(redraws) == 2


def test_weak_wifi_asks_for_a_longer_buffer(app):
    app._set(quality="Weak Wi-Fi")
    assert app._options()["latency_ms"] == 170
    app._set(quality="60 fps")
    assert app._options()["fps"] == 60 and "latency_ms" not in app._options()
