import logging
import subprocess

log = logging.getLogger(__name__)


class SystemdControl:
    """Runs systemctl. Commands are argument lists, never shell strings."""

    def __init__(self, prefix=(), timeout: float = 15.0):
        self._prefix = list(prefix)  # e.g. ["sudo", "-n"]
        self._timeout = timeout

    def _run(self, *args: str):
        command = [*self._prefix, *args]
        try:
            done = subprocess.run(
                command, capture_output=True, text=True, timeout=self._timeout, check=False
            )
        except FileNotFoundError:
            return 127, f"{command[0]} not found"
        except subprocess.TimeoutExpired:
            return 124, "command timed out"
        return done.returncode, (done.stdout or done.stderr).strip()

    def is_active(self, unit: str) -> str:
        # 'inactive' and 'failed' come with a non-zero exit code but a useful word.
        _, output = self._run("systemctl", "is-active", unit)
        return output.splitlines()[0] if output else "unknown"

    def restart(self, unit: str):
        return self._outcome(self._run("systemctl", "restart", unit), "restarted")

    def power_off(self):
        return self._outcome(self._run("systemctl", "poweroff"), "powering off")

    def reboot(self):
        return self._outcome(self._run("systemctl", "reboot"), "rebooting")

    @staticmethod
    def _outcome(result, success_text: str):
        code, output = result
        if code == 0:
            return True, success_text
        return False, output or f"failed (exit code {code})"


class DryRunControl:
    """Logs instead of acting, so you can try the whole system on a laptop."""

    def is_active(self, unit: str) -> str:
        return "active (dry run)"

    def restart(self, unit: str):
        log.warning("[dry run] would restart %s", unit)
        return True, "dry run: restart skipped"

    def power_off(self):
        log.warning("[dry run] would power off")
        return True, "dry run: power off skipped"

    def reboot(self):
        log.warning("[dry run] would reboot")
        return True, "dry run: reboot skipped"