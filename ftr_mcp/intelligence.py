"""Local courtroom hearing intelligence: summary gist, smart title, procedural tags & flags.

Uses any running local LLM registered in Roshi Environment / Model Manager
(`https://roshi.env.local/api/v1/models/status` / `https://roshi.models.local/api/v1/status`) when
available, and falls back deterministically to 100% local zero-dependency extractive court heuristics.
"""

from __future__ import annotations

import datetime as dt
import json
import re
import ssl
import time
import urllib.request
from collections import Counter
from pathlib import Path
from typing import Any

from .audio import format_duration_hms
from .policy import PrivacyPolicy
from .vault import HearingsVault

ANALYSIS_FILENAME = "analysis.json"

_STOPWORDS = frozenset(
    {
        "about", "after", "again", "against", "almost", "already", "also", "always", "another",
        "because", "before", "being", "between", "both", "could", "court", "doing", "during",
        "either", "every", "first", "found", "from", "going", "good", "have", "having", "here",
        "honor", "into", "just", "know", "like", "little", "look", "make", "many", "maybe",
        "more", "most", "much", "need", "never", "okay", "only", "other", "over", "please",
        "right", "said", "same", "saying", "should", "some", "something", "still", "such",
        "sure", "take", "tell", "than", "that", "their", "them", "then", "there", "these",
        "they", "thing", "think", "this", "those", "though", "three", "through", "time", "today",
        "told", "under", "until", "very", "want", "well", "were", "what", "when", "where",
        "which", "while", "with", "would", "yeah", "your", "yourself",
    }
)

_FLAG_SPECS: list[dict[str, Any]] = [
    {
        "tag_id": "objection_ruling",
        "label": "Objection / Ruling",
        "severity": "medium",
        "pattern": re.compile(r"\b(objection|sustained|overruled|hearsay|foundation|speculation|relevance|strike)\b", re.I),
    },
    {
        "tag_id": "court_order",
        "label": "Orders & Directives",
        "severity": "medium",
        "pattern": re.compile(r"\b(the\s+court\s+(?:orders|finds|grants|denies|continues)|so\s+ordered|restraining\s+order|custody\s+order|visitation)\b", re.I),
    },
    {
        "tag_id": "sworn_testimony",
        "label": "Sworn Testimony",
        "severity": "info",
        "pattern": re.compile(r"\b(do\s+you\s+(?:solemnly\s+)?swear|under\s+oath|state\s+your\s+(?:full\s+)?name|direct\s+examination|cross-examination)\b", re.I),
    },
    {
        "tag_id": "safety_threats",
        "label": "Safety / Abuse / Contempt",
        "severity": "high",
        "pattern": re.compile(r"\b(domestic\s+violence|threat(?:en|ened|s)?|harass(?:ment|ing)?|contempt|sanctions|violat(?:ed|ing|ion)|police\s+report)\b", re.I),
    },
    {
        "tag_id": "continuance_dates",
        "label": "Continuance / Next Hearing Date",
        "severity": "info",
        "pattern": re.compile(r"\b(next\s+(?:hearing|court)\s+date|continue[ds]?\s+to|set\s+for\s+(?:trial|hearing)|status\s+conference)\b", re.I),
    },
]

_LLM_CACHE: dict[str, Any] = {"ts": 0.0, "llm": None}


def _utc_now_iso() -> str:
    return dt.datetime.now(dt.timezone.utc).replace(microsecond=0).isoformat().replace("+00:00", "Z")


def _extract_llm_json(raw_text: str) -> dict[str, Any] | None:
    text = str(raw_text or "").strip()
    if not text:
        return None
    text = re.sub(r"<think>.*?</think>", "", text, flags=re.S | re.I).strip()
    if text.startswith("```"):
        text = re.sub(r"^```(?:json)?\s*|\s*```$", "", text, flags=re.S).strip()
    try:
        parsed = json.loads(text)
        return parsed if isinstance(parsed, dict) else None
    except Exception:
        pass
    start, end = text.find("{"), text.rfind("}")
    if start != -1 and end > start:
        try:
            parsed = json.loads(text[start : end + 1])
            return parsed if isinstance(parsed, dict) else None
        except Exception:
            return None
    return None


