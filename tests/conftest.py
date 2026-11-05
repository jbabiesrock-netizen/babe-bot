import pytest


@pytest.fixture(autouse=True)
def isolated_working_directory(tmp_path, monkeypatch):
    """Give every test a fresh cwd so default state/history files never leak."""
    monkeypatch.chdir(tmp_path)
