from pathlib import Path

import yaml


def load_config(path="config/settings.yaml"):
    path = Path(path)
    if not path.exists():
        raise FileNotFoundError(f"Config file not found: {path.resolve()}")
    with path.open(encoding="utf-8") as f:
        data = yaml.safe_load(f)
    if not isinstance(data, dict):
        raise TypeError(f"Config file {path} is empty or not a mapping")
    return data