def _is_non_chat_model(inst: dict[str, Any]) -> bool:
    name = " ".join(str(inst.get(k) or "") for k in ("display_name", "model_id", "api_model", "file_path")).lower()
    return any(tok in name for tok in ("codec", "kokoro", "diarization", "parakeet", "whisper", "embed", "rerank"))


def _probe_openai_endpoint(endpoint: str, timeout: float = 0.5) -> dict[str, str] | None:
    ep = str(endpoint or "").rstrip("/")
    if not ep:
        return None
    url = f"{ep}/v1/models" if not ep.endswith("/v1") else f"{ep}/models"
    opener = urllib.request.build_opener(
        urllib.request.ProxyHandler({}),
        urllib.request.HTTPSHandler(context=ssl._create_unverified_context()),
    )
    try:
        with opener.open(url, timeout=timeout) as resp:
            if resp.status != 200:
                return None
            data = json.loads(resp.read().decode("utf-8"))
        for m in (data.get("data") or data.get("models") or []):
            if not isinstance(m, dict):
                continue
            mid = str(m.get("id") or m.get("name") or "").strip()
            if not mid or _is_non_chat_model({"display_name": mid}):
                continue
            return {"endpoint": ep, "model": mid, "display_name": Path(mid).name.removesuffix(".gguf")}
    except Exception:
        return None
    return None


def _discover_running_local_llm() -> dict[str, str] | None:
    now = time.monotonic()
    cached = _LLM_CACHE.get("llm")
    age = now - float(_LLM_CACHE.get("ts") or 0.0)
    if age < 300.0 and cached:
        return cached
    if age < 10.0 and cached is None and float(_LLM_CACHE.get("ts") or 0.0) > 0.0:
        return None

    fast_eps: list[str] = []
    if isinstance(cached, dict) and cached.get("endpoint"):
        fast_eps.append(str(cached["endpoint"]))
    if "http://127.0.0.1:8080" not in fast_eps:
        fast_eps.append("http://127.0.0.1:8080")
    for ep in fast_eps:
        probed = _probe_openai_endpoint(ep, timeout=0.45)
        if probed:
            _LLM_CACHE["ts"] = now
            _LLM_CACHE["llm"] = probed
            return probed

    opener = urllib.request.build_opener(
        urllib.request.ProxyHandler({}),
        urllib.request.HTTPSHandler(context=ssl._create_unverified_context()),
    )
    candidates: list[dict[str, str]] = []
    for url in ("https://roshi.models.local/api/v1/status", "https://roshi.env.local/api/v1/models/status"):
        try:
            with opener.open(url, timeout=4.0) as resp:
                if resp.status != 200:
                    continue
                data = json.loads(resp.read().decode("utf-8"))
        except Exception:
            continue
        for inst in (data.get("managed_instances") or data.get("instances") or []):
            if not isinstance(inst, dict) or _is_non_chat_model(inst):
                continue
            if str(inst.get("status") or "running").lower() in ("stopped", "error", "failed", "exited"):
                continue
            mod = str(inst.get("modality") or "").lower()
            tags = [str(t).lower() for t in (inst.get("task_tags") or [])]
            if mod in ("llm", "chat", "text") or any(t in ("llm", "chat", "summarize") for t in tags):
                ep = str(inst.get("endpoint_url") or inst.get("endpoint") or inst.get("base_url") or "").rstrip("/")
                if ep:
                    candidates.append(
                        {
                            "endpoint": ep,
                            "model": str(inst.get("api_model") or inst.get("model_id") or inst.get("display_name") or "local"),
                            "display_name": str(inst.get("display_name") or inst.get("model_id") or "Local LLM"),
                        }
                    )
        if candidates:
            _LLM_CACHE["ts"] = now
            _LLM_CACHE["llm"] = candidates[0]
            return candidates[0]

    _LLM_CACHE["ts"] = now
    _LLM_CACHE["llm"] = None
    return None


