"""Validasi citra kolonoskopi dengan LLM (Gemini) — Semantic Anatomy Validation (Stage 2.2).

Hanya boleh MENAHAN citra (REJECT / UNCERTAIN / ERROR), tidak boleh meloloskan citra yang sudah ditolak gerbang heuristik.
Prinsip fail-closed: jika terjadi error jaringan, timeout, kuota habis, atau respons tidak valid,
citra ditahan (UNCERTAIN_COLONOSCOPY_IMAGE) alih-alih diloloskan diam-diam.

Stage 2.2 — Semantic Anatomy Validation:
- Gemini diminta menentukan wilayah anatomi (colon / cecum / rectum / terminal_ileum / small_intestine / stomach / duodenum / other / unknown).
- Hanya colon, cecum, rectum yang merupakan target domain PIXEL-T (usus besar).
- Terminal ileum, small intestine, stomach, duodenum BUKAN target domain.
- Cecum tetap diterima karena merupakan bagian dari usus besar.
- Struktur respons terkontrol: decision, anatomical_region, is_colonoscopy, confidence, visual_evidence, reason.
- Respons malformed / tidak konsisten / ambigu -> fail-closed (UNCERTAIN/ERROR).

Catatan desain: PIXEL-T sengaja TIDAK memakai validation cache (termasuk cache SHA-256).
Setiap citra divalidasi ulang agar keputusan selalu fail-closed.
"""

# ---------------------------------------------------------------------------
# B5: Konstanta pesan layanan LLM — ubah di SATU tempat ini saja.
# ---------------------------------------------------------------------------
MSG_LLM_SERVICE_ERROR = (
    "Validasi citra belum dapat diselesaikan. Silakan coba lagi beberapa saat."
)

from dataclasses import dataclass, field
import io
import json
import logging
import os
import re
import time
import uuid
from typing import Any, List, Optional, Tuple
from PIL import Image

logger = logging.getLogger(__name__)

# ---------------------------------------------------------------------------
# Anatomy classification constants (Stage 2.2)
# ---------------------------------------------------------------------------
COLON_ANATOMICAL_REGIONS = {"colon", "cecum", "rectum"}
OUT_OF_TARGET_REGIONS = {"terminal_ileum", "small_intestine", "stomach", "duodenum"}
ALLOWED_ANATOMICAL_REGIONS = COLON_ANATOMICAL_REGIONS | OUT_OF_TARGET_REGIONS | {"other", "unknown"}
ALLOWED_DECISIONS = {"PASS", "REJECT", "UNCERTAIN"}


def _candidate_models() -> list[str]:
    """Daftar model Gemini yang dicoba secara berurutan (pola LUCIT _candidate_models).

    Sumber konfigurasi (prioritas):
      1. LLM_VALIDATION_CANDIDATE_MODELS  — daftar koma-terpisah
      2. GEMINI_MODEL                     — model tunggal legacy
      3. Default tetap                   — "gemini-3.8-flash"

    Elemen duplikat dihapus, urutan pertama dipertahankan.
    """
    try:
        from src.config.settings import get_config
        cfg = get_config()
    except Exception:
        cfg = None

    preferred = getattr(cfg, "LLM_VALIDATION_CANDIDATE_MODELS", "").strip() if cfg else ""
    if not preferred:
        primary = (getattr(cfg, "GEMINI_MODEL", "") or "").strip() if cfg else ""
        if not primary:
            primary = os.getenv("GEMINI_MODEL", "gemini-3.8-flash").strip()
        return [primary] if primary else ["gemini-3.8-flash"]

    models: list[str] = []
    for m in preferred.split(","):
        m = m.strip()
        if m and m not in models:
            models.append(m)
    return models if models else ["gemini-3.8-flash"]


