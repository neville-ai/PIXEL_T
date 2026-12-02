"""Deterministic image canonicalization for the PIXEL-T upload path.

Problem addressed (Stage 5.0)
-----------------------------
Before this module every consumer of an uploaded image opened the raw upload
bytes independently:

    ImageValidationService.validate_and_decode_image()  -> verify() + load(), then discarded
    ColonoscopyDomainValidator.validate_bytes()         -> Image.open(...).convert("RGB")
    LLM validator prepare_image_for_llm()               -> Image.open(...).convert("RGB")
    run_pipeline() / run_segmentation() / run_gradcam()  -> Image.open(...).convert("RGB")

Pillow does NOT apply EXIF orientation automatically, so a phone photo with
EXIF Orientation=6 was displayed correctly by the browser preview but analyzed
in a 90-deg rotated orientation by the backend. Non-RGB modes were also handled
implicitly by ``convert("RGB")``: alpha was dropped without compositing, which
lets arbitrary RGB values under transparent pixels influence mucosal/cool
features.

This module produces ONE canonical byte buffer and one canonical RGB image.
All downstream components receive the same buffer, so what the domain
validator inspects is exactly what the model and storage receive.

Deliberate decisions
--------------------
* EXIF orientation is applied once using ``ImageOps.exif_transpose``.
* Transparency is composited over opaque BLACK (0, 0, 0). Transparent means
  "no image data" for a medical capture; black also matches the dark endoscopic
  aperture. Using the raw RGB underneath alpha would invent mucosal/cool
  evidence from invisible designer/tool pixels.
* ICC profiles are NOT color-converted. Mucosal colour and vascular patterns
  are clinically relevant signal, and an implicit profile transform would
  change validator features. When re-encoding is required the profile is not
  copied, so every decoder sees identical device values.
* Plain RGB / orientation=1 uploads are returned byte-for-byte unchanged
  (no re-encode, no quality loss). This keeps the Stage 4.9 evaluation dataset
  bit-identical.
* Model preprocessing (512x512 BILINEAR, ImageNet normalization, TTA) is NOT
  part of this module. Canonicalization happens strictly before it.
"""
from __future__ import annotations

import io
from dataclasses import dataclass

from PIL import Image, ImageOps


@dataclass(frozen=True)
class CanonicalImage:
    """Result of decoding one upload into a single, reusable representation."""

    image: Image.Image
    data: bytes
    mime_type: str
    extension: str
    width: int
    height: int
    reencoded: bool
    source_mode: str
    exif_orientation: int


def _has_transparency(image: Image.Image) -> bool:
    return (
        image.mode in ("RGBA", "LA")
        or (image.mode == "P" and "transparency" in image.info)
    )


def canonicalize_image(file_bytes: bytes, image_format: str) -> CanonicalImage:
    """Decode, orient and normalize one already-verified upload.

    ``image_format`` must be the *detected* format ("JPEG" or "PNG"), not the
    file extension or the declared MIME type.
    """
    fmt = (image_format or "").upper()
    if fmt not in ("JPEG", "PNG"):
        raise ValueError("Only JPEG and PNG uploads can be canonicalized.")

    with Image.open(io.BytesIO(file_bytes)) as raw:
        raw.load()
        try:
            orientation = int(raw.getexif().get(274, 1) or 1)
        except Exception:
            orientation = 1
        oriented = ImageOps.exif_transpose(raw)
        source_mode = oriented.mode

        if _has_transparency(oriented):
            rgba = oriented.convert("RGBA")
            background = Image.new("RGB", rgba.size, (0, 0, 0))
            background.paste(rgba, mask=rgba.getchannel("A"))
            rgb = background
        else:
            rgb = oriented.convert("RGB")
        # Detach from the BytesIO-backed source before the context exits.
        rgb.load()
        rgb = rgb.copy()

    must_reencode = source_mode != "RGB" or orientation not in (1,)
    data = file_bytes
    if must_reencode:
        stream = io.BytesIO()
        if fmt == "JPEG":
            rgb.save(stream, format="JPEG", quality=95, subsampling=0)
        else:
            rgb.save(stream, format="PNG")
        data = stream.getvalue()
        # Re-decode the canonical buffer so ``image`` and ``data`` describe
        # exactly the same pixels for every downstream consumer (JPEG is lossy).
        with Image.open(io.BytesIO(data)) as final:
            rgb = final.convert("RGB").copy()

    return CanonicalImage(
        image=rgb,
        data=data,
        mime_type="image/jpeg" if fmt == "JPEG" else "image/png",
        extension="jpg" if fmt == "JPEG" else "png",
        width=rgb.width,
        height=rgb.height,
        reencoded=must_reencode,
        source_mode=source_mode,
        exif_orientation=orientation,
    )