def _try_local_llm_analysis(
    llm: dict[str, str],
    *,
    title: str,
    date_str: str,
    duration_display: str,
    turns_excerpt: str,
) -> dict[str, Any] | None:
    system_prompt = (
        "You are an objective courtroom FTR audio analyst. Return ONLY valid JSON with exact keys:\n"
        '{"suggested_title": "4-10 word descriptive hearing title", '
        '"gist": "2-3 objective sentences summarizing proceedings", '
        '"vibe_and_feel": "1 short sentence describing courtroom pacing and tone", '
        '"sentiment": "Orderly / Routine | Contested / Tense | Sworn Testimony | Urgent / Safety Hearing | Administrative", '
        '"key_points": ["3-5 factual bullet points"], '
        '"action_items": ["rulings, deadlines, or orders issued, or empty list"]}'
    )
    user_prompt = f"Hearing: {title}\nDate: {date_str}\nDuration: {duration_display}\n\nTranscript:\n{turns_excerpt[:6500]}"
    payload = {
        "model": llm["model"],
        "temperature": 0.2,
        "max_tokens": 900,
        "chat_template_kwargs": {"enable_thinking": False},
        "messages": [{"role": "system", "content": system_prompt}, {"role": "user", "content": user_prompt}],
    }
    ep = llm["endpoint"]
    chat_url = ep if ep.endswith("/chat/completions") else (f"{ep}/v1/chat/completions" if not ep.endswith("/v1") else f"{ep}/chat/completions")
    opener = urllib.request.build_opener(
        urllib.request.ProxyHandler({}),
        urllib.request.HTTPSHandler(context=ssl._create_unverified_context()),
    )
    req = urllib.request.Request(chat_url, data=json.dumps(payload).encode("utf-8"), headers={"Content-Type": "application/json"}, method="POST")
    try:
        with opener.open(req, timeout=60.0) as resp:
            body = json.loads(resp.read().decode("utf-8"))
        return _extract_llm_json(str(body["choices"][0]["message"].get("content") or ""))
    except Exception:
        return None


def _top_keywords(text: str, limit: int = 5) -> list[str]:
    counts: Counter[str] = Counter()
    proper: dict[str, str] = {}
    for w in re.findall(r"\b[A-Za-z][A-Za-z'-]{3,20}\b", text):
        if "'" in w:
            continue
        low = w.lower().strip("-")
        if len(low) < 4 or low in _STOPWORDS:
            continue
        counts[low] += 2 if (w[0].isupper() and not w.isupper()) else 1
        if w[0].isupper() and low not in proper:
            proper[low] = w
    return [proper.get(k, k.capitalize()) for k, _ in counts.most_common(limit)]


def _heuristic_analyze(
    *,
    pub: dict[str, Any],
    turns: list[dict[str, Any]],
) -> dict[str, Any]:
    title = str(pub.get("title") or "Court Hearing")
    duration_seconds = float(pub.get("duration_seconds") or 0.0)
    full_text = " ".join(str(t.get("text") or "").strip() for t in turns if str(t.get("text") or "").strip())
    flags: list[dict[str, Any]] = []
    for spec in _FLAG_SPECS:
        evidence: list[dict[str, Any]] = []
        matched: set[str] = set()
        for t in turns:
            txt = str(t.get("text") or "").strip()
            if not txt:
                continue
            hits = spec["pattern"].findall(txt)
            if hits:
                for h in hits:
                    term = h if isinstance(h, str) else next((x for x in h if x), "")
                    if term:
                        matched.add(term.strip().lower())
                if len(evidence) < 3:
                    evidence.append(
                        {
                            "turn_index": t.get("turn_index", 0),
                            "start_ms": int(t.get("start_ms") or 0),
                            "speaker": str(t.get("speaker") or "Speaker"),
                            "quote": txt if len(txt) <= 180 else (txt[:177].rsplit(" ", 1)[0] + "…"),
                        }
                    )
        if evidence:
            flags.append(
                {
                    "tag_id": spec["tag_id"],
                    "label": spec["label"],
                    "severity": spec["severity"],
                    "match_count": len(matched),
                    "terms": sorted(matched)[:6],
                    "evidence": evidence,
                }
            )

    speakers_list = sorted({str(t.get("speaker") or "") for t in turns if str(t.get("speaker") or "").strip()})
    markers = (pub.get("log_notes") or {}).get("markers") or []
    dur_str = format_duration_hms(duration_seconds)

    if any(f["tag_id"] == "safety_threats" for f in flags):
        sentiment = "High-Tension / Safety Issue"
        vibe = "Contested proceeding containing safety, threat, or compliance allegations."
    elif any(f["tag_id"] == "objection_ruling" for f in flags):
        sentiment = "Contested / Evidentiary"
        vibe = f"Active courtroom examination with objections and judicial rulings ({len(turns)} turns, {dur_str})."
    else:
        sentiment = "Orderly / On the Record"
        vibe = f"Structured courtroom record across {pub.get('segment_count', 1)} FTR segment(s) ({dur_str})."

    if turns:
        kws = _top_keywords(full_text, limit=4)
        gist = (
            f"{title} spans {dur_str} across {pub.get('channels_count', 1)} FTR audio channel(s)"
            + (f" and {len(speakers_list)} attributed speaker(s)." if speakers_list else ".")
            + (f" Frequent terms: {', '.join(kws)}." if kws else "")
        )
        key_points = [
            f"[{t.get('start_display') or '00:00:00'}] {t.get('speaker', 'Speaker')}: {str(t.get('text') or '')[:140]}"
            for t in turns[:4]
        ]
    elif markers:
        gist = f"{title} has {len(markers)} clerk log-note marker(s) across {dur_str}; audio is ready for playback or transcription."
        key_points = [f"{m.get('timestamp_raw', '')} {m.get('text', '')}".strip() for m in markers[:5]]
    else:
        gist = f"FTR recording ({dur_str}, {pub.get('channels_count', 1)} channel(s)) ready for multi-channel playback, splitting, and transcription."
        key_points = []

    action_items: list[str] = []
    for fl in flags:
        if fl["tag_id"] in ("court_order", "continuance_dates") and fl["evidence"]:
            action_items.append(fl["evidence"][0]["quote"])

    return {
        "engine": "Local Courtroom Heuristic",
        "suggested_title": title,
        "gist": gist,
        "vibe_and_feel": vibe,
        "sentiment": sentiment,
        "key_points": key_points[:5],
        "action_items": action_items[:5],
        "noteworthy_flags": flags,
        "generated_at": _utc_now_iso(),
    }


