from win_fast import codex_chat, dot


def test_codex_chat_falls_back_to_the_codex_app(tmp_path, monkeypatch):
    old = tmp_path / 'OpenAI' / 'Codex' / 'bin' / 'old' / 'codex.exe'
    new = tmp_path / 'OpenAI' / 'Codex' / 'bin' / 'new' / 'codex.exe'
    for exe, stamp in ((old, 1_000_000), (new, 2_000_000)):
        exe.parent.mkdir(parents=True)
        exe.write_text('')
        import os
        os.utime(exe, (stamp, stamp))
    monkeypatch.setenv('LOCALAPPDATA', str(tmp_path))
    monkeypatch.setattr(codex_chat.shutil, 'which', lambda name: None)
    assert codex_chat.executable() == str(new)
    assert codex_chat.available()


def test_bibble_picks_codex_when_claude_is_missing(tmp_path, monkeypatch):
    monkeypatch.setattr(dot, 'HOME', tmp_path)
    monkeypatch.setattr(dot, 'has_claude', lambda: False)
    monkeypatch.setattr(dot, 'codex_available', lambda: True)
    assert dot.selected_provider() == 'Codex'
    monkeypatch.setattr(dot, 'has_claude', lambda: True)
    assert dot.selected_provider() == 'Claude'
    (tmp_path / 'provider.txt').write_text('Codex', encoding='utf-8')
    assert dot.selected_provider() == 'Codex'
