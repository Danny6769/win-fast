import array

import pytest

from win_fast import voice


def test_join_text_adds_spaces_only_where_needed():
    assert voice.join_text('', 'Hallo Welt', '') == ('Hallo Welt', 10)
    assert voice.join_text('Öffne', 'den Rechner', '') == ('Öffne den Rechner', 17)
    assert voice.join_text('Öffne ', 'den Rechner', '') == ('Öffne den Rechner', 17)
    assert voice.join_text('Bitte', 'jetzt', 'ok') == ('Bitte jetzt ok', 11)
    assert voice.join_text('Bitte', 'jetzt', '.') == ('Bitte jetzt.', 11)
    assert voice.join_text('abc', '', 'def') == ('abcdef', 3)


def test_level_is_zero_for_silence_and_grows_with_volume():
    quiet = array.array('h', [0] * 1600).tobytes()
    loud = array.array('h', [12000, -12000] * 800).tobytes()
    assert voice.level(b'') == 0.0 and voice.level(quiet) == 0.0
    assert voice.level(loud) == pytest.approx(12000 / 32768, rel=0.01)


def test_short_or_silent_audio_is_rejected_before_loading_the_model():
    t = voice.Transcriber()
    t._load = lambda: (_ for _ in ()).throw(AssertionError('model must not load'))
    assert t.transcribe(array.array('h', [9000] * 1000).tobytes()) == ''
    with pytest.raises(OSError, match='kein Ton'):
        t.transcribe(array.array('h', [0] * 16000).tobytes())
    with pytest.raises(OSError, match='kein Ton'):
        t.transcribe(array.array('h', [3, -3] * 8000).tobytes())


def test_transcribe_passes_language_and_normalizes_spaces(monkeypatch):
    calls = []

    class Model:
        def recognize(self, samples, sample_rate, **kw):
            calls.append((len(samples), sample_rate, kw))
            return ' Öffne  den\nRechner '

    t = voice.Transcriber()
    t._load = lambda: Model()
    monkeypatch.setattr(voice, 'LANGUAGE', 'de')
    pcm = array.array('h', [4000, -4000] * 8000).tobytes()
    assert t.transcribe(pcm) == 'Öffne den Rechner'
    assert calls == [(16000, 16000, {'language': 'de'})]
    monkeypatch.setattr(voice, 'LANGUAGE', 'auto')
    t.transcribe(pcm)
    assert calls[-1][2] == {}
