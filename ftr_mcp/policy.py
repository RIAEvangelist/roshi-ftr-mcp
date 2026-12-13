"""Lockable local privacy policy (ignore lists + PII redaction) for Roshi's FTR MCP."""

from __future__ import annotations

import datetime as dt
import hashlib
import json
import os
import re
from pathlib import Path
from typing import Any

from .config import get_shared_dir, get_state_dir

DEFAULT_REDACTION_PATTERNS: dict[str, tuple[str, str]] = {
    "ssn": (r"\b\d{3}-\d{2}-\d{4}\b", "[REDACTED-SSN]"),
    "credit_card": (r"\b(?:\d[ -]*?){13,16}\b", "[REDACTED-CARD]"),
    "email": (r"\b[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,}\b", "[REDACTED-EMAIL]"),
    "phone": (r"(?<!\d)(?:\+?1[-.\s]?)?\(?\d{3}\)?[-.\s]?\d{3}[-.\s]?\d{4}(?!\d)", "[REDACTED-PHONE]"),
    "secrets": (r"\b(?:ghp_[A-Za-z0-9]{20,}|hf_[A-Za-z0-9]{16,}|rsh_[A-Za-z0-9_-]{16,}|AIza[0-9A-Za-z_-]{25,})\b", "[REDACTED-SECRET]"),
    "bank_account": (r"\b(?:acct|account|routing)\s*#?\s*\d{6,17}\b", "[REDACTED-BANK]"),
}


class PolicyLockedError(PermissionError):
    """Raised when an AI or caller tries to weaken a CLI-locked privacy policy."""


def _utc_now_iso() -> str:
    return dt.datetime.now(dt.timezone.utc).replace(microsecond=0).isoformat().replace("+00:00", "Z")


def _default_policy_data() -> dict[str, Any]:
    return {
        "version": 1,
        "locked": False,
        "locked_at": "",
        "lock_pin_sha256": "",
        "ignore": {
            "hearing_ids": [],
            "case_numbers": [],
            "locations": [],
            "keywords": [],
            "labels": [],
        },
        "redaction": {
            "enabled": False,
            "redact_filenames": False,
            "builtin_rules": {k: False for k in DEFAULT_REDACTION_PATTERNS},
            "custom_terms": [],
            "custom_regexes": [],
        },
    }


def _load_shared_privacy_terms() -> list[str]:
    p = get_shared_dir() / "privacy_patterns.json"
    if not p.is_file():
        return []
    try:
        data = json.loads(p.read_text(encoding="utf-8"))
        terms = data.get("custom_terms") if isinstance(data, dict) else []
        return [str(x).strip() for x in (terms or []) if str(x).strip()]
    except Exception:
        return []


