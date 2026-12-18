"""Settings: .env rules, defaults, and the guest token."""

import os
import stat

from apprentice.config import guest_token, load_settings, read_env_file


def _settings(tmp_path, **env):
    merged = {
        "APPRENTICE_VAR": str(tmp_path / "var"),
        "APPRENTICE_SKILLS": str(tmp_path / "skills"),
        "APPRENTICE_LLM": "off",
        "XAI_API_KEY": "",
    }
    merged.update(env)
    return load_settings(root=tmp_path, environ=merged)


def test_env_file_quotes_comments_and_export(tmp_path):
    (tmp_path / ".env").write_text(
        "\n".join([
            "# APPRENTICE_PORT=1",
            "export APPRENTICE_PORT=9999",
            'XAI_MODEL="grok-4.7"',
            "XAI_BASE_URL='https://api.x.ai/v1'",
            'APPRENTICE_ALLOW_NETS=10.0.0.5/24 # keep',
            'BROKEN="nope\'',
            "",
        ]),
        encoding="utf-8",
    )
    found = read_env_file(tmp_path / ".env")
    assert "APPRENTICE_PORT" not in found
    assert found["XAI_MODEL"] == "grok-4.7"
    assert found["XAI_BASE_URL"] == "https://api.x.ai/v1"
    assert found["APPRENTICE_ALLOW_NETS"] == "10.0.0.5/24 # keep"
    assert found["BROKEN"] == "\"nope'"


def test_environment_wins_and_empty_values_use_defaults(tmp_path):
    (tmp_path / ".env").write_text(
        'APPRENTICE_PORT="1111"\nXAI_TIMEOUT="12"\nAPPRENTICE_LLM="on"\nXAI_API_KEY="secret"\n',
        encoding="utf-8",
    )
    won = _settings(tmp_path, APPRENTICE_PORT="2222", XAI_API_KEY="secret", APPRENTICE_LLM="auto")
    assert won.port == 2222

    empty = _settings(
        tmp_path,
        APPRENTICE_PORT="",
        XAI_TIMEOUT="",
        APPRENTICE_LLM="",
        XAI_API_KEY="secret",
    )
    assert empty.port == 8765
    assert empty.xai_timeout == 45
    assert empty.llm == "auto"
    assert empty.model_enabled is True


def test_llm_off_disables_the_model_even_with_a_key(tmp_path):
    settings = _settings(tmp_path, XAI_API_KEY="secret", APPRENTICE_LLM="OFF")
    assert settings.llm == "off"
    assert settings.model_enabled is False
    quiet = _settings(tmp_path, XAI_API_KEY="", APPRENTICE_LLM="auto")
    assert quiet.model_enabled is False


def test_paths_are_created_and_the_guest_copy_is_the_repo_folder(tmp_path):
    settings = _settings(tmp_path)
    assert settings.var.is_dir()
    assert settings.blobs.is_dir()
    assert settings.skills.is_dir()
    assert settings.database == settings.var / "apprentice.sqlite"
    assert settings.guest_dir == tmp_path / "guest"
    assert settings.guest_root == "C:\\apprentice"
    assert not (settings.var / "guest_token").exists()


def test_token_is_stable_and_mode_600(tmp_path):
    settings = _settings(tmp_path)
    first = guest_token(settings)
    second = guest_token(settings)
    assert first == second
    assert len(first) == 40
    assert all(char in "0123456789abcdef" for char in first)
    mode = stat.S_IMODE((settings.var / "guest_token").stat().st_mode)
    if os.name == "posix":
        assert mode == 0o600
    else:
        # Windows only keeps a read-only bit. 0o600 was requested; the file stays writable.
        assert mode & stat.S_IWUSR
