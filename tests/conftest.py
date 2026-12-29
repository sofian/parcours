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


@pytest.fixture(autouse=True)
def _no_real_sync_log(monkeypatch, tmp_path_factory):
    """`parco sync --non-interactive` logs outside the data repo: keep that
    out of the user's real state directory."""
    log_path = tmp_path_factory.mktemp("state") / "parco" / "sync.log"
    monkeypatch.setattr("parcours.cli.main._sync_log_path", lambda: log_path)


@pytest.fixture(autouse=True)
def _no_network_exchange_rates(monkeypatch):
    """No test may download the real ECB file: a test that needs rates
    passes its own `fetch` or patches this back in."""
    def _refuse():
        raise AssertionError("tests must not download exchange rates")

    monkeypatch.setattr("parcours.core.rates.fetch_ecb_history", _refuse)