class PrivacyPolicy:
    """Persistent, CLI-lockable privacy & sealed-case ignore/redaction policy."""

    def __init__(self, policy_path: Path | str | None = None) -> None:
        self.path = Path(policy_path).expanduser().resolve() if policy_path else (get_state_dir() / "privacy_policy.json")
        self._data: dict[str, Any] = self._load()

    def _load(self) -> dict[str, Any]:
        base = _default_policy_data()
        if not self.path.is_file():
            return base
        try:
            raw = json.loads(self.path.read_text(encoding="utf-8"))
            if not isinstance(raw, dict):
                return base
            for k in ("locked", "locked_at", "lock_pin_sha256"):
                if k in raw:
                    base[k] = raw[k]
            if isinstance(raw.get("ignore"), dict):
                for ik in base["ignore"]:
                    vals = raw["ignore"].get(ik)
                    if isinstance(vals, list):
                        base["ignore"][ik] = [str(x).strip() for x in vals if str(x).strip()]
            if isinstance(raw.get("redaction"), dict):
                r = raw["redaction"]
                base["redaction"]["enabled"] = bool(r.get("enabled", False))
                base["redaction"]["redact_filenames"] = bool(r.get("redact_filenames", False))
                if isinstance(r.get("builtin_rules"), dict):
                    for bk in base["redaction"]["builtin_rules"]:
                        base["redaction"]["builtin_rules"][bk] = bool(r["builtin_rules"].get(bk, False))
                if isinstance(r.get("custom_terms"), list):
                    base["redaction"]["custom_terms"] = [str(x) for x in r["custom_terms"] if str(x)]
                if isinstance(r.get("custom_regexes"), list):
                    base["redaction"]["custom_regexes"] = [str(x) for x in r["custom_regexes"] if str(x)]
            return base
        except Exception:
            return base

    def _save(self) -> None:
        self.path.parent.mkdir(parents=True, exist_ok=True)
        if os.name != "nt":
            try:
                os.chmod(self.path.parent, 0o700)
            except OSError:
                pass
        tmp = self.path.with_suffix(".json.tmp")
        tmp.write_text(json.dumps(self._data, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
        tmp.replace(self.path)
        if os.name != "nt":
            try:
                os.chmod(self.path, 0o600)
            except OSError:
                pass

    @property
    def locked(self) -> bool:
        return bool(self._data.get("locked", False))

    @property
    def redaction_enabled(self) -> bool:
        return bool(self._data["redaction"].get("enabled", False))

    def _ensure_unlocked(self, action_desc: str) -> None:
        if self.locked:
            raise PolicyLockedError(
                f"Privacy policy is locked; cannot {action_desc} via MCP. Unlock via CLI (`roshi-ftr-cli policy unlock`)."
            )

    def lock(self, pin: str = "") -> dict[str, Any]:
        self._data["locked"] = True
        self._data["locked_at"] = _utc_now_iso()
        self._data["lock_pin_sha256"] = hashlib.sha256(pin.encode("utf-8")).hexdigest() if pin else ""
        self._save()
        return self.summary()

    def unlock(self, pin: str = "") -> dict[str, Any]:
        stored_hash = str(self._data.get("lock_pin_sha256") or "")
        if stored_hash:
            cand = hashlib.sha256(pin.encode("utf-8")).hexdigest() if pin else ""
            if cand != stored_hash:
                raise PermissionError("Incorrect privacy policy PIN.")
        self._data["locked"] = False
        self._data["lock_pin_sha256"] = ""
        self._save()
        return self.summary()

    def add_ignore(self, kind: str, value: str) -> dict[str, Any]:
        self._ensure_unlocked("modify ignore list")
        k = kind.strip().lower()
        aliases = {
            "hearing": "hearing_ids",
            "hearing_id": "hearing_ids",
            "case": "case_numbers",
            "case_number": "case_numbers",
            "location": "locations",
            "court": "locations",
            "keyword": "keywords",
            "label": "labels",
        }
        norm_k = aliases.get(k, k)
        if norm_k not in self._data["ignore"]:
            raise ValueError(f"Unsupported ignore category: {kind!r}")
        v = value.strip()
        if v and v not in self._data["ignore"][norm_k]:
            self._data["ignore"][norm_k].append(v)
            self._save()
        return self.summary()

    def remove_ignore(self, kind: str, value: str) -> dict[str, Any]:
        self._ensure_unlocked("remove ignore entry")
        k = kind.strip().lower()
        aliases = {
            "hearing": "hearing_ids",
            "hearing_id": "hearing_ids",
            "case": "case_numbers",
            "case_number": "case_numbers",
            "location": "locations",
            "court": "locations",
            "keyword": "keywords",
            "label": "labels",
        }
        norm_k = aliases.get(k, k)
        if norm_k not in self._data["ignore"]:
            raise ValueError(f"Unsupported ignore category: {kind!r}")
        v = value.strip()
        self._data["ignore"][norm_k] = [x for x in self._data["ignore"][norm_k] if x.lower() != v.lower()]
        self._save()
        return self.summary()

    def set_redaction(
        self,
        *,
        enabled: bool | None = None,
        redact_filenames: bool | None = None,
        builtin_rules: dict[str, bool] | None = None,
        add_term: str | None = None,
        remove_term: str | None = None,
        add_regex: str | None = None,
        remove_regex: str | None = None,
    ) -> dict[str, Any]:
        # Weakening or turning off while locked is blocked; enabling stronger rules is permitted
        if self.locked and (
            enabled is False
            or redact_filenames is False
            or remove_term
            or remove_regex
            or (builtin_rules and any(not bool(v) for v in builtin_rules.values()))
        ):
            raise PolicyLockedError("Privacy policy is locked; cannot disable or remove redaction rules via MCP.")

        red = self._data["redaction"]
        if enabled is not None:
            red["enabled"] = bool(enabled)
        if redact_filenames is not None:
            red["redact_filenames"] = bool(redact_filenames)
        if builtin_rules:
            for rk, rv in builtin_rules.items():
                if rk in red["builtin_rules"]:
                    red["builtin_rules"][rk] = bool(rv)
        if add_term:
            t = add_term.strip()
            if t and t not in red["custom_terms"]:
                red["custom_terms"].append(t)
        if remove_term:
            red["custom_terms"] = [x for x in red["custom_terms"] if x != remove_term.strip()]
        if add_regex:
            re.compile(add_regex)
            if add_regex not in red["custom_regexes"]:
                red["custom_regexes"].append(add_regex)
        if remove_regex:
            red["custom_regexes"] = [x for x in red["custom_regexes"] if x != remove_regex]
        self._save()
        return self.summary()

    def is_hearing_ignored(
        self,
        *,
        hearing_id: str = "",
        case_number: str = "",
        court_location: str = "",
        title: str = "",
        labels: list[str] | None = None,
        transcript_text: str = "",
    ) -> bool:
        ig = self._data["ignore"]
        if hearing_id and any(hearing_id.lower() == x.lower() for x in ig["hearing_ids"]):
            return True
        if case_number and any(case_number.lower() == x.lower() for x in ig["case_numbers"]):
            return True
        if court_location and any(x.lower() in court_location.lower() for x in ig["locations"]):
            return True
        lbl_low = {str(lbl).strip().lower() for lbl in (labels or []) if str(lbl).strip()}
        if lbl_low and any(x.lower() in lbl_low for x in ig["labels"]):
            return True
        hay = f"{title}\n{transcript_text}".lower()
        if any(kw.lower() in hay for kw in ig["keywords"]):
            return True
        return False

    def ensure_hearing_allowed(self, **kwargs: Any) -> None:
        if self.is_hearing_ignored(**kwargs):
            raise PermissionError("Hearing is excluded by local privacy/sealed-case ignore policy.")

    def redact_text(self, text: str | None) -> str:
        if not text:
            return ""
        s = str(text)
        if not self.redaction_enabled:
            return s
        red = self._data["redaction"]
        for name, active in (red.get("builtin_rules") or {}).items():
            if active and name in DEFAULT_REDACTION_PATTERNS:
                pat, repl = DEFAULT_REDACTION_PATTERNS[name]
                s = re.sub(pat, repl, s)
        for term in list(red.get("custom_terms") or []) + _load_shared_privacy_terms():
            if term:
                s = re.sub(re.escape(term), "[REDACTED]", s, flags=re.IGNORECASE)
        for rx in red.get("custom_regexes") or []:
            try:
                s = re.sub(rx, "[REDACTED]", s)
            except re.error:
                continue
        return s

    def redact_hearing_dict(self, item: dict[str, Any]) -> dict[str, Any]:
        if not self.redaction_enabled:
            return dict(item)
        out = dict(item)
        for k in ("title", "notes", "transcript_text", "log_notes_text"):
            if isinstance(out.get(k), str):
                out[k] = self.redact_text(out[k])
        return out

    def summary(self) -> dict[str, Any]:
        return {
            "policy_path": str(self.path),
            "locked": self.locked,
            "locked_at": str(self._data.get("locked_at") or ""),
            "ignore": {k: list(v) for k, v in self._data["ignore"].items()},
            "redaction": {
                "enabled": self.redaction_enabled,
                "redact_filenames": bool(self._data["redaction"].get("redact_filenames", False)),
                "builtin_rules": dict(self._data["redaction"]["builtin_rules"]),
                "custom_terms_count": len(self._data["redaction"].get("custom_terms") or []),
                "custom_regexes_count": len(self._data["redaction"].get("custom_regexes") or []),
            },
        }