# ---------------------------------------------------------------------------
# Prompt: Semantic Anatomy Validation (Stage 2.2)
# ---------------------------------------------------------------------------
PROMPT = """You are a medical-image validator for the PIXEL-T polyp segmentation system (colonoscopy).

Task: Determine whether the image is a colonoscopy image of the LARGE INTESTINE (colon, cecum, or rectum) and classify its anatomical region.

Answer these questions:
1. Is this an endoscopic image?
2. Which anatomical region is shown?
3. Is that region part of the large intestine (colon / cecum / rectum)?
4. What visual evidence supports your decision?

TARGET DOMAIN (accept): colon, cecum, rectum. The cecum is part of the large intestine and must be accepted.

OUT-OF-TARGET (reject): terminal ileum, small intestine (jejunum), stomach, duodenum, and any non-colon organ.

VISUAL ACCEPTANCE RULES ("is_colonoscopy": true) — for ALL colon/cecum/rectum endoscopy, including:
- Normal mucosa WITHOUT polyp AND images WITH polyp or lesion.
- Narrow Band Imaging (NBI) / blue / cyan / chromoendoscopy illumination.
- Grayscale / black-and-white images showing large-intestine lumen or mucosa.
- Photos taken from a monitor displaying colonoscopy (reflections, screen edges allowed).
- Images with overlay, timestamp, annotation, watermark when the large-intestine lumen is still visible.
- Blurry or low-light images when colonoscopy context is still identifiable.

REJECTION RULES ("is_colonoscopy": false) — for all of the following:
- General photos: food, scenery, objects, animals, human faces/bodies.
- Skin, arms, oral cavity, teeth.
- Retina / fundus images.
- Histopathology / microscope slides.
- Radiology: CT, MRI, X-ray, ultrasound, PET.
- Endoscopy of organs OTHER than the large intestine: stomach (gastroscopy), esophagus, duodenum, jejunum, terminal ileum, ENT, bronchoscopy, cystoscopy.
- Documents, screenshots (non-medical), tables, text.

Ignore all text, watermarks, or overlays — focus on the main visual content. Do NOT reject a colonoscopy image solely because of poor visual quality.

Respond ONLY with a single JSON object, no other text:
{
  "decision": "PASS" | "REJECT" | "UNCERTAIN",
  "anatomical_region": "colon" | "cecum" | "rectum" | "terminal_ileum" | "small_intestine" | "stomach" | "duodenum" | "other" | "unknown",
  "is_colonoscopy": true | false,
  "confidence": 0.0-1.0,
  "visual_evidence": ["..."],
  "reason": "..."
}
"""

PROMPT_VERSION = "2026-11-19-v3"


@dataclass
class LlmDecision:
    """Hasil evaluasi domain citra oleh LLM."""
    ok: bool  # True = boleh lanjut ke storage/DB/enqueue
    status: str  # "PASS" | "REJECT" | "UNCERTAIN" | "ERROR"
    image_type: str = ""
    confidence: float = 0.0
    anatomical_region: str = ""
    visual_evidence: List[str] = field(default_factory=list)
    reason: str = ""
    attempts: int = 0  # total percobaan transport yang dilakukan (termasuk retry)
    duration_ms: float = 0.0  # total durasi semua percobaan
    error_category: str = ""  # kategori kegagalan saat status ERROR, bukan secret


def prepare_image_for_llm(image_bytes: bytes, max_side: int = 768) -> Tuple[Image.Image, bytes, str]:
    """Mempersiapkan salinan citra untuk LLM: resize max_side & hapus EXIF/metadata.

    Citra asli pengguna tidak diubah. Menghasilkan salinan JPEG murni tanpa EXIF.
    """
    with Image.open(io.BytesIO(image_bytes)) as pil_img:
        img_rgb = pil_img.convert("RGB")
        w, h = img_rgb.size

        if max(w, h) > max_side:
            scale = max_side / float(max(w, h))
            new_w = max(1, int(round(w * scale)))
            new_h = max(1, int(round(h * scale)))
            img_rgb = img_rgb.resize((new_w, new_h), Image.Resampling.LANCZOS)

        buf = io.BytesIO()
        img_rgb.save(buf, format="JPEG", quality=85)
        sanitized_bytes = buf.getvalue()

        return img_rgb, sanitized_bytes, "image/jpeg"


RESPONSE_SCHEMA = {
    "type": "OBJECT",
    "properties": {
        "decision": {
            "type": "STRING",
            "enum": ["PASS", "REJECT", "UNCERTAIN"],
        },
        "anatomical_region": {
            "type": "STRING",
            "enum": [
                "colon", "cecum", "rectum",
                "terminal_ileum", "small_intestine", "stomach", "duodenum",
                "other", "unknown",
            ],
        },
        "is_colonoscopy": {"type": "BOOLEAN"},
        "confidence": {
            "type": "NUMBER",
            "minimum": 0.0,
            "maximum": 1.0,
        },
        "visual_evidence": {
            "type": "ARRAY",
            "items": {"type": "STRING"},
        },
        "reason": {"type": "STRING"},
    },
    "required": [
        "decision", "anatomical_region", "is_colonoscopy",
        "confidence", "visual_evidence", "reason",
    ],
}


def _call_gemini(client, model_name: str, prompt: str, pil_img: Image.Image, timeout_s: float) -> str:
    """Panggil Gemini API dengan konfigurasi aman dan batas token terukur."""
    from google.genai import types

    cfg = types.GenerateContentConfig(
        response_mime_type="application/json",
        response_schema=RESPONSE_SCHEMA,
        thinking_config=types.ThinkingConfig(thinking_level="low"),
        max_output_tokens=1024,
    )

    response = client.models.generate_content(
        model=model_name,
        contents=[pil_img, prompt],
        config=cfg,
    )

    _SAFETY_REASONS = frozenset({
        "SAFETY", "PROHIBITED_CONTENT", "BLOCKLIST", "SPII",
        "IMAGE_SAFETY", "IMAGE_PROHIBITED_CONTENT",
    })
    if response.candidates:
        fr = getattr(response.candidates[0], "finish_reason", None)
        if fr is not None:
            fr_val = getattr(fr, "value", str(fr))
            if fr_val in _SAFETY_REASONS:
                logger.warning(
                    "llm_validation_blocked category=safety finish_reason=%s", fr_val
                )
            elif fr_val not in ("STOP", "FINISH_REASON_UNSPECIFIED", ""):
                logger.warning(
                    "llm_validation_non_stop finish_reason=%s", fr_val
                )

    return response.text or ""


def _derive_image_type(anatomical_region: str, is_colonoscopy: bool) -> str:
    if anatomical_region in COLON_ANATOMICAL_REGIONS:
        return "colonoscopy"
    if anatomical_region in OUT_OF_TARGET_REGIONS:
        return "other_endoscopy"
    return "other"


# ---------------------------------------------------------------------------
# Stage 4.2 — Klasifikasi kegagalan transport & bounded retry.
# SDK google.genai v3.0.0 sudah dikonfigurasi HttpRetryOptions(attempts=1),
# sehingga retry internal SDK NONAKTIF. Retry tinggal yang dikendalikan di sini,
# dengan maksimum LLM_MAX_ATTEMPTS_PER_CANDIDATE per model (default 2 = 1 retry).
# ---------------------------------------------------------------------------
LLM_MAX_ATTEMPTS_PER_CANDIDATE = 2
LLM_RETRY_BACKOFF_S = 0.5
_TRANSIENT_STATUS_CODES = frozenset({500, 502, 503, 504})


def _classify_provider_error(exc: Exception) -> Tuple[str, bool]:
    """Klasifikasi kegagalan provider -> (kategori, retryable).

    Tidak pernah mencetak API key/token/binary. Kategori (bukan secret):
    - timeout, transport_error, server_error (5xx transient) -> retryable.
    - quota_rate_limit (429), auth_error (401/403), model_error (404),
      client_error (4xx lain), provider_error, unexpected_error -> NOT retryable.
    """
    try:
        import httpx  # type: ignore
        if isinstance(exc, httpx.TimeoutException):
            return "timeout", True
        if isinstance(exc, httpx.TransportError):
            return "transport_error", True
    except ImportError:
        pass
    try:
        from google.genai import errors as genai_errors  # type: ignore
        code = getattr(exc, "code", None)
        if isinstance(exc, genai_errors.ServerError):
            return "server_error", (isinstance(code, int) and code in _TRANSIENT_STATUS_CODES)
        if isinstance(exc, genai_errors.ClientError):
            if code == 429:
                return "quota_rate_limit", False
            if code in (401, 403):
                return "auth_error", False
            if code == 404:
                return "model_error", False
            return "client_error", False
        if isinstance(exc, genai_errors.APIError):
            return "provider_error", False
    except ImportError:
        pass
    return "unexpected_error", False


