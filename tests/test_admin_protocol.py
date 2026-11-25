import pytest

from rov_gcs.admin.protocol import decode, encode, resolve_token


def test_round_trip():
    message = {"cmd": "status", "n": 1}
    assert decode(encode(message)) == message
    assert encode(message).endswith(b"\n")


@pytest.mark.parametrize("line", [b"", b"nope", b"[1]", b"42", b"\xff\xfe"])
def test_decode_rejects_anything_but_a_json_object(line):
    with pytest.raises(ValueError):
        decode(line)


def test_environment_token_overrides_config(monkeypatch):
    monkeypatch.setenv("ROV_ADMIN_TOKEN", "from-env")
    assert resolve_token({"token": "from-config"}) == "from-env"
    monkeypatch.delenv("ROV_ADMIN_TOKEN")
    assert resolve_token({"token": "from-config"}) == "from-config"
    assert resolve_token({}) == ""