import pytest

from rov_gcs.core.config import load_config


def test_load_config_reads_values(tmp_path):
    f = tmp_path / "s.yaml"
    f.write_text("input:\n  sample_rate_hz: 50\n", encoding="utf-8")
    cfg = load_config(f)
    assert cfg["input"]["sample_rate_hz"] == 50


def test_missing_file_raises(tmp_path):
    with pytest.raises(FileNotFoundError):
        load_config(tmp_path / "nope.yaml")


def test_empty_file_raises(tmp_path):
    f = tmp_path / "empty.yaml"
    f.write_text("", encoding="utf-8")
    with pytest.raises(TypeError):
        load_config(f)