def validate_with_llm(
    image_bytes: bytes,
    mime_type: str = "image/jpeg",
    client: Optional[Any] = None,
    model_name: str = "gemini-3.8-flash",
    min_confidence: float = 0.80,
    timeout_s: float = 30.0,
    api_key: Optional[str] = None,
) -> LlmDecision:
    """Evaluasi apakah citra adalah kolonoskopi menggunakan LLM (Gemini).

    Fail-closed: Segala bentuk kegagalan teknis (timeout, auth, quota, parse error)
    menghasilkan status 'ERROR' (ok=False) untuk menahan citra, bukan meloloskannya.

    Tidak ada cache (termasuk cache SHA-256): setiap validasi menjalankan LLM.
    Fallback kandidat model berurutan dan robust JSON parsing tetap dipakai.

    Stage 2.2: respons Gemini harus memiliki struktur terkontrol (decision,
    anatomical_region, is_colonoscopy, confidence, visual_evidence, reason).
    Respons malformed / tidak konsisten / ambigu -> fail-closed.
    """
    # 1. Inisialisasi Klien atau Periksa Kunci Terlebih Dahulu (Fail-closed)
    active_client = client
    if active_client is None:
        resolved_key = api_key if api_key is not None else os.getenv("GEMINI_API_KEY", "").strip()
        if not resolved_key:
            logger.warning("llm_validation_error request_id=none category=config_error: GEMINI_API_KEY is not configured or empty (fail-closed)")
            return LlmDecision(ok=False, status="ERROR", error_category="config_error")

        # Stage 5: client construction must also fail closed. Previously an
        # exception here (invalid key format, SDK/transport init failure)
        # escaped this function and surfaced as an HTTP 500, which the frontend
        # cannot distinguish from a user-image problem. Map it to the same
        # fail-closed ERROR contract as any other provider failure.
        try:
            from google import genai
            from google.genai import types

            active_client = genai.Client(
                api_key=resolved_key,
                http_options=types.HttpOptions(
                    retry_options=types.HttpRetryOptions(attempts=1),
                    timeout=int(timeout_s * 1000),
                ),
            )
        except Exception as exc:
            logger.error(
                "llm_validation_error request_id=none category=config_error "
                "client_init_type=%s (fail-closed)",
                type(exc).__name__,
            )
            return LlmDecision(ok=False, status="ERROR", error_category="config_error")

    # Identifikasi request untuk observability (tidak mengandung secret/gambar).
    request_id = uuid.uuid4().hex[:12]
    total_start = time.perf_counter()
    total_attempts = 0

    try:
        # 3. Resolve candidate model list from config
        candidates = _candidate_models()
        if model_name and model_name not in candidates:
            candidates = [model_name] + candidates

        last_error: Optional[Exception] = None
        last_category: str = ""
        used_model = candidates[0] if candidates else "gemini-3.8-flash"
        raw_text = ""

        # 4. Try each candidate model in sequence (LUCIT fallback pattern).
        # Stage 4.2/4.3: bounded retry global maksimal LLM_MAX_ATTEMPTS_PER_CANDIDATE
        # (2) request per gambar. Kegagalan permanen (auth/config/kuota/model)
        # tidak diulang; auth error menghentikan seluruh candidate (kunci sama).
        succeeded = False
        for candidate in candidates:
            if total_attempts >= LLM_MAX_ATTEMPTS_PER_CANDIDATE:
                break
            for attempt_no in range(1, LLM_MAX_ATTEMPTS_PER_CANDIDATE + 1):
                if total_attempts >= LLM_MAX_ATTEMPTS_PER_CANDIDATE:
                    break
                total_attempts += 1
                attempt_start = time.perf_counter()
                try:
                    pil_img_for_call, _, _ = prepare_image_for_llm(image_bytes, max_side=768)
                    raw_text = _call_gemini(active_client, candidate, PROMPT, pil_img_for_call, timeout_s)
                    used_model = candidate
                    succeeded = True
                    break

                except Exception as exc:
                    last_error = exc
                    last_category, retryable = _classify_provider_error(exc)
                    attempt_ms = (time.perf_counter() - attempt_start) * 1000.0
                    logger.warning(
                        "llm_attempt_failed request_id=%s model=%s attempt=%d category=%s error=%s http_code=%s duration_ms=%.1f",
                        request_id, candidate, attempt_no, last_category, type(exc).__name__,
                        getattr(exc, "code", None), attempt_ms,
                    )
                    if not retryable or attempt_no >= LLM_MAX_ATTEMPTS_PER_CANDIDATE:
                        break
                    time.sleep(LLM_RETRY_BACKOFF_S)
            if succeeded:
                break
            # Auth error: kunci sama untuk semua candidate -> hentikan.
            if last_category in ("auth_error", "config_error"):
                break

        if not succeeded:
            total_ms = (time.perf_counter() - total_start) * 1000.0
            logger.error(
                "llm_all_candidates_failed request_id=%s last_error=%s category=%s attempts=%d duration_ms=%.1f",
                request_id, type(last_error).__name__ if last_error else "none", last_category,
                total_attempts, total_ms,
            )
            return LlmDecision(
                ok=False,
                status="ERROR",
                attempts=total_attempts,
                duration_ms=total_ms,
                error_category=last_category,
            )

        # 5. Robust JSON Parsing (Adaptasi pola LUCIT regex matching)
        text_to_parse = raw_text.strip()
        match = re.search(r"\{.*\}", text_to_parse, re.DOTALL)
        if match:
            text_to_parse = match.group(0)
        else:
            text_to_parse = re.sub(r"^```(?:json)?\s*", "", text_to_parse)
            text_to_parse = re.sub(r"\s*```$", "", text_to_parse)

        data = json.loads(text_to_parse)

        if not isinstance(data, dict):
            raise ValueError("Respons Gemini bukan objek JSON")

        # 6. Validasi struktur terkontrol (Stage 2.2)
        required_fields = [
            "decision", "anatomical_region", "is_colonoscopy",
            "confidence", "visual_evidence", "reason",
        ]
        for rf in required_fields:
            if rf not in data:
                raise ValueError(f"Field wajib hilang dari respons JSON: {rf}")

        decision_val = str(data["decision"]).strip().upper()
        if decision_val not in ALLOWED_DECISIONS:
            raise ValueError(f"decision tidak valid: {decision_val!r}")

        anatomical_region = str(data["anatomical_region"]).strip().lower()
        if anatomical_region not in ALLOWED_ANATOMICAL_REGIONS:
            raise ValueError(f"anatomical_region tidak valid: {anatomical_region!r}")

        is_col = data["is_colonoscopy"]
        if not isinstance(is_col, bool):
            raise ValueError("is_colonoscopy harus bernilai boolean")

        conf_val = data["confidence"]
        conf = float(conf_val)
        if not (0.0 <= conf <= 1.0):
            raise ValueError("confidence harus berada dalam rentang [0.0, 1.0]")

        visual_evidence_raw = data["visual_evidence"]
        if not isinstance(visual_evidence_raw, list):
            raise ValueError("visual_evidence harus berupa array")
        if not all(isinstance(x, str) for x in visual_evidence_raw):
            raise ValueError("visual_evidence harus berupa array string")
        visual_evidence = [str(x).strip() for x in visual_evidence_raw]

        reason = str(data["reason"]).strip()

        # 7. Konsistensi decision <-> is_colonoscopy <-> anatomical_region
        if decision_val == "PASS":
            if not is_col:
                raise ValueError("Inkonsistensi: PASS memerlukan is_colonoscopy=true")
            if anatomical_region not in COLON_ANATOMICAL_REGIONS:
                raise ValueError(
                    f"Inkonsistensi: PASS memerlukan wilayah colon/cecum/rectum, "
                    f"didapat {anatomical_region!r}"
                )
        if decision_val == "REJECT":
            if is_col and anatomical_region in COLON_ANATOMICAL_REGIONS:
                raise ValueError(
                    "Inkonsistensi: REJECT tidak boleh menargetkan kolonoskopi "
                    "colon/cecum/rectum yang terverifikasi"
                )

    except Exception as exc:
        total_ms = (time.perf_counter() - total_start) * 1000.0
        logger.warning(
            "llm_validation_error request_id=%s type=%s category=response_invalid attempts=%d duration_ms=%.1f",
            request_id, type(exc).__name__, total_attempts, total_ms,
        )
        return LlmDecision(
            ok=False,
            status="ERROR",
            attempts=total_attempts,
            duration_ms=total_ms,
            error_category="response_invalid",
        )

    # 8. Keputusan domain (ACCEPT vs REJECT vs UNCERTAIN)
    image_type = _derive_image_type(anatomical_region, is_col)

    if decision_val == "UNCERTAIN":
        status = "UNCERTAIN"
    elif decision_val == "REJECT":
        status = "REJECT"
    else:  # PASS
        # Stage 5: a PASS with sub-threshold confidence means the model saw
        # large-intestine anatomy but is not sure enough. That is a *quality /
        # confidence* uncertainty, not proof that the image is "not
        # colonoscopy". Mapping it to REJECT falsely told users a real
        # colonoscopy was invalid (notably cecum). Keep it fail-closed as
        # UNCERTAIN instead; the 0.80 threshold itself is unchanged.
        status = "PASS" if conf >= min_confidence else "UNCERTAIN"

    ok = (status == "PASS")
    total_ms = (time.perf_counter() - total_start) * 1000.0

    decision = LlmDecision(
        ok=ok,
        status=status,
        image_type=image_type,
        confidence=conf,
        anatomical_region=anatomical_region,
        visual_evidence=visual_evidence,
        reason=reason,
        attempts=total_attempts,
        duration_ms=total_ms,
    )

    logger.info(
        "llm_validation_ok request_id=%s model=%s status=%s confidence=%.4f "
        "anatomical_region=%s attempts=%d duration_ms=%.1f",
        request_id, used_model, decision.status, decision.confidence,
        decision.anatomical_region, total_attempts, total_ms,
    )
    return decision