from types import SimpleNamespace

from rov_gcs.admin import control as control_module
from rov_gcs.admin.control import SystemdControl


def fake_run(calls, returncode=0, stdout="", stderr=""):
    def run(command, **kwargs):
        calls.append((command, kwargs))
        return SimpleNamespace(returncode=returncode, stdout=stdout, stderr=stderr)

    return run


def test_is_active_uses_an_argument_list_and_no_shell(monkeypatch):
    calls = []
    monkeypatch.setattr(control_module.subprocess, "run", fake_run(calls, 0, "active\n"))
    assert SystemdControl().is_active("mavproxy.service") == "active"
    command, kwargs = calls[0]
    assert command == ["systemctl", "is-active", "mavproxy.service"]
    assert not kwargs.get("shell")


def test_inactive_service_reports_its_state_despite_nonzero_exit(monkeypatch):
    monkeypatch.setattr(control_module.subprocess, "run", fake_run([], 3, "inactive\n"))
    assert SystemdControl().is_active("x.service") == "inactive"


def test_restart_failure_is_reported(monkeypatch):
    monkeypatch.setattr(control_module.subprocess, "run", fake_run([], 5, "", "Unit not found.\n"))
    ok, message = SystemdControl().restart("x.service")
    assert ok is False
    assert "Unit not found" in message


def test_prefix_is_prepended(monkeypatch):
    calls = []
    monkeypatch.setattr(control_module.subprocess, "run", fake_run(calls))
    SystemdControl(prefix=["sudo", "-n"]).power_off()
    assert calls[0][0] == ["sudo", "-n", "systemctl", "poweroff"]


def test_missing_systemctl_does_not_crash(monkeypatch):
    def boom(*args, **kwargs):
        raise FileNotFoundError

    monkeypatch.setattr(control_module.subprocess, "run", boom)
    ok, _ = SystemdControl().restart("x.service")
    assert ok is False