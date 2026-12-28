"""Checks whether a configured LLM actually supports image (vision) inputs.

Detection order (fastest & most authoritative first):
1. Thread-safe in-memory TTL cache keyed by ``(normalized_base_url, model)``.
2. Provider metadata:
   - Ollama ``POST /api/show`` (checks ``capabilities``, ``model_info``, ``projector_info``, ``details.families``).
   - OpenAI-compatible ``GET /models`` (OpenRouter ``architecture.input_modalities`` / ``modality``,
     generic ``input_modalities``, ``modalities``, ``supports_vision``, ``capabilities``).
3. Tiny 32×32 solid-red PNG probe (only when metadata does not declare image support).
   Transient errors (429/5xx/timeouts) return ``capable=None`` so a healthy vision model
   is never misclassified as text-only during a brief outage.
"""
from __future__ import annotations

import base64
import io
import logging
import threading
import time
from dataclasses import dataclass
from typing import Any

import httpx
from PIL import Image

from app.ai.providers.openai_compat import _build_headers, normalize_base_url

logger = logging.getLogger(__name__)

_CACHE_LOCK = threading.Lock()
_CACHE_TTL_DEFINITE_S = 86400.0  # 24 hours (also persisted in SQLite app_settings)
_CACHE_TTL_UNKNOWN_S = 30.0      # 30 seconds for transient/unknown
_CAP_CACHE: dict[tuple[str, str], tuple[float, ImageCapabilityResult]] = {}
_PERSIST_SETTING_KEY = "vision_capability_cache"


def _load_persisted_entry(key: tuple[str, str]) -> ImageCapabilityResult | None:
    try:
        import json as _json

        from app.database.session import get_session_factory
        from app.models.system import AppSetting

        with get_session_factory()() as db:
            row = db.query(AppSetting).filter(AppSetting.key == _PERSIST_SETTING_KEY).first()
            if not row or not row.value_json:
                return None
            data = _json.loads(row.value_json)
            if not isinstance(data, dict):
                return None
            entry = data.get(f"{key[0]}||{key[1]}")
            if not isinstance(entry, dict) or entry.get("capable") not in (True, False):
                return None
            if float(entry.get("expires_at") or 0) <= time.time():
                return None
            return ImageCapabilityResult(
                capable=bool(entry["capable"]),
                source=str(entry.get("source") or "persisted"),
                reason=str(entry.get("reason") or "Cached image capability verdict"),
            )
    except Exception:
        return None


def _persist_entry(key: tuple[str, str], res: ImageCapabilityResult) -> None:
    if res.capable is None:
        return
    try:
        import json as _json

        from app.database.session import get_session_factory
        from app.models.system import AppSetting

        with get_session_factory()() as db:
            row = db.query(AppSetting).filter(AppSetting.key == _PERSIST_SETTING_KEY).first()
            data = {}
            if row and row.value_json:
                loaded = _json.loads(row.value_json)
                if isinstance(loaded, dict):
                    data = loaded
            data[f"{key[0]}||{key[1]}"] = {
                "capable": bool(res.capable),
                "source": res.source,
                "reason": res.reason,
                "expires_at": time.time() + _CACHE_TTL_DEFINITE_S,
            }
            payload = _json.dumps(data)
            if row:
                row.value_json = payload
            else:
                db.add(AppSetting(key=_PERSIST_SETTING_KEY, value_json=payload))
            db.commit()
    except Exception:
        pass


def _clear_persisted_entries(norm_url: str | None = None, norm_model: str | None = None) -> None:
    try:
        import json as _json

        from app.database.session import get_session_factory
        from app.models.system import AppSetting

        with get_session_factory()() as db:
            row = db.query(AppSetting).filter(AppSetting.key == _PERSIST_SETTING_KEY).first()
            if not row or not row.value_json:
                return
            if norm_url is None and norm_model is None:
                row.value_json = "{}"
                db.commit()
                return
            data = _json.loads(row.value_json)
            if not isinstance(data, dict):
                return
            kept = {}
            for k, v in data.items():
                parts = k.split("||", 1)
                if len(parts) != 2:
                    continue
                if (norm_url is None or parts[0] == norm_url) and (norm_model is None or parts[1] == norm_model):
                    continue
                kept[k] = v
            row.value_json = _json.dumps(kept)
            db.commit()
    except Exception:
        pass

_VISION_FAMILIES = (
    "clip",
    "mllama",
    "qwen2vl",
    "qwen25vl",
    "qwen3vl",
    "gemma3",
    "llava",
    "pixtral",
    "vision",
    "vl",
    "internvl",
    "minicpmv",
)

_IMAGE_UNSUPPORTED_PHRASES = (
    "does not support image",
    "doesn't support image",
    "not support image",
    "no image support",
    "image input not supported",
    "images are not supported",
    "image not supported",
    "not multimodal",
    "not a vision model",
    "does not support vision",
    "vision is not supported",
    "vision not supported",
    "text-only model",
    "text only model",
    "only supports text",
    "cannot process image",
)

_REFUSAL_PHRASES = (
    "cannot see",
    "can't see",
    "cannot view",
    "can't view",
    "unable to view",
    "unable to see",
    "don't have vision",
    "do not have vision",
    "do not support image",
    "does not support image",
    "text-only",
    "text only",
    "no access to image",
    "cannot analyze image",
    "can't analyze image",
    "cannot inspect image",
    "as an ai language model",
)

_RED_WORDS = ("red", "crimson", "scarlet", "vermilion")
_RED_PNG_B64_CACHE: str | None = None


@dataclass(frozen=True)
class ImageCapabilityResult:
    capable: bool | None  # True=vision, False=text-only, None=unknown (transient)
    source: str           # ollama_show | models_metadata | image_probe | runtime | transient_error
    reason: str


def _cache_key(base_url: str, model: str) -> tuple[str, str]:
    return (normalize_base_url(base_url).lower(), (model or "").strip().lower())


def invalidate_image_capability_cache(
    base_url: str | None = None,
    model: str | None = None,
) -> None:
    norm_url = normalize_base_url(base_url or "").lower() if base_url else None
    norm_model = (model or "").strip().lower() if model else None
    with _CACHE_LOCK:
        if base_url is None and model is None:
            _CAP_CACHE.clear()
        else:
            to_remove = [
                k
                for k in _CAP_CACHE
                if (norm_url is None or k[0] == norm_url) and (norm_model is None or k[1] == norm_model)
            ]
            for k in to_remove:
                _CAP_CACHE.pop(k, None)
    _clear_persisted_entries(norm_url, norm_model)


def mark_model_image_capability(
    base_url: str,
    model: str,
    *,
    capable: bool,
    reason: str,
    source: str = "runtime",
) -> None:
    res = ImageCapabilityResult(capable=capable, source=source, reason=reason)
    key = _cache_key(base_url, model)
    with _CACHE_LOCK:
        _CAP_CACHE[key] = (time.monotonic() + _CACHE_TTL_DEFINITE_S, res)
    _persist_entry(key, res)


def _store_cache(base_url: str, model: str, res: ImageCapabilityResult) -> ImageCapabilityResult:
    ttl = _CACHE_TTL_DEFINITE_S if res.capable is not None else _CACHE_TTL_UNKNOWN_S
    key = _cache_key(base_url, model)
    with _CACHE_LOCK:
        _CAP_CACHE[key] = (time.monotonic() + ttl, res)
    if res.capable is not None:
        _persist_entry(key, res)
    return res


def _get_red_png_b64() -> str:
    global _RED_PNG_B64_CACHE
    if _RED_PNG_B64_CACHE is None:
        img = Image.new("RGB", (32, 32), color=(255, 0, 0))
        buf = io.BytesIO()
        img.save(buf, format="PNG")
        _RED_PNG_B64_CACHE = base64.b64encode(buf.getvalue()).decode("ascii")
    return _RED_PNG_B64_CACHE


def _is_ollama_endpoint(base_url: str, provider_type: str | None) -> bool:
    return (provider_type or "").lower() == "ollama" or ":11434" in (base_url or "")


def _ollama_origin(base_url: str) -> str:
    clean = normalize_base_url(base_url)
    for suffix in ("/api/chat", "/api/show", "/v1"):
        if clean.endswith(suffix):
            clean = clean[: -len(suffix)].rstrip("/")
            break
    return clean


def is_image_unsupported_error(status_code: int, raw_text: str) -> bool:
    """Returns True when an HTTP error explicitly indicates the model rejects image inputs."""
    if status_code not in (400, 415, 422):
        return False
    low = (raw_text or "").lower()
    if any(p in low for p in _IMAGE_UNSUPPORTED_PHRASES):
        return True
    if "image_url" in low and any(
        w in low for w in ("invalid", "unsupported", "unknown", "not allowed", "unrecognized", "unexpected")
    ):
        return True
    if "content" in low and any(
        w in low for w in ("must be a string", "expected string", "string, got array", "expected a string")
    ):
        return True
    return False


def _inspect_ollama_show(
    *,
    base_url: str,
    api_key: str | None,
    model: str,
    timeout_seconds: float,
) -> ImageCapabilityResult | None:
    origin = _ollama_origin(base_url)
    endpoint = f"{origin}/api/show"
    headers = _build_headers(api_key, "ollama")
    timeout = httpx.Timeout(timeout_seconds, connect=5.0)
    try:
        with httpx.Client(timeout=timeout) as client:
            resp = client.post(endpoint, headers=headers, json={"name": model})
            if resp.status_code in (400, 404):
                resp = client.post(endpoint, headers=headers, json={"model": model})
            if resp.status_code >= 400:
                return None
            data = resp.json()
    except Exception as exc:
        logger.debug("Ollama /api/show check failed for %s: %s", model, exc)
        return None

    caps = data.get("capabilities")
    if isinstance(caps, list) and caps:
        lowered = {str(c).strip().lower() for c in caps}
        if "vision" in lowered:
            return ImageCapabilityResult(
                capable=True,
                source="ollama_show",
                reason="Ollama reports 'vision' capability",
            )
        return ImageCapabilityResult(
            capable=False,
            source="ollama_show",
            reason=f"Ollama reports capabilities {sorted(lowered)} (no 'vision')",
        )

    # Older Ollama versions without `capabilities` list
    projector_info = data.get("projector_info")
    if projector_info:
        return ImageCapabilityResult(
            capable=True,
            source="ollama_show",
            reason="Ollama projector weights detected (vision model)",
        )

    model_info = data.get("model_info")
    if isinstance(model_info, dict) and model_info:
        for key in model_info.keys():
            kl = str(key).lower()
            if ".vision." in kl or kl.startswith("clip.") or ".mm." in kl:
                return ImageCapabilityResult(
                    capable=True,
                    source="ollama_show",
                    reason="Ollama vision encoder metadata detected",
                )

    details = data.get("details")
    families = details.get("families") if isinstance(details, dict) else None
    if isinstance(families, list) and families:
        fam_low = [str(f).lower() for f in families]
        if any(any(vf in f for vf in _VISION_FAMILIES) for f in fam_low):
            return ImageCapabilityResult(
                capable=True,
                source="ollama_show",
                reason=f"Ollama vision family detected ({', '.join(families)})",
            )
        return ImageCapabilityResult(
            capable=False,
            source="ollama_show",
            reason=f"Ollama model families ({', '.join(families)}) show no vision encoder",
        )
    return None


def _extract_capability_from_model_obj(item: dict[str, Any]) -> ImageCapabilityResult | None:
    arch = item.get("architecture") if isinstance(item.get("architecture"), dict) else {}

    # OpenRouter & spec-compliant input_modalities
    input_mods = arch.get("input_modalities") or item.get("input_modalities")
    if isinstance(input_mods, list) and input_mods:
        lowered = {str(m).strip().lower() for m in input_mods}
        if "image" in lowered or "vision" in lowered:
            return ImageCapabilityResult(
                capable=True,
                source="models_metadata",
                reason=f"Model metadata input_modalities includes image ({sorted(lowered)})",
            )
        return ImageCapabilityResult(
            capable=False,
            source="models_metadata",
            reason=f"Model metadata input_modalities is text-only ({sorted(lowered)})",
        )

    # Generic modality string e.g. "text+image->text" or "text->text"
    modality = arch.get("modality") or item.get("modality")
    if isinstance(modality, str) and modality.strip():
        left = modality.lower().split("->")[0]
        if "image" in left or "vision" in left:
            return ImageCapabilityResult(
                capable=True,
                source="models_metadata",
                reason=f"Model modality supports image input ({modality})",
            )
        return ImageCapabilityResult(
            capable=False,
            source="models_metadata",
            reason=f"Model modality is text-only ({modality})",
        )

    # Generic modalities list
    mods = item.get("modalities")
    if isinstance(mods, list) and mods:
        lowered = {str(m).strip().lower() for m in mods}
        if "image" in lowered or "vision" in lowered:
            return ImageCapabilityResult(
                capable=True,
                source="models_metadata",
                reason=f"Model metadata lists image modality ({sorted(lowered)})",
            )
        return ImageCapabilityResult(
            capable=False,
            source="models_metadata",
            reason=f"Model metadata lists text-only modalities ({sorted(lowered)})",
        )

    # Explicit boolean flags exposed by some gateways (LiteLLM, vLLM, custom)
    for flag in ("supports_vision", "vision", "multimodal"):
        if isinstance(item.get(flag), bool):
            val = bool(item[flag])
            return ImageCapabilityResult(
                capable=val,
                source="models_metadata",
                reason=f"Model metadata reports {flag}={val}",
            )

    caps = item.get("capabilities")
    if isinstance(caps, dict):
        for flag in ("vision", "image_input", "images", "multimodal"):
            if isinstance(caps.get(flag), bool):
                val = bool(caps[flag])
                return ImageCapabilityResult(
                    capable=val,
                    source="models_metadata",
                    reason=f"Model capabilities report {flag}={val}",
                )
    elif isinstance(caps, list) and caps:
        lowered = {str(c).strip().lower() for c in caps}
        if "vision" in lowered or "image" in lowered:
            return ImageCapabilityResult(
                capable=True,
                source="models_metadata",
                reason=f"Model capabilities include vision ({sorted(lowered)})",
            )
    return None


def _inspect_models_metadata(
    *,
    base_url: str,
    api_key: str | None,
    provider_type: str,
    model: str,
    timeout_seconds: float,
) -> ImageCapabilityResult | None:
    endpoint = f"{normalize_base_url(base_url)}/models"
    headers = _build_headers(api_key, provider_type)
    timeout = httpx.Timeout(timeout_seconds, connect=5.0)
    try:
        with httpx.Client(timeout=timeout) as client:
            resp = client.get(endpoint, headers=headers)
            if resp.status_code >= 400:
                return None
            payload = resp.json()
    except Exception as exc:
        logger.debug("/models capability lookup failed for %s (%s): %s", model, base_url, exc)
        return None

    items = payload.get("data") or payload.get("models") or []
    if not isinstance(items, list):
        return None
    target = model.strip().lower()
    for item in items:
        if not isinstance(item, dict):
            continue
        mid = str(item.get("id") or item.get("name") or "").strip().lower()
        if mid == target:
            return _extract_capability_from_model_obj(item)
    return None


def _run_tiny_image_probe(
    *,
    base_url: str,
    api_key: str | None,
    provider_type: str,
    model: str,
    timeout_seconds: float,
) -> ImageCapabilityResult:
    """Sends a 32×32 solid red PNG asking for its single color."""
    endpoint = f"{normalize_base_url(base_url)}/chat/completions"
    headers = _build_headers(api_key, provider_type)
    b64 = _get_red_png_b64()
    payload: dict[str, Any] = {
        "model": model,
        "temperature": 0,
        "max_tokens": 24,
        "reasoning_effort": "none",
        "messages": [
            {
                "role": "user",
                "content": [
                    {
                        "type": "text",
                        "text": "What single color fills this image? Reply with one word only.",
                    },
                    {
                        "type": "image_url",
                        "image_url": {"url": f"data:image/png;base64,{b64}"},
                    },
                ],
            }
        ],
    }

    timeout = httpx.Timeout(timeout_seconds, connect=6.0)
    try:
        with httpx.Client(timeout=timeout) as client:
            for attempt in range(2):
                resp = client.post(endpoint, headers=headers, json=payload)
                if resp.status_code >= 400:
                    raw = resp.text or ""
                    low = raw.lower()
                    if (
                        attempt == 0
                        and resp.status_code in (400, 422)
                        and "reasoning_effort" in payload
                        and any(t in low for t in ("reasoning", "unknown", "unrecognized", "extra"))
                    ):
                        payload.pop("reasoning_effort", None)
                        continue
                    if is_image_unsupported_error(resp.status_code, raw):
                        return ImageCapabilityResult(
                            capable=False,
                            source="image_probe",
                            reason=f"Provider rejected image input (HTTP {resp.status_code})",
                        )
                    return ImageCapabilityResult(
                        capable=None,
                        source="transient_error",
                        reason=f"Image probe inconclusive (HTTP {resp.status_code})",
                    )

                data = resp.json()
                choices = data.get("choices") or []
                if not choices:
                    return ImageCapabilityResult(
                        capable=None,
                        source="transient_error",
                        reason="Image probe returned no choices",
                    )
                msg = choices[0].get("message") or {}
                raw_content = msg.get("content", "")
                if isinstance(raw_content, list):
                    text = " ".join(
                        str(part.get("text", "")) for part in raw_content if isinstance(part, dict)
                    ).strip()
                else:
                    text = str(raw_content or "").strip()
                low_text = text.lower()
                if not low_text and (msg.get("reasoning_content") or msg.get("reasoning")):
                    return ImageCapabilityResult(
                        capable=None,
                        source="transient_error",
                        reason="Reasoning model spent probe tokens thinking without answering",
                    )
                if any(p in low_text for p in _REFUSAL_PHRASES):
                    return ImageCapabilityResult(
                        capable=False,
                        source="image_probe",
                        reason="Model stated it cannot process images",
                    )
                if any(w in low_text for w in _RED_WORDS):
                    return ImageCapabilityResult(
                        capable=True,
                        source="image_probe",
                        reason="Model correctly identified the test image color",
                    )
                return ImageCapabilityResult(
                    capable=False,
                    source="image_probe",
                    reason=f"Model did not perceive the test image (replied: '{text[:40]}')",
                )
    except httpx.TimeoutException:
        return ImageCapabilityResult(
            capable=None,
            source="transient_error",
            reason=f"Image capability probe timed out after {int(timeout_seconds)}s",
        )
    except httpx.HTTPError as exc:
        detail = str(exc).strip() or type(exc).__name__
        return ImageCapabilityResult(
            capable=None,
            source="transient_error",
            reason=f"Image capability probe failed to connect: {detail}",
        )
    except Exception as exc:
        detail = str(exc).strip() or type(exc).__name__
        return ImageCapabilityResult(
            capable=None,
            source="transient_error",
            reason=f"Image capability probe error: {detail}",
        )

    return ImageCapabilityResult(
        capable=None,
        source="transient_error",
        reason="Image capability probe inconclusive",
    )


def check_model_image_capability(
    *,
    base_url: str,
    api_key: str | None,
    model: str,
    provider_type: str = "openai_compatible",
    timeout_seconds: float = 12.0,
    force_refresh: bool = False,
) -> ImageCapabilityResult:
    """Checks whether ``model`` on ``base_url`` supports image/vision input."""
    if not model or not base_url:
        return ImageCapabilityResult(
            capable=False,
            source="models_metadata",
            reason="No model or endpoint configured",
        )

    key = _cache_key(base_url, model)
    if not force_refresh:
        with _CACHE_LOCK:
            cached = _CAP_CACHE.get(key)
            if cached and cached[0] > time.monotonic():
                return cached[1]
        persisted = _load_persisted_entry(key)
        if persisted is not None:
            with _CACHE_LOCK:
                _CAP_CACHE[key] = (time.monotonic() + _CACHE_TTL_DEFINITE_S, persisted)
            return persisted

    # 1. Ollama authoritative local inspection (zero inference cost)
    if _is_ollama_endpoint(base_url, provider_type):
        ollama_res = _inspect_ollama_show(
            base_url=base_url,
            api_key=api_key,
            model=model,
            timeout_seconds=min(timeout_seconds, 8.0),
        )
        if ollama_res is not None:
            return _store_cache(base_url, model, ollama_res)
        # If Ollama /api/show was unreachable or lacked details, skip slow blind probe
        return _store_cache(
            base_url,
            model,
            ImageCapabilityResult(
                capable=None,
                source="transient_error",
                reason="Could not verify Ollama model capabilities via /api/show",
            ),
        )

    # 2. Authoritative /models metadata (OpenRouter, gateways, LiteLLM, vLLM)
    meta_res = _inspect_models_metadata(
        base_url=base_url,
        api_key=api_key,
        provider_type=provider_type,
        model=model,
        timeout_seconds=min(timeout_seconds, 8.0),
    )
    if meta_res is not None:
        return _store_cache(base_url, model, meta_res)

    # 3. Tiny solid-red PNG probe when endpoint metadata didn't declare modalities
    probe_res = _run_tiny_image_probe(
        base_url=base_url,
        api_key=api_key,
        provider_type=provider_type,
        model=model,
        timeout_seconds=timeout_seconds,
    )
    return _store_cache(base_url, model, probe_res)
