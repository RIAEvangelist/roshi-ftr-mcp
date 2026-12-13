"""Unit tests for native FTR `.trm` parsing, channel loudness detection, stitching, log notes & DRM checks."""

from __future__ import annotations

from pathlib import Path

from ftr_mcp.ftr_format import (
    analyze_channel_levels,
    detect_drm_or_cloud_restriction,
    discover_ftr_session,
    parse_ftr_filename,
    parse_ftr_log_notes,
    parse_ftr_riff_metadata,
)


def test_parse_ftr_filename_synthetic() -> None:
    meta = parse_ftr_filename("Department99_20261208-0800_01DC00001234ABCD.trm")
    assert meta["location_label"] == "Department99"
    assert meta["date_str"] == "2026-12-08"
    assert meta["hhmm"] == "08:00"
    assert meta["filetime_hex"] == "01dc00001234abcd"


def test_parse_riff_and_channel_levels(synthetic_ftr_session: Path) -> None:
    segs = sorted(synthetic_ftr_session.glob("*.trm"))
    assert len(segs) == 2

    riff = parse_ftr_riff_metadata(segs[0])
    assert riff["is_riff"] is True
    assert riff["tutc_iso"].endswith("Z")
    assert riff["tloc_iso"] != ""
    assert riff["timezone_offset_seconds"] == -8 * 3600

    levels = analyze_channel_levels(segs[0], channels_hint=4, sample_seconds=2.0)
    assert len(levels) == 4
    by_idx = {c["channel_index"]: c for c in levels}
    assert by_idx[1]["active"] is True
    assert by_idx[2]["active"] is False
    assert by_idx[3]["active"] is True
    assert by_idx[4]["active"] is False


def test_discover_session_stitches_segments_and_log_notes(synthetic_ftr_session: Path) -> None:
    sess = discover_ftr_session(synthetic_ftr_session, measure_channels=True)
    assert sess["status"] == "ok"
    assert sess["source_type"] == "ftr_folder"
    assert sess["segment_count"] == 2
    assert len(sess["session_breaks"]) == 1
    assert sess["channels_count"] == 4
    assert 1 in sess["active_channel_indices"] and 3 in sess["active_channel_indices"]
    assert 2 not in sess["active_channel_indices"]

    notes = sess["log_notes"]
    assert notes["case_metadata"].get("case_number") == "26FL000123"
    assert len(notes["markers"]) >= 2
    assert sess["drm"]["restricted"] is False


def test_parse_log_notes_formats(tmp_path: Path) -> None:
    xml_p = tmp_path / "notes.xml"
    xml_p.write_text(
        '<LogNotes CaseNumber="26CV000456" Judge="Hon. Alex Roe" Department="Dept 88">'
        '<Entry Time="09:01:00" Speaker="Clerk" Text="Hearing convened." />'
        "</LogNotes>",
        encoding="utf-8",
    )
    parsed = parse_ftr_log_notes([xml_p], hearing_start_iso="2026-12-08T17:00:00Z", duration_seconds=600)
    assert parsed["case_metadata"]["case_number"] == "26CV000456"
    assert len(parsed["markers"]) == 1
    assert parsed["markers"][0]["speaker"] == "Clerk"


def test_honest_drm_and_cloud_detection(tmp_path: Path) -> None:
    cloud = detect_drm_or_cloud_restriction("https://app.fortherecord.com/court/example")
    assert cloud["restricted"] is True
    assert cloud["kind"] == "justice_cloud_web_only"

    fake_drm = tmp_path / "sealed.trm"
    fake_drm.write_bytes(b"RIFF\x10\x00\x00\x00AVI FTR_DRM_LOCK")
    drm_res = detect_drm_or_cloud_restriction(
        str(fake_drm),
        riff_meta={"drm_markers_found": ["asf_content_encryption_object"]},
        probe=None,
        test_decode=False,
    )
    assert drm_res["restricted"] is True
    assert drm_res["kind"] == "drm_encrypted"


def test_ftr_scanner_groups_sessions_and_zips(tmp_path: Path) -> None:
    import zipfile

    from ftr_mcp.ftr_format import scan_for_ftr_recordings

    case_dir = tmp_path / "Case_26FL000123" / "Dept_12"
    case_dir.mkdir(parents=True)
    (case_dir / "Dept12_20260412_1400.trm").write_bytes(b"RIFF\x10\x00\x00\x00AVI ")
    (case_dir / "Dept12_20260412_1405.trm").write_bytes(b"RIFF\x10\x00\x00\x00AVI ")
    (case_dir / "notes.trs").write_text("<LogNotes></LogNotes>", encoding="utf-8")

    zpath = tmp_path / "Case_26FL000123" / "court_archive.zip"
    with zipfile.ZipFile(zpath, "w") as zf:
        zf.writestr("hearing_01.trm", b"RIFF\x10\x00\x00\x00AVI ")

    res = scan_for_ftr_recordings([tmp_path], query="26FL000123", existing_source_paths={str(case_dir)})
    assert res["status"] == "ok"
    assert res["session_count"] == 2
    by_kind = {s["kind"]: s for s in res["sessions"]}
    assert by_kind["ftr_session"]["segment_count"] == 2
    assert by_kind["ftr_session"]["already_in_vault"] is True
    assert by_kind["ftr_session"]["has_log_notes"] is True
    assert by_kind["ftr_session"]["case_hint"] == "26FL000123"
    assert by_kind["ftr_zip"]["segment_count"] == 1
    assert by_kind["ftr_zip"]["already_in_vault"] is False
