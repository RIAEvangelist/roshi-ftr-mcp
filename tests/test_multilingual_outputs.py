"""Tests for multilingual FTR transcript translation, privacy redaction, and bilingual outputs."""

from __future__ import annotations

import json
from pathlib import Path
from unittest.mock import patch

from ftr_mcp.cli import main as cli_main
from ftr_mcp.policy import PrivacyPolicy
from ftr_mcp.transcription_bridge import import_external_transcript
from ftr_mcp.transcript_editor import load_hearing_studio_payload, translate_hearing_transcript
from ftr_mcp.vault import HearingsVault


def _seed_hearing(synthetic_ftr_session: Path, tmp_path: Path) -> tuple[HearingsVault, PrivacyPolicy, str, Path]:
    pol = PrivacyPolicy()
    pol.set_redaction(enabled=True, add_term="SECRET-CASE-TOKEN")
    vault = HearingsVault(policy=pol)
    imp = vault.import_ftr_source(synthetic_ftr_session, title="Custody Status Hearing", extract_channels=False)
    hid = imp["hearing_id"]

    srt = tmp_path / "seed.srt"
    srt.write_text(
        "1\n00:00:00,000 --> 00:00:04,000\nTHE COURT: Call matter 26FL000123 with SECRET-CASE-TOKEN please.\n\n"
        "2\n00:00:04,200 --> 00:00:08,000\nMR. MILLER: Good morning, Your Honor.\n",
        encoding="utf-8",
    )
    import_external_transcript(vault, pol, hid, srt)
    raw_row = vault.get_hearing_raw(hid)
    assert raw_row is not None
    hdir = Path(str(raw_row.get("transcript_dir") or raw_row.get("hearing_dir")))
    return vault, pol, hid, hdir


def test_ftr_translation_redacts_before_llm_and_fails_closed_without_model(
    synthetic_ftr_session: Path, tmp_path: Path
) -> None:
    vault, pol, hid, hdir = _seed_hearing(synthetic_ftr_session, tmp_path)
    with patch("ftr_mcp.transcript_editor._call_local_llm_json", return_value=(None, None)):
        res = translate_hearing_transcript(vault, pol, hid, target_language="es")
    assert res["status"] == "model_unavailable"

    captured_prompts: list[str] = []

    def _fake_llm(sys_p: str, usr_p: str, **kwargs):  # type: ignore[no-untyped-def]
        captured_prompts.append(usr_p)
        return (
            {
                "translations": {
                    "T0001": "Llame al asunto 26FL000123 con [REDACTED] por favor.",
                    "T0002": "Buenos días, Su Señoría.",
                }
            },
            "Qwen 3.8",
        )

    raw_file = hdir / "raw_transcript.json"
    raw_before = raw_file.read_text(encoding="utf-8") if raw_file.is_file() else ""
    with patch("ftr_mcp.transcript_editor._call_local_llm_json", side_effect=_fake_llm):
        res = translate_hearing_transcript(
            vault,
            pol,
            hid,
            target_language="es",
            bilingual_mode="bilingual",
            review_status="translator_reviewed_official",
            reviewer_name=None,
            export_formats=["court_txt", "court_md", "txt", "md", "srt", "vtt"],
        )

    assert res["status"] == "ok"
    assert res["model"] == "Qwen 3.8"
    assert res["effective_status_banner"] == "UNOFFICIAL TRANSLATION DRAFT"
    assert "SECRET-CASE-TOKEN" not in "".join(captured_prompts)
    if raw_file.is_file():
        assert raw_file.read_text(encoding="utf-8") == raw_before

    court_txt = Path(res["files"]["court_txt"]).read_text(encoding="utf-8")
    srt_txt = Path(res["files"]["srt"]).read_text(encoding="utf-8")
    assert "Buenos días, Su Señoría." in court_txt
    assert "[ES]" in srt_txt

    studio = load_hearing_studio_payload(vault, pol, hid)
    assert "es" in studio["translations"]


def test_ftr_cli_translate_roundtrip_and_reviewed_status(
    synthetic_ftr_session: Path, tmp_path: Path
) -> None:
    vault, pol, hid, _hdir = _seed_hearing(synthetic_ftr_session, tmp_path)
    tr_file = tmp_path / "fr.json"
    tr_file.write_text(
        json.dumps({"T0001": "Appelez l'affaire 26FL000123.", "T0002": "Bonjour, Votre Honneur."}),
        encoding="utf-8",
    )
    rc = cli_main(
        [
            "transcript",
            "translate",
            hid,
            "--to",
            "fr",
            "--bilingual-mode",
            "translated_only",
            "--translations-file",
            str(tr_file),
            "--reviewer-name",
            "Claire Moreau",
            "--review-status",
            "translator_reviewed_official",
            "--formats",
            "court_txt",
            "md",
        ]
    )
    assert rc == 0
    raw_row = vault.get_hearing_raw(hid)
    assert raw_row is not None
    t_dir = Path(str(raw_row.get("transcript_dir") or raw_row.get("hearing_dir")))
    fr_txt = (t_dir / "transcript_fr_COURT.txt").read_text(encoding="utf-8")
    assert "TRANSLATOR-REVIEWED TRANSCRIPT" in fr_txt
    assert "Bonjour, Votre Honneur." in fr_txt
    assert "Good morning, Your Honor." not in fr_txt
