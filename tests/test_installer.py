import importlib.util
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
spec = importlib.util.spec_from_file_location('bibble_setup', ROOT / 'installer' / 'bibble_setup.py')
setup = importlib.util.module_from_spec(spec)
spec.loader.exec_module(setup)


def test_codex_block_is_added_once_and_replaced_in_place():
    block = setup.codex_block(Path('C:/X/win-fast'))
    assert 'command = "C:/X/win-fast/.venv/Scripts/win-fast.exe"' in block
    first = setup.merge_codex('model = "a"\n\n[mcp_servers.other]\ncommand = "o"\n', block)
    assert first.count('[mcp_servers.win-fast]') == 1 and '[mcp_servers.other]' in first
    second = setup.merge_codex(first.replace('C:/X', 'D:/old'), setup.codex_block(Path('C:/Y/win-fast')))
    assert second.count('[mcp_servers.win-fast]') == 1 and 'C:/Y/win-fast' in second and 'D:/old' not in second
    assert second.index('[mcp_servers.other]') < second.index('[mcp_servers.win-fast]')


def test_prompts_fill_in_the_server_path(tmp_path, monkeypatch):
    monkeypatch.setattr(setup, 'bundle_dir', lambda: ROOT / 'installer')
    out = setup.prompts(tmp_path)
    text = out.read_text(encoding='utf-8')
    assert '{SERVER' not in text and str(setup.server_exe(tmp_path)) in text
    assert setup.server_exe(tmp_path).as_posix() in text
