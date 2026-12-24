"""Zero-PII unit tests for FTR delta probe, Emissary cadence registration, and auto_star hooks."""

from __future__ import annotations

import json
import os
import sys
from pathlib import Path
from unittest.mock import patch

import pytest

from ftr_mcp import cli, roshi_ecosystem, watch_delta
from ftr_mcp.policy import PrivacyPolicy
from ftr_mcp.vault import HearingsVault
from ftr_mcp.watcher import FtrWatchEngine


def _touch_trm(folder: Path, name: str, payload: bytes = b"RIFFdemo") -> Path:
    folder.mkdir(parents=True, exist_ok=True)
    fp = folder / name
    fp.write_bytes(payload)
    return fp


def test_delta_hash_and_diff_helpers() -> None:
    h1 = watch_delta.compute_delta_hash({"segment_count": 2, "total_size_bytes": 100})
    h2 = watch_delta.compute_delta_hash({"total_size_bytes": 100, "segment_count": 2})
    h3 = watch_delta.compute_delta_hash({"segment_count": 3, "total_size_bytes": 100})
    assert len(h1) == 16
    assert h1 == h2
    assert h1 != h3

    diff = watch_delta.diff_delta_snapshots(
        {"a": {"hash": "1111"}, "b": {"hash": "2222"}, "c": {"hash": "3333"}},
        {"a": {"hash": "1111"}, "b": {"hash": "9999"}, "d": {"hash": "4444"}},
    )
    assert diff["added"] == ["d"]
    assert diff["updated"] == ["b"]
    assert diff["removed"] == ["c"]
    assert diff["unchanged"] == ["a"]
    assert diff["skipped_items"] == ["a"]
    assert diff["any_changed"] is True


def test_emissary_constants_offline_and_mocked_registration() -> None:
    assert roshi_ecosystem.EMISSARY_URL == "https://roshi.emissary.local"
    assert roshi_ecosystem.CANONICAL_HOSTNAMES["roshi-emissary-mcp"] == "roshi.emissary.local"
    assert roshi_ecosystem._FALLBACK_LOOPBACK_PORTS["roshi.emissary.local"] == 8810

    with patch.object(roshi_ecosystem, "_http_json", return_value=None):
        assert roshi_ecosystem.is_emissary_running() is False
        off = roshi_ecosystem.register_emissary_cadence_channel(channel="ftr", label="FTR")
    assert off["registered"] is False
    assert off["emissary_online"] is False
    assert off["opted_out_ok"] is True

    calls: list[tuple[str, str, dict | None]] = []

    def fake_http(method: str, url: str, payload=None, timeout: float = 0.6):
        calls.append((method, url, payload))
        if url.endswith("/api/v1/health"):
            return {"status": "ok"}
        if url.endswith("/api/v1/cadence/channel"):
            return {
                "status": "configured",
                "channel": payload["channel"],
                "emancipated_agent": False,
                "polling_allowed": False,
            }
        return None

    with patch.object(roshi_ecosystem, "_http_json", side_effect=fake_http):
        ok = watch_delta.maybe_register_emissary_cadence(
            {"baseline_seconds": 900, "burst_offsets": [60, 180]},
            channel="ftr",
            label="FTR Search Folders",
            rule_name="Courtroom Drop",
            default_probe_command=[sys.executable, "-m", "ftr_mcp.cli", "watch", "probe"],
        )
    assert ok["requested"] is True
    assert ok["registered"] is True
    assert ok["emissary_online"] is True
    assert ok["channel"] == "ftr"
    assert calls[1][0] == "POST"
    assert calls[1][2]["baseline_seconds"] == 900


def test_ftr_delta_probe_unchanged_skip_update_and_sealed_policy(tmp_path: Path) -> None:
    search_root = tmp_path / "search_root"
    dept99 = search_root / "Dept99"
    sealed = search_root / "26FL999999_Sealed"
    f1 = _touch_trm(dept99, "Dept99_20261208-0800_01DC000000000001.trm", b"A" * 128)
    _touch_trm(sealed, "Dept88_20261208-0900_01DC000000000002.trm", b"B" * 128)

    policy = PrivacyPolicy()
    policy.add_ignore("case", "26FL999999")
    vault = HearingsVault(policy=policy)
    watcher = FtrWatchEngine(vault, policy, state_dir=tmp_path / "state")

    with (
        patch.object(vault, "import_ftr_source") as mock_import,
        patch("ftr_mcp.watcher.convert_ftr_source") as mock_convert,
    ):
        # Seed silently — sealed session must be excluded
        r_seed = watcher.delta_probe(folder_path=search_root, seed_if_empty=True)
        assert r_seed["status"] == "ok"
        assert len(r_seed["checked_items"]) == 1
        assert len(r_seed["skipped_items"]) == 1
        assert r_seed["changed_items"] == []
        assert r_seed["any_changed"] is False
        assert all("26FL999999" not in k for k in r_seed["checked_items"])
        mock_import.assert_not_called()
        mock_convert.assert_not_called()

        # Re-run unchanged -> skipped
        r_same = watcher.delta_probe(folder_path=search_root)
        assert r_same["status"] == "ok"
        assert len(r_same["skipped_items"]) == 1
        assert r_same["changed_items"] == []
        assert r_same["any_changed"] is False
        mock_import.assert_not_called()
        mock_convert.assert_not_called()

        # Grow segment bytes & mtime -> detected as session_updated
        f1.write_bytes(b"A" * 256)
        os.utime(f1, (f1.stat().st_atime, f1.stat().st_mtime + 10.0))
        r_upd = watcher.delta_probe(folder_path=search_root)
        assert r_upd["status"] == "ok"
        assert r_upd["any_changed"] is True
        assert r_upd["new_activity"] is True
        assert len(r_upd["unseen_incoming"]) == 1
        assert r_upd["unseen_incoming"][0]["event_type"] == "session_updated"
        assert r_upd["unseen_incoming"][0]["total_size_bytes"] == 256
        mock_import.assert_not_called()
        mock_convert.assert_not_called()


