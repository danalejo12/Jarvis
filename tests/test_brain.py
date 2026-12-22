from pathlib import Path

from app.memory.vault import ObsidianVault


def test_load_user_context_skips_secret_notes(tmp_path: Path) -> None:
    vault = ObsidianVault(tmp_path)
    vault.save_note('Usuario', 'Perfil', 'Nombre: Dani\nIntereses: IA')
    vault.save_note('Preferencias', 'Clave', 'token=abc12345')

    contexto = vault.load_user_context()

    assert 'Nombre: Dani' in contexto
    assert 'Intereses: IA' in contexto
    assert 'token=abc12345' not in contexto
    assert '### Usuario/Perfil' in contexto
    assert 'Preferencias/Clave' not in contexto
