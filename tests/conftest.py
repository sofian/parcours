import pytest


@pytest.fixture(autouse=True)
def _no_shell_completion_setup(monkeypatch):
    """No test may touch the real shell config: `parco init`'s completion
    offer is skipped (no shell detected) unless a test opts back in, and
    the installer itself refuses to run."""
    monkeypatch.setattr("parcours.cli.main.detect_shell", lambda: None)

    def _refuse(shell):
        raise AssertionError("tests must not install shell completion")

    monkeypatch.setattr("parcours.cli.main.install_completion", _refuse)
