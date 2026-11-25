import logging
import re
import threading
from pathlib import Path

import yaml

from rov_gcs.core.events import ProfileChanged
from rov_gcs.input.mapping import Profile, load_profile

log = logging.getLogger(__name__)

_SAFE_NAME = re.compile(r"[\w\-]+")


class ProfileManager:
    """Loads, selects, saves and hot-reloads mapping profiles. Thread-safe."""

    def __init__(self, profiles_dir, bus, default_name="default", default_deadzone=0.10):
        self._dir = Path(profiles_dir)
        self._bus = bus
        self._default_name = default_name
        self._default_deadzone = default_deadzone
        self._lock = threading.Lock()
        self._by_path = {}   # file path -> Profile
        self._profiles = {}  # profile name -> Profile
        self._mtimes = {}    # file path -> modification time (ns)
        self._current = None
        self.reload()
        if self._current is None:
            raise ValueError(
                f"Default profile '{default_name}' not found in {self._dir.resolve()}"
            )

    @property
    def current(self) -> Profile:
        with self._lock:
            return self._current

    def names(self) -> list:
        with self._lock:
            return sorted(self._profiles)

    def get(self, name: str) -> Profile:
        with self._lock:
            return self._profiles[name]  # KeyError if unknown

    def _scan_mtimes(self) -> dict:
        mtimes = {}
        for path in self._dir.glob("*.yaml"):
            try:
                mtimes[path] = path.stat().st_mtime_ns
            except FileNotFoundError:
                continue  # deleted while scanning
        return mtimes

    def reload(self) -> None:
        """Re-read every profile file. A broken file keeps its previous version."""
        mtimes = self._scan_mtimes()
        new_by_path = {}
        for path in sorted(mtimes):
            try:
                new_by_path[path] = load_profile(path, self._default_deadzone)
            except Exception:
                log.exception("Skipping invalid profile file %s", path)
                if path in self._by_path:
                    new_by_path[path] = self._by_path[path]
        profiles = {p.name: p for p in new_by_path.values()}

        if self._default_name not in profiles:
            log.error("Default profile '%s' missing; keeping current profiles", self._default_name)
            return

        with self._lock:
            old = self._current
            wanted = old.name if old else self._default_name
            self._by_path = new_by_path
            self._profiles = profiles
            self._mtimes = mtimes
            self._current = profiles.get(wanted, profiles[self._default_name])
            changed = old is not None and self._current != old
            name = self._current.name
        if changed:
            log.info("Profile '%s' updated", name)
            self._bus.publish(ProfileChanged(name))

    def check_for_changes(self) -> bool:
        """Cheap poll: reload only if files were added, removed or edited."""
        scanned = self._scan_mtimes()
        with self._lock:
            unchanged = scanned == self._mtimes
        if unchanged:
            return False
        self.reload()
        return True

    def _switch(self, profile: Profile) -> None:
        with self._lock:
            changed = self._current.name != profile.name
            self._current = profile
        if changed:
            log.info("Active profile: %s", profile.name)
            self._bus.publish(ProfileChanged(profile.name))

    def select(self, name: str) -> Profile:
        with self._lock:
            profile = self._profiles[name]  # KeyError if unknown
        self._switch(profile)
        return profile

    def select_default(self) -> Profile:
        with self._lock:
            profile = self._profiles[self._default_name]
        self._switch(profile)
        return profile

    def select_for_controller(self, controller_name: str) -> Profile:
        """Auto-load the profile for a recognised controller, else the default."""
        with self._lock:
            candidates = [p for _, p in sorted(self._profiles.items())]
            fallback = self._profiles[self._default_name]
        profile = next((p for p in candidates if p.matches(controller_name)), fallback)
        self._switch(profile)
        return profile

    def save(self, profile: Profile) -> Path:
        """Write a profile to <profiles_dir>/<name>.yaml and apply it."""
        if not _SAFE_NAME.fullmatch(profile.name):
            raise ValueError(f"Unsafe profile name: {profile.name!r}")
        path = self._dir / f"{profile.name}.yaml"
        with path.open("w", encoding="utf-8") as f:
            yaml.safe_dump(profile.to_dict(), f, sort_keys=False)
        self.reload()
        return path