"""RC3-1 acceptance cases (round-3 panel, 5/5 Option A +
enrichments): one focused case per failure kind."""
import json
import os
import sys

sys.path.insert(0, os.path.join(os.path.dirname(__file__),
                                "..", "src"))
from coordination_bus import dispatch  # noqa: E402


def _setup(tmp, monkeypatch, content):
    path = os.path.join(tmp, "cfg.json")
    if content is not None:
        with open(path, "w") as f:
            f.write(content)
    monkeypatch.setenv("BUS_DISPATCH_CONFIG", path)
    dispatch._CONFIG_ERROR_SEEN.clear()
    rows = []
    monkeypatch.setattr(dispatch, "_emit_config_row",
                        rows.append)
    return rows


def test_missing_config_share_zero_plus_row(tmp_path,
                                            monkeypatch):
    rows = _setup(str(tmp_path), monkeypatch, None)
    cfg = dispatch.load_config()
    assert cfg == {"brain_share_pct": 0}
    assert len(rows) == 1
    assert rows[0]["outcome"] == "config_missing"
    # dedupe: a second failure of the same signature emits
    # no second row (the Gemini seat's condition)
    dispatch.load_config()
    assert len(rows) == 1


def test_corrupt_config_share_zero_plus_row(tmp_path,
                                            monkeypatch):
    rows = _setup(str(tmp_path), monkeypatch, "{not json")
    cfg = dispatch.load_config()
    assert cfg == {"brain_share_pct": 0}
    assert len(rows) == 1
    assert rows[0]["outcome"] == "config_parse_failed"


def test_refused_keys_raise_loudly(tmp_path, monkeypatch):
    _setup(str(tmp_path), monkeypatch,
           json.dumps({"brain_share_pct": 25, "marker": "x"}))
    try:
        dispatch.load_config()
        raise AssertionError("no refusal")
    except dispatch.ConfigError as ex:
        assert "marker" in str(ex)


def test_valid_config_unchanged(tmp_path, monkeypatch):
    _setup(str(tmp_path), monkeypatch,
           json.dumps({"brain_share_pct": 40, "version": 1}))
    assert dispatch.load_config()["brain_share_pct"] == 40
