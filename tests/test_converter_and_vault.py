"""Tests for FTR multi-channel converter, SHA-256 FTS5 Vault, transcript workbench, Policy & Watcher."""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from ftr_mcp.converter import convert_ftr_source
from ftr_mcp.policy import PolicyLockedError, PrivacyPolicy
from ftr_mcp.transcription_bridge import import_external_transcript
from ftr_mcp.transcript_editor import (
    ai_modify_transcript,
    edit_and_sync_transcript,
    load_hearing_studio_payload,
    reset_transcript_to_original,
)
from ftr_mcp.vault import HearingsVault
from ftr_mcp.watcher import FtrWatchEngine


def test_convert_ftr_splits_active_channels_and_mix(synthetic_ftr_session: Path, tmp_path: Path) -> None:
    out_dir = tmp_path / "conv_out"
    res = convert_ftr_source(
        synthetic_ftr_session,
        output_dir=out_dir,
        output_format="wav",
        separate_channels=True,
        also_create_mix=True,
        include_silent_channels=False,
    )
    assert res["status"] == "ok"
    roles = {f["role"]: f for f in res["exported_files"]}
    assert "mix" in roles
    assert "channel_1" in roles
    assert "channel_3" in roles
    assert "channel_2" not in roles  # silent channel omitted by default
    assert Path(roles["mix"]["path"]).is_file()
    assert len(roles["mix"]["sha256"]) == 64

    # Now include silent channels + trim range
    out_all = tmp_path / "conv_all"
    res2 = convert_ftr_source(
        synthetic_ftr_session,
        output_dir=out_all,
        output_format="mp3",
        separate_channels=True,
        also_create_mix=False,
        include_silent_channels=True,
        start_time="00:00:00.5",
        end_time="00:00:02.0",
    )
    assert len(res2["exported_files"]) == 4


def test_vault_import_search_transcript_edit_and_reset(synthetic_ftr_session: Path, tmp_path: Path) -> None:
    policy = PrivacyPolicy()
    vault = HearingsVault(policy=policy)

    imp = vault.import_ftr_source(synthetic_ftr_session, title="Synthetic Status Conference", extract_channels=True)
    hid = imp["hearing_id"]
    assert imp["segment_count"] == 2
    assert imp["channels_count"] == 4
    assert Path(imp["audio_path"]).is_file()
    assert "1" in imp["channel_stems"] and "3" in imp["channel_stems"]

    # FTS5 search hits clerk log note metadata automatically!
    hits = vault.search_vault("26FL000123")
    assert any(h["hearing_id"] == hid for h in hits)

    # Import synthetic SRT transcript
    srt = tmp_path / "sample.srt"
    srt.write_text(
        "1\n00:00:00,000 --> 00:00:01,500\nTHE COURT: Case is called for recird review.\n\n"
        "2\n00:00:01,500 --> 00:00:03,000\nSpeaker 2: Good morning Your Honor.\n",
        encoding="utf-8",
    )
    imp_tx = import_external_transcript(vault, policy, hid, srt)
    assert imp_tx["turn_count"] == 2

    # Non-destructive AI Modify & Rename
    mod = ai_modify_transcript(
        vault, policy, hid, instruction="Rename Speaker 2 to Counsel A, fix 'recird' to 'record'", apply=True
    )
    assert mod["edits_applied"] >= 2
    payload = load_hearing_studio_payload(vault, policy, hid)
    assert payload["turns"][0]["text"] == "Case is called for record review."
    assert payload["turns"][1]["speaker"] == "Counsel A"
    assert len(payload["court"]["pages"]) >= 1

    # Reset back to untouched raw baseline
    rst = reset_transcript_to_original(vault, policy, hid)
    assert rst["studio"]["turns"][0]["text"] == "Case is called for recird review."
    assert rst["studio"]["turns"][1]["speaker"] == "Speaker 2"


def test_privacy_policy_lock_and_sealed_case_enforcement(synthetic_ftr_session: Path) -> None:
    policy = PrivacyPolicy()
    vault = HearingsVault(policy=policy)
    imp = vault.import_ftr_source(synthetic_ftr_session, case_number="26SEAL999")
    hid = imp["hearing_id"]

    policy.add_ignore("case_number", "26SEAL999")
    policy.lock(pin="4321")
    with pytest.raises(PolicyLockedError):
        policy.remove_ignore("case_number", "26SEAL999")
    with pytest.raises(PermissionError):
        vault.get_hearing(hid)

    policy.unlock(pin="4321")
    policy.remove_ignore("case_number", "26SEAL999")
    assert vault.get_hearing(hid)["case_number"] == "26SEAL999"


def test_search_folders_and_watcher_auto_import(synthetic_ftr_session: Path) -> None:
    policy = PrivacyPolicy()
    vault = HearingsVault(policy=policy)
    search_root = synthetic_ftr_session.parent
    vault.add_search_folder(search_root, name="Synthetic Dept 99 Root")
    watcher = FtrWatchEngine(vault, policy)
    watcher.add_rule(name="Auto Import FTR", events=["session_added"], actions=["import"])

    dry = watcher.run_once(dry_run=True)
    assert dry["events_detected"] >= 1
    assert len(vault.list_hearings()) == 0

    real = watcher.run_once(dry_run=False)
    assert real["events_detected"] >= 1
    assert len(vault.list_hearings()) >= 1