def test_ftr_delta_probe_preserves_snapshot_on_error(tmp_path: Path) -> None:
    search_root = tmp_path / "search_root"
    _touch_trm(search_root / "Dept99", "Dept99_20261208-0800_01DC000000000001.trm", b"X" * 64)

    policy = PrivacyPolicy()
    vault = HearingsVault(policy=policy)
    watcher = FtrWatchEngine(vault, policy, state_dir=tmp_path / "state")

    watcher.delta_probe(folder_path=search_root, seed_if_empty=True)
    snap_before = watcher.delta_snapshot_path.read_text(encoding="utf-8")

    with patch("ftr_mcp.watcher.scan_ftr_search_folder", side_effect=OSError("disk offline")):
        err = watcher.delta_probe(folder_path=search_root)
    assert err["status"] == "error"
    assert err["any_changed"] is False
    assert len(err["errors"]) == 1
    assert watcher.delta_snapshot_path.read_text(encoding="utf-8") == snap_before

    missing = watcher.delta_probe(folder_path=tmp_path / "nonexistent_dir")
    assert missing["status"] == "error"
    assert watcher.delta_snapshot_path.read_text(encoding="utf-8") == snap_before


def test_ftr_auto_star_refcount_preserve_existing_and_toggle_repersist(tmp_path: Path) -> None:
    policy = PrivacyPolicy()
    vault = HearingsVault(policy=policy)
    watcher = FtrWatchEngine(vault, policy, state_dir=tmp_path / "state")
    star_state = {"conv-pre": True, "conv-shared": False}

    def fake_call(method: str, payload: dict, *, ls_address: str = "", csrf_token: str = ""):
        cid = payload["conversationId"]
        if method == "GetConversation":
            return {"annotations": {"starred": star_state.get(cid, False)}}
        if method == "UpdateConversation":
            val = bool(payload["annotations"]["starred"])
            star_state[cid] = val
            return {"annotations": {"starred": val}}
        return None

    with patch.object(watch_delta, "_call_conversation_service", side_effect=fake_call):
        r_pre = watcher.add_rule(
            name="PreStar",
            events=["session_added"],
            actions=["import"],
            auto_star=True,
            conversation_id="conv-pre",
        )
        assert r_pre["autoStar"]["wasAlreadyStarred"] is True
        assert r_pre["autoStar"]["autoStarred"] is False
        watcher.toggle_rule(r_pre["rule_id"], enabled=False)
        assert star_state["conv-pre"] is True
        watcher.delete_rule(r_pre["rule_id"])
        assert star_state["conv-pre"] is True

        r_a = watcher.add_rule(
            name="SharedA",
            events=["session_added"],
            actions=["import"],
            auto_star=True,
            conversation_id="conv-shared",
        )
        r_b = watcher.add_rule(
            name="SharedB",
            events=["session_updated"],
            actions=["import"],
            auto_star=True,
            conversation_id="conv-shared",
        )
        assert star_state["conv-shared"] is True

        watcher.toggle_rule(r_b["rule_id"], enabled=False)
        assert star_state["conv-shared"] is True

        off_a = watcher.toggle_rule(r_a["rule_id"], enabled=False)
        assert star_state["conv-shared"] is False
        assert off_a["autoStar"]["status"] == "unstarred"
        assert off_a["autoStar"]["autoStarred"] is False
        persisted = json.loads(watcher.rules_path.read_text(encoding="utf-8"))
        saved_a = next(r for r in persisted if r["rule_id"] == r_a["rule_id"])
        assert saved_a["autoStar"]["status"] == "unstarred"
        assert saved_a["autoStar"]["autoStarred"] is False

        on_a = watcher.toggle_rule(r_a["rule_id"], enabled=True)
        assert star_state["conv-shared"] is True
        assert on_a["autoStar"]["status"] == "starred"
        assert on_a["autoStar"]["autoStarred"] is True

        del_res = watcher.delete_rule(r_a["rule_id"])
        assert star_state["conv-shared"] is False
        assert del_res["auto_unstar"]["status"] == "unstarred"


def test_ftr_cli_watch_probe_exit_codes(capsys: pytest.CaptureFixture[str], tmp_path: Path) -> None:
    folder = tmp_path / "cli_probe"
    _touch_trm(folder / "Dept99", "Dept99_20261208-0800_01DC000000000001.trm", b"Z" * 64)

    rc_ok = cli.main(["watch", "probe", "--folder", str(folder), "--seed", "--no-save"])
    assert rc_ok == 0
    out_ok = json.loads(capsys.readouterr().out)
    assert out_ok["status"] == "ok"
    assert out_ok["any_changed"] is False

    rc_err = cli.main(["watch", "probe", "--folder", str(tmp_path / "missing_folder")])
    assert rc_err == 1
    out_err = json.loads(capsys.readouterr().out)
    assert out_err["status"] == "error"
