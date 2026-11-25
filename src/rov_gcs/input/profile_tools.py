import dataclasses
from pathlib import Path

from rov_gcs.input.profile_manager import ProfileManager


def clone_profile(manager: ProfileManager, source: str, new_name: str, match) -> Path:
    """Copy an existing profile under a new name, matched to the given controller names."""
    base = manager.get(source)
    new = dataclasses.replace(base, name=new_name, match=tuple(match))
    return manager.save(new)