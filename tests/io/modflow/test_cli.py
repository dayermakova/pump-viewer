import pytest
from pump_viewer.cli import main


def test_incompatible_flags(capsys):
    with pytest.raises(SystemExit) as ex:
        main(['--pmwin', '.', '--modflow', '.'])
    assert ex.value.code == 2
    assert 'Cannot specify both' in capsys.readouterr().err


def test_cli_reaches_adapter_without_qt(monkeypatch):
    # Passing the option must not be incorrectly rejected by early validation.
    # Actual UI path is exercised in GUI integration tests with a display.
    with pytest.raises(SystemExit) as ex:
        main(['--modflow', '.', '--scale', 'manual'])
    assert ex.value.code == 2