def analyze_hearing(
    vault: HearingsVault,
    policy: PrivacyPolicy,
    hearing_id: str,
    *,
    prefer_local_llm: bool = True,
) -> dict[str, Any]:
    """Generate and persist `<hearing_dir>/analysis.json` with gist, tags, and clickable legal flags."""
    from .transcript_editor import load_normalized_transcript

    raw = vault.get_hearing_raw(hearing_id)
    if not raw:
        raise LookupError(f"Hearing {hearing_id!r} not found.")
    pub = vault.get_hearing(hearing_id)
    if not pub:
        raise LookupError(f"Hearing {hearing_id!r} not found.")

    transcript = load_normalized_transcript(vault, raw)
    turns = transcript.get("turns") or []
    result = _heuristic_analyze(pub=pub, turns=turns)

    if prefer_local_llm and turns:
        llm = _discover_running_local_llm()
        if llm:
            excerpt = "\n".join(
                f"[{t.get('start_display') or '00:00:00'}] {t.get('speaker', 'Speaker')}: {t.get('text', '')}"
                for t in turns[:140]
            )
            llm_out = _try_local_llm_analysis(
                llm,
                title=pub["title"],
                date_str=pub.get("date_str", ""),
                duration_display=format_duration_hms(float(pub.get("duration_seconds") or 0.0)),
                turns_excerpt=excerpt,
            )
            if llm_out:
                for key in ("suggested_title", "gist", "vibe_and_feel", "sentiment"):
                    if isinstance(llm_out.get(key), str) and llm_out[key].strip():
                        result[key] = llm_out[key].strip()
                for key in ("key_points", "action_items"):
                    if isinstance(llm_out.get(key), list) and llm_out[key]:
                        result[key] = [str(x).strip() for x in llm_out[key] if str(x).strip()][:5]
                result["engine"] = f"Local LLM ({llm['display_name']})"

    result["suggested_title"] = policy.redact_text(str(result.get("suggested_title") or pub["title"]))
    result["gist"] = policy.redact_text(str(result.get("gist") or ""))
    result["vibe_and_feel"] = policy.redact_text(str(result.get("vibe_and_feel") or ""))
    result["key_points"] = [policy.redact_text(str(p)) for p in (result.get("key_points") or [])]
    result["action_items"] = [policy.redact_text(str(a)) for a in (result.get("action_items") or [])]

    hdir = Path(str(raw.get("hearing_dir") or ""))
    if hdir.is_dir():
        (hdir / ANALYSIS_FILENAME).write_text(json.dumps(result, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")

    return {"status": "ok", "hearing_id": hearing_id, "analysis": result}
