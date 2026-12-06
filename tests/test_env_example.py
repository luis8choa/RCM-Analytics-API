"""Keeps .env.example in sync with app.config.Settings.

pydantic-settings rejects unknown keys in .env, so a stale example would crash
the app for anyone following the README.
"""

from pathlib import Path

from app.config import Settings

ENV_EXAMPLE = Path(__file__).resolve().parent.parent / ".env.example"


def _keys():
    keys = set()
    for line in ENV_EXAMPLE.read_text().splitlines():
        line = line.strip()
        if line and not line.startswith("#") and "=" in line:
            keys.add(line.split("=", 1)[0].strip().lower())
    return keys


def test_env_example_exists():
    assert ENV_EXAMPLE.is_file()


def test_env_example_has_no_unknown_keys():
    assert _keys() <= set(Settings.model_fields)


def test_env_example_covers_every_required_setting():
    required = {n for n, f in Settings.model_fields.items() if f.is_required()}
    assert required <= _keys()


def test_env_example_loads_as_settings(monkeypatch):
    for name in Settings.model_fields:
        monkeypatch.delenv(name.upper(), raising=False)
    settings = Settings(_env_file=ENV_EXAMPLE)
    assert settings.postgres_db == "rcm_analytics"
    assert settings.seed_admin_email in (None, "")  # empty by default
