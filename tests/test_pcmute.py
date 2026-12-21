import sys

import pytest

if sys.platform != "win32":
    pytest.skip("Core Audio is Windows only", allow_module_level=True)

from airmirror import pcmute


@pytest.fixture
def original_mute():
    try:
        state = pcmute.get_mute()
    except OSError as exc:
        pytest.skip(f"no default audio endpoint: {exc}")
    yield state
    pcmute.set_mute(state)


def test_mute_then_restore_puts_back_previous_state(original_mute):
    speakers = pcmute.SpeakerMute()
    speakers.mute()
    assert pcmute.get_mute() is True
    speakers.restore()
    assert pcmute.get_mute() is original_mute


def test_restore_without_mute_changes_nothing(original_mute):
    pcmute.SpeakerMute().restore()
    assert pcmute.get_mute() is original_mute


def test_restore_targets_the_device_that_was_muted(original_mute, monkeypatch):
    speakers = pcmute.SpeakerMute()
    speakers.mute()
    muted_id = speakers._muted[0]
    restored = []
    real = pcmute.set_mute
    monkeypatch.setattr(
        pcmute,
        "set_mute",
        lambda on, device_id=None: restored.append(device_id) or real(on, device_id),
    )
    speakers.restore()
    assert muted_id and restored == [muted_id]
    assert pcmute.get_mute() is original_mute
