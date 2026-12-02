import pytest

from win_fast import actions, cursor


@pytest.fixture(autouse=True)
def no_real_input(request, monkeypatch):
    if request.node.get_closest_marker('desktop'):
        return

    def blocked(*args, **kwargs):
        raise AssertionError('a test tried to send real mouse or keyboard input')

    monkeypatch.setattr(actions, '_send', blocked)
    monkeypatch.setattr(actions, 'mover', lambda: blocked)
    monkeypatch.setattr(actions, 'set_pointer', lambda pos: None)
    monkeypatch.setattr(cursor, 'mark', lambda *args, **kwargs: None)
    monkeypatch.setattr(actions, 'wait_new_window', lambda timeout=2.5: 0)
