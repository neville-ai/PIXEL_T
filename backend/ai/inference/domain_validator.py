"""Algorithmic domain validation for colonoscopy images in PIXEL-T.

Ensures only endoscopic colonoscopy images (both normal mucosa and polyp lesions)
proceed to the U-Net + ResNet50 segmentation pipeline. Non-colonoscopy inputs
(e.g., human faces, food, animals, landscapes, vehicles, documents, text screenshots,
and non-endoscopic medical images) are rejected or flagged as uncertain prior to
model inference.
"""

from __future__ import annotations

import io
from dataclasses import dataclass, field
from enum import Enum
from typing import Dict, List

import cv2
import numpy as np
from PIL import Image


class DomainDecision(str, Enum):
    """Three-state validation outcome for incoming images."""
    ACCEPT = "ACCEPT"
    REJECT = "REJECT"
    UNCERTAIN = "UNCERTAIN"


@dataclass(frozen=True)
class DomainValidationResult:
    """Detailed result of domain validation."""
    decision: DomainDecision
    confidence: float
    reasons: List[str]
    metrics: Dict[str, float]
    message: str


class ColonoscopyDomainValidator:
    """Multi-feature domain validator for colonoscopy endoscopic images.

    Candidate 2 Configuration (verified on calibration set calib):
    - Canonical scale 256 for Hough line detection (decouples resolution correlation).
    - Threshold G5 warm = 12.0 (extreme cutoff with smooth confidence penalty).
    - Grayscale / achromatic check (G4) routes to UNCERTAIN with educational guidance,
      except for strongly structured grayscale colonoscopy-like frames (lumen gradient,
      fold texture, specular glint) which Stage 3.8 can safely ACCEPT on Layer 1.
    - Special-spectrum (NBI / bile-stained) colonoscopy with moderate mucosal evidence
      and structural lumen/fold evidence can ACCEPT on Layer 1 instead of always
      escalating to Layer 2.
    - Neutral clinical messaging without non-medical object claims.
    Reference: docs/audit/01_tindak_lanjut_fase_b.md

    Evaluates:
    1. Active tissue region (endoscopic circular aperture / vignetting detection).
    2. Mucosal chromaticity concordance in CIE L*a*b* and HSV color spaces.
    3. Cool-hue penalty (detecting blue/cyan/green).
    4. Achromaticity / grayscale check (detecting monochrome images).
    5. High-frequency rectilinear edge density on canonical scale 256.
    6. Luminance & saturation distribution (detecting underexposure or extreme washout).
    """

    def __init__(
        self,
        min_width: int = 150,
        min_height: int = 150,
        max_aspect_ratio: float = 2.8,
        mucosal_accept_threshold: float = 0.55,
        mucosal_reject_threshold: float = 0.32,
        cool_hue_reject_threshold: float = 0.30,
        straight_edge_reject_threshold: float = 1.0,
        straight_edge_warm_threshold: float = 12.0,
        min_chroma_threshold: float = 10.0,
        min_saturation_threshold: float = 0.10,
        min_luminance_threshold: float = 0.18,
        norm_scale: int = 256,
        # Stage 3.8: special-spectrum (NBI / bile-stained) rescue path.
        special_spectrum_mucosa_floor: float = 0.10,
        special_spectrum_chroma_ceiling: float = 16.0,
        special_spectrum_saturation_ceiling: float = 0.30,
        special_spectrum_line_min: float = 0.5,
        special_spectrum_glint_min: float = 0.0001,
        # Stage 3.8: structured grayscale colonoscopy rescue path.
        grayscale_structural_ccr_min: float = 2.0,
        grayscale_structural_glint_min: float = 0.0001,
        # Stage 4.8: inverted-illumination + cool-hue non-endoscopic rejection.
        inverted_cool_ccr_reject_threshold: float = 0.95,
        # Stage 4.9: limited-field-of-view rescue with extreme axial aperture evidence.
        limited_field_active_max: float = 0.45,
        limited_field_ccr_min: float = 1000.0,
        limited_field_mucosa_min: float = 0.85,
        limited_field_std_min: float = 60.0,
        limited_field_cool_max: float = 0.05,
        limited_field_line_max: float = 2.0,
    ):
        self.min_width = min_width
        self.min_height = min_height
        self.max_aspect_ratio = max_aspect_ratio
        self.mucosal_accept_threshold = mucosal_accept_threshold
        self.mucosal_reject_threshold = mucosal_reject_threshold
        self.cool_hue_reject_threshold = cool_hue_reject_threshold
        self.straight_edge_reject_threshold = straight_edge_reject_threshold
        self.straight_edge_warm_threshold = straight_edge_warm_threshold
        self.min_chroma_threshold = min_chroma_threshold
        self.min_saturation_threshold = min_saturation_threshold
        self.min_luminance_threshold = min_luminance_threshold
        self.norm_scale = norm_scale
        self.special_spectrum_mucosa_floor = special_spectrum_mucosa_floor
        self.special_spectrum_chroma_ceiling = special_spectrum_chroma_ceiling
        self.special_spectrum_saturation_ceiling = special_spectrum_saturation_ceiling
        self.special_spectrum_line_min = special_spectrum_line_min
        self.special_spectrum_glint_min = special_spectrum_glint_min
        self.grayscale_structural_ccr_min = grayscale_structural_ccr_min
        self.grayscale_structural_glint_min = grayscale_structural_glint_min
        self.inverted_cool_ccr_reject_threshold = inverted_cool_ccr_reject_threshold
        self.limited_field_active_max = limited_field_active_max
        self.limited_field_ccr_min = limited_field_ccr_min
        self.limited_field_mucosa_min = limited_field_mucosa_min
        self.limited_field_std_min = limited_field_std_min
        self.limited_field_cool_max = limited_field_cool_max
        self.limited_field_line_max = limited_field_line_max

    def validate_bytes(self, image_bytes: bytes) -> DomainValidationResult:
        """Validate raw image bytes."""
        try:
            with Image.open(io.BytesIO(image_bytes)) as pil_img:
                return self.validate_image(pil_img)
        except Exception as exc:
            return DomainValidationResult(
                decision=DomainDecision.REJECT,
                confidence=0.0,
                reasons=[f"File decoding error: {str(exc)}"],
                metrics={},
                message="Citra tidak sesuai dengan karakteristik citra kolonoskopi. Silakan unggah citra kolonoskopi yang valid.",
            )

    def validate_image(self, image: Image.Image) -> DomainValidationResult:
        """Validate a decoded PIL Image object."""
        width, height = image.size
        reasons: List[str] = []
        metrics: Dict[str, float] = {
            "width": float(width),
            "height": float(height),
        }

        # 1. Technical dimension and aspect ratio checks
        if width < self.min_width or height < self.min_height:
            return DomainValidationResult(
                decision=DomainDecision.REJECT,
                confidence=0.0,
                reasons=[f"Dimensi citra terlalu kecil ({width}x{height} px, min {self.min_width}x{self.min_height} px)"],
                metrics=metrics,
                message="Citra tidak sesuai dengan karakteristik citra kolonoskopi. Silakan unggah citra kolonoskopi yang valid.",
            )

        aspect_ratio = max(width / height, height / width)
        metrics["aspect_ratio"] = float(aspect_ratio)
        if aspect_ratio > self.max_aspect_ratio:
            return DomainValidationResult(
                decision=DomainDecision.REJECT,
                confidence=0.0,
                reasons=[f"Rasio aspek tidak wajar untuk citra medis ({aspect_ratio:.2f}:1)"],
                metrics=metrics,
                message="Citra tidak sesuai dengan karakteristik citra kolonoskopi. Silakan unggah citra kolonoskopi yang valid.",
            )

        # Convert to numpy RGB
        rgb = np.asarray(image.convert("RGB"), dtype=np.uint8)
        gray = cv2.cvtColor(rgb, cv2.COLOR_RGB2GRAY)
        hsv = cv2.cvtColor(rgb, cv2.COLOR_RGB2HSV)
        lab = cv2.cvtColor(rgb, cv2.COLOR_RGB2LAB)

        # 2. Active tissue detection (exclude dark endoscopic circular border)
        active_mask = gray > 18
        active_pixels = int(np.sum(active_mask))
        total_pixels = width * height
        active_ratio = active_pixels / total_pixels
        metrics["active_ratio"] = float(active_ratio)

        if active_pixels < (total_pixels * 0.25):
            return DomainValidationResult(
                decision=DomainDecision.REJECT,
                confidence=0.0,
                reasons=[f"Area aktif citra terlalu kecil ({active_ratio*100:.1f}%), didominasi latar gelap non-medis."],
                metrics=metrics,
                message="Citra tidak sesuai dengan karakteristik citra kolonoskopi. Silakan unggah citra kolonoskopi yang valid.",
            )

        h_chan = hsv[:, :, 0]
        s_chan = hsv[:, :, 1]
        v_chan = hsv[:, :, 2]
        a_chan = lab[:, :, 1]
        b_chan = lab[:, :, 2]

        # 3. Saturation and Chroma
        mean_v = float(np.mean(v_chan[active_mask])) / 255.0
        std_v = float(np.std(v_chan[active_mask]))
        mean_s = float(np.mean(s_chan[active_mask])) / 255.0
        a_dev = a_chan[active_mask].astype(np.float32) - 128.0
        b_dev = b_chan[active_mask].astype(np.float32) - 128.0
        mean_chroma = float(np.mean(np.sqrt(a_dev**2 + b_dev**2)))
        metrics["mean_luminance"] = mean_v
        metrics["std_luminance"] = std_v
        metrics["mean_saturation"] = mean_s
        metrics["mean_chroma"] = mean_chroma

        # 4. Mucosal chromaticity concordance
        # HSV: Hue in warm mucosal band: [0..22] or [160..180], with moderate S and V
        warm_hue_mask = ((h_chan <= 22) | (h_chan >= 160)) & (s_chan >= 28) & (v_chan >= 28)
        # Lab: positive a* (red/pink, a >= 134) and positive b* (warm yellow, b >= 130)
        lab_mucosal_mask = (a_chan >= 134) & (b_chan >= 130)
        mucosal_mask = (warm_hue_mask | lab_mucosal_mask) & active_mask
        mucosal_ratio = float(np.sum(mucosal_mask)) / active_pixels
        metrics["mucosal_ratio"] = mucosal_ratio

        # 5. Cool hue penalty (blue/cyan/green)
        cool_mask = ((h_chan >= 36) & (h_chan <= 140)) & (s_chan >= 35) & (v_chan >= 30) & active_mask
        cool_ratio = float(np.sum(cool_mask)) / active_pixels
        metrics["cool_ratio"] = cool_ratio

        # 6. Straight line / rectilinear edge density (Hough transform) on canonical 256 scale
        # Normalized canonical resolution (shortest side = 256) eliminates resolution dependency
        # (Pearson r reduced from +0.2896 to +0.0404, p=0.651). Calibration reference: docs/audit/01_tindak_lanjut_fase_b.md
        min_dim = min(width, height)
        scale = float(self.norm_scale) / float(min_dim)
        w_n = max(1, int(round(width * scale)))
        h_n = max(1, int(round(height * scale)))
        interp = cv2.INTER_AREA if scale < 1.0 else cv2.INTER_LINEAR
        gray_n = cv2.resize(gray, (w_n, h_n), interpolation=interp)
        edges = cv2.Canny(gray_n, 50, 150)
        lines = cv2.HoughLinesP(edges, 1, np.pi / 180, threshold=40, minLineLength=25, maxLineGap=8)
        line_count = len(lines) if lines is not None else 0
        line_density = (line_count * 25.0) / (2.0 * (w_n + h_n))
        metrics["line_density"] = float(line_density)

        # 7. Specular glint (endoscope light reflection on wet mucosa)
        glint_mask = (v_chan >= 240) & (s_chan <= 45) & active_mask
        glint_ratio = float(np.sum(glint_mask)) / active_pixels
        metrics["glint_ratio"] = glint_ratio

        # 8. Peripheral vignetting / endoscopic illumination gradient (center vs corner luminance)
        h_g, w_g = gray.shape
        c_h, c_w = max(1, h_g // 8), max(1, w_g // 8)
        corners = [gray[0:c_h, 0:c_w], gray[0:c_h, -c_w:], gray[-c_h:, 0:c_w], gray[-c_h:, -c_w:]]
        corner_mean = float(np.mean([np.mean(c) for c in corners]))
        center = gray[h_g // 4 : 3 * h_g // 4, w_g // 4 : 3 * w_g // 4]
        center_mean = float(np.mean(center))
        center_corner_ratio = center_mean / (corner_mean + 1e-5)
        metrics["center_corner_ratio"] = float(center_corner_ratio)

        # --- Decision Gates ---
        # 1. Non-endoscopic extreme cool hue rejection (outdoor, blue documents, blue clothes)
        # Rejects when cool ratio is extreme (> 0.70) with virtually zero mucosal tissue (< 0.05).
        if cool_ratio > 0.70 and mucosal_ratio < 0.05:
            reasons.append(f"Dominasi warna non-endoskopi (cool ratio {cool_ratio*100:.1f}%).")
            return DomainValidationResult(
                decision=DomainDecision.REJECT,
                confidence=0.10,
                reasons=reasons,
                metrics=metrics,
                message="Citra tidak sesuai dengan karakteristik citra kolonoskopi. Silakan unggah citra kolonoskopi yang valid.",
            )

        # Stage 6 — flat rectilinear warm surface is not an endoscopic lumen.
        # This is the Stage 4.6 food-like flat-surface guard, moved BEFORE the
        # hyper-chroma, achromatic and inversion gates. Those gates used to
        # return UNCERTAIN first, masking a conjunction that is already strong
        # enough to REJECT. No threshold is changed and no condition is added:
        # line>9.0, mucosa>=0.55, ccr<3.0 are exactly the Stage 4.6 values.
        # Evidence (290-image set): 0/191 accepted positives have
        # line_density>9.0 (max 8.932); 5 negative images (line 9.0-16.4,
        # ccr 0.44-1.09, mucosa 0.63-0.93) were UNCERTAIN only because this
        # guard was unreachable. The NBI/special-spectrum rescue requires
        # mucosa < 0.55, so it cannot overlap this guard.
        if (
            line_density > 9.0
            and mucosal_ratio >= self.mucosal_accept_threshold
            and center_corner_ratio < 3.0
        ):
            reasons.append(
                f"Kepadatan garis lurus tinggi ({line_density:.2f}) pada permukaan datar "
                f"(ccr={center_corner_ratio:.2f}) - kemungkinan foto non-endoskopi."
            )
            return DomainValidationResult(
                decision=DomainDecision.REJECT,
                confidence=0.15,
                reasons=reasons,
                metrics=metrics,
                message="Citra tidak sesuai dengan karakteristik citra kolonoskopi. Silakan unggah citra kolonoskopi yang valid.",
            )

        # 2. Hyper-chroma / extreme saturation check (retina funduscopy, neon/artificial non-medical objects)
        if mean_chroma > 75.0:
            reasons.append(f"Kromatisitas sangat ekstrem ({mean_chroma:.1f}) di luar batas jaringan kolonoskopi manusia.")
            return DomainValidationResult(
                decision=DomainDecision.REJECT,
                confidence=0.15,
                reasons=reasons,
                metrics=metrics,
                message="Citra tidak sesuai dengan karakteristik citra kolonoskopi. Silakan unggah citra kolonoskopi yang valid.",
            )
        if mean_chroma > 55.0 or mean_s > 0.83:
            reasons.append(
                f"Kroma ({mean_chroma:.1f}) atau saturasi ({mean_s:.2f}) tinggi di luar rentang kolonoskopi standar, "
                "memerlukan verifikasi sekunder."
            )
            return DomainValidationResult(
                decision=DomainDecision.UNCERTAIN,
                confidence=0.45,
                reasons=reasons,
                metrics=metrics,
                message="Sistem mendeteksi saturasi warna di luar rentang standar. Memerlukan verifikasi lanjutan.",
            )

        # 3a. Grayscale / achromatic check (G4) — dipindahkan ke SEBELUM gate inversi
        #     agar citra grayscale murni diklasifikasikan sebagai achromatic (bukan
        #     salah dilabeli sebagai inversi iluminasi). Murni hitam-putih tanpa
        #     bukti struktur rongga tetap UNCERTAIN untuk verifikasi sekunder.
        #     Stage 3.8: citra grayscale dengan bukti struktur rongga yang kuat
        #     (gradien tengah/sudut >= 2.0, kepadatan garis rendah <= 1.0, refleksi
        #     spekulatif terdeteksi, kontras pencahayaan cukup, area aktif cukup)
        #     dapat diterima Layer 1; web upload tetap melewati Layer 2 saat LLM
        #     diaktifkan, sehingga citra non-kolonoskopi grayscale masih diverifikasi.
        achromatic_gate = (
            mean_chroma < self.min_chroma_threshold
            or mean_s < self.min_saturation_threshold
        )
        if achromatic_gate:
            truly_achromatic = (
                mean_chroma < self.min_chroma_threshold
                and mean_s < self.min_saturation_threshold
            )
            grayscale_lumen_evidence = (
                truly_achromatic
                and center_corner_ratio >= self.grayscale_structural_ccr_min
                and line_density <= self.straight_edge_reject_threshold
                and glint_ratio >= self.grayscale_structural_glint_min
                and std_v >= 8.5
                and mean_v >= self.min_luminance_threshold
                and active_ratio >= 0.45
                and cool_ratio < self.cool_hue_reject_threshold
            )
            if grayscale_lumen_evidence:
                reasons.append(
                    f"Citra monokromatik dengan struktur rongga/refleksi yang konsisten "
                    f"(rasio tengah/sudut={center_corner_ratio:.2f}, garis={line_density:.3f})."
                )
                return DomainValidationResult(
                    decision=DomainDecision.ACCEPT,
                    confidence=0.65,
                    reasons=reasons,
                    metrics=metrics,
                    message="Citra teridentifikasi sebagai citra kolonoskopi yang valid.",
                )
            # Stage 6 — achromatic lit page / screen is not tissue.
            # The glint mask (V>=240, S<=45) covers near-white unsaturated
            # pixels. A real grayscale colonoscopy has specular glints but
            # never a majority-white field: across all 191 accepted positives
            # glint_ratio <= 0.229 (grayscale positives <= 0.071), whereas the
            # 12 achromatic document/screenshot negatives that reach this
            # branch have glint_ratio >= 0.627 (median 0.90). The grayscale
            # rescue above is checked first, so structured grayscale
            # colonoscopy keeps its ACCEPT path. No threshold is relaxed:
            # this only turns a previously-vague UNCERTAIN into a definite
            # REJECT when the evidence is already unambiguous.
            if glint_ratio >= 0.30 and mucosal_ratio < 0.15:
                reasons.append(
                    f"Bidang akromatik didominasi piksel putih (glint {glint_ratio*100:.1f}%) "
                    f"tanpa jaringan mukosa (mukosa {mucosal_ratio*100:.1f}%) - "
                    f"halaman/layar, bukan rongga endoskopi."
                )
                return DomainValidationResult(
                    decision=DomainDecision.REJECT,
                    confidence=0.15,
                    reasons=reasons,
                    metrics=metrics,
                    message="Citra tidak sesuai dengan karakteristik citra kolonoskopi. Silakan unggah citra kolonoskopi yang valid.",
                )
            reasons.append(f"Citra monokromatik / akromatik (chroma {mean_chroma:.1f}, saturasi {mean_s:.2f}).")
            return DomainValidationResult(
                decision=DomainDecision.UNCERTAIN,
                confidence=0.40,
                reasons=reasons,
                metrics=metrics,
                message="Citra tampak hitam-putih. Sistem memerlukan verifikasi sekunder.",
            )

        # 3b. Inverted endoscopic illumination gradient (center darker than corners — flat/macro non-endoscopic lighting).
        #     Ambang 0.99 (bukan 1.00): rasio pada rentang noise (0.99 <= ccr < 1.00)
        #     adalah artefak overlay/text/gradien tipis pada kolonoskopi valid, bukan
        #     inversi sungguhan. Bukti pada kalibrasi: kolomoskopi valid (timestamp/OSD)
        #     ccr=0.9993; negatif tertinggi dengan ccr<1.00 adalah 0.986; tidak ada
        #     positif dengan ccr<1.00. Oleh karena 0.986 < 0.99 <= 0.9993, ambang 0.99
        #     memisahkan artefak ringan dari inversi nyata.
        #     Bukti mukosa saja tidak cukup untuk membedakan (skin069/merah-organik
        #     memiliki muc>=0.8), sehingga magnitudo gradien (ccr) tetap menjadi pemisah
        #     yang dapat diandalkan untuk kasus ber-mukosa tinggi.
        #
        #     Gate inversi tidak menutupi bukti negatif yang lebih kuat: jika mukosa
        #     masih di bawah ambang ACCEPT, bukti mukosa/warna/garis di gate yang lebih
        #     spesifik (mucosal reject, cool hue, line density) harus menentukan
        #     keputusan REJECT/UNCERTAIN, bukan gate inversi.
        weak_mucosal_evidence = mucosal_ratio < self.mucosal_accept_threshold
        if center_corner_ratio < 0.99 and not weak_mucosal_evidence:
            reasons.append(f"Inversi gradien iluminasi endoskopik (rasio tengah/sudut={center_corner_ratio:.2f} < 0.99).")
            return DomainValidationResult(
                decision=DomainDecision.UNCERTAIN,
                confidence=0.45,
                reasons=reasons,
                metrics=metrics,
                message="Distribusi pencahayaan tidak menunjukkan karakteristik rongga endoskopi. Memerlukan verifikasi lanjutan.",
            )

        # 3b-2. Stage 4.8 — Inverted illumination + cool hue + weak mucosa => REJECT.
        # Endoscopes illuminate axially from the scope tip, so valid colonoscopy
        # frames have center_corner_ratio >= 1 (bright center). An inverted gradient
        # (center darker than corners, ccr < 0.95) combined with a cool-dominant hue
        # and no strong mucosal evidence describes a photographed scene (outdoor
        # animal/fur on grass, blue document, lit room), NOT NBI colonoscopy —
        # genuine NBI frames keep axial illumination (ccr >= 1) and/or strong mucosa.
        #
        # Evidence (calibration + frozen holdout, stage46_eval.csv):
        #   - 0 / 190 positive ACCEPT frames match cool>0.30 AND ccr<0.95:
        #       the only 2 warm-independent cool positives have ccr=2.58/2.92;
        #       the only low-ccr positive has ccr=1.054 with cool=0.038.
        #   - 5 true negatives match (dokumen_screenshot, orang_ruangan, medis_lain):
        #       ccr in [0.656, 0.896], cool in [0.603, 0.999]; 2 were UNCERTAIN.
        #   - Synthetic animal (test_animal_rejected): cool=0.612, ccr=0.718,
        #       muc=0.388 -> previously UNCERTAIN via the cool-hue gate.
        # Preservation: mild overlay inversion (ccr=0.9993) stays above 0.95;
        # strong inversion with HIGH mucosa is handled by gate 3b above (UNCERTAIN);
        # special-spectrum NBI rescue below requires ccr >= 1.0 and is untouched.
        # REJECT (not UNCERTAIN) is safe here: fail-closed is strengthened, and no
        # Layer-2 rescue can turn a photographed scene into an accepted analysis.
        if (
            cool_ratio > self.cool_hue_reject_threshold
            and center_corner_ratio < self.inverted_cool_ccr_reject_threshold
            and mucosal_ratio < self.mucosal_accept_threshold
        ):
            reasons.append(
                f"Iluminasi terinversi (rasio tengah/sudut={center_corner_ratio:.2f}) "
                f"dengan rona dingin ({cool_ratio*100:.1f}%) dan mukosa lemah "
                f"({mucosal_ratio*100:.1f}%) - bukan pencahayaan aksial endoskopi."
            )
            return DomainValidationResult(
                decision=DomainDecision.REJECT,
                confidence=0.15,
                reasons=reasons,
                metrics=metrics,
                message="Citra tidak sesuai dengan karakteristik citra kolonoskopi. Silakan unggah citra kolonoskopi yang valid.",
            )

        # 3c. Special-spectrum (NBI / bile-stained) colonoscopy with structural evidence.
        #     A narrow subset of valid colonoscopy frames has moderate mucosal colour,
        #     low chroma/saturation, cool hue, visible folds (line density), specular
        #     glint, and a normal (center brighter than corners) lumen gradient.
        #     Those frames previously always became UNCERTAIN at the cool-hue/line
        #     gates even though the web two-layer flow would confirm them again.
        #     Extreme cool dominance, absent glint, flat lighting, rectilinear
        #     documents, and flat red surfaces still keep their fail-closed paths.
        special_spectrum_evidence = (
            self.special_spectrum_mucosa_floor <= mucosal_ratio < self.mucosal_accept_threshold
            and self.cool_hue_reject_threshold <= cool_ratio < 0.70
            and mean_chroma < self.special_spectrum_chroma_ceiling
            and mean_s < self.special_spectrum_saturation_ceiling
            and line_density >= self.special_spectrum_line_min
            and glint_ratio >= self.special_spectrum_glint_min
            and mean_v >= self.min_luminance_threshold
            and std_v >= 8.5
            and active_ratio >= 0.45
            and center_corner_ratio >= 1.0
        )
        if special_spectrum_evidence:
            reasons.append(
                f"Spektrum khusus / NBI dengan struktur rongga dan mukosa sedang "
                f"(mukosa {mucosal_ratio*100:.1f}%, cool {cool_ratio*100:.1f}%)."
            )
            return DomainValidationResult(
                decision=DomainDecision.ACCEPT,
                confidence=0.65,
                reasons=reasons,
                metrics=metrics,
                message="Citra teridentifikasi sebagai citra kolonoskopi yang valid.",
            )

        # 4. Straight line / rectilinear edge density on non-mucosal images (documents, text tables).
        # Exemption: elevated cool_ratio (>= cool_hue_reject_threshold) suggests NBI / special
        # illumination colonoscopy where bile/stain colours skew the line detector — route to UNCERTAIN
        # so the secondary LLM gate can confirm instead of hard-rejecting a valid colonoscopy.
        if line_density > self.straight_edge_reject_threshold and mucosal_ratio < self.mucosal_accept_threshold:
            if cool_ratio >= self.cool_hue_reject_threshold:
                reasons.append(
                    f"Kepadatan garis tinggi ({line_density:.3f}) dengan spektrum khusus (cool {cool_ratio*100:.1f}%) "
                    f"— kemungkinan kolonoskopi NBI / bile-stained, perlu verifikasi sekunder."
                )
                return DomainValidationResult(
                    decision=DomainDecision.UNCERTAIN,
                    confidence=0.50,
                    reasons=reasons,
                    metrics=metrics,
                    message="Sistem mendeteksi kemungkinan pencitraan spektrum khusus. Memerlukan verifikasi lanjutan.",
                )
            reasons.append(f"Kepadatan garis lurus tinggi ({line_density:.3f}) dengan mukosa rendah ({mucosal_ratio*100:.1f}%).")
            return DomainValidationResult(
                decision=DomainDecision.REJECT,
                confidence=0.15,
                reasons=reasons,
                metrics=metrics,
                message="Citra tidak sesuai dengan karakteristik citra kolonoskopi. Silakan unggah citra kolonoskopi yang valid.",
            )

        # Extreme line density cutoff on warm mucosal tissue.
        if line_density > self.straight_edge_warm_threshold and mucosal_ratio > self.mucosal_accept_threshold:
            reasons.append(f"Kepadatan garis lurus sangat tinggi ({line_density:.2f}) pada area bermukosa.")
            return DomainValidationResult(
                decision=DomainDecision.REJECT,
                confidence=0.15,
                reasons=reasons,
                metrics=metrics,
                message="Citra tidak sesuai dengan karakteristik citra kolonoskopi. Silakan unggah citra kolonoskopi yang valid.",
            )

        # Catatan: pemeriksaan grayscale/achromatic (G4) kini dilakukan lebih awal,
        # sebelum gate inversi (lihat blok 3a di atas), agar citra monokromatik tidak
        # salah diklasifikasikan sebagai inversi iluminasi.

        # 4. Mucosal chromaticity rejection
        # If mucosal ratio is below threshold, but cool ratio is elevated (potential NBI/cyan colonoscopy),
        # route to UNCERTAIN rather than hard REJECT so secondary LLM verification can confirm.
        if mucosal_ratio < self.mucosal_reject_threshold:
            if cool_ratio > self.cool_hue_reject_threshold:
                reasons.append(f"Pencahayaan spektrum khusus / NBI (cool ratio {cool_ratio*100:.1f}%, mukosa {mucosal_ratio*100:.1f}%).")
                return DomainValidationResult(
                    decision=DomainDecision.UNCERTAIN,
                    confidence=0.50,
                    reasons=reasons,
                    metrics=metrics,
                    message="Sistem mendeteksi kemungkinan pencitraan spektrum khusus. Memerlukan verifikasi lanjutan.",
                )
            reasons.append(f"Kesesuaian kromatisitas mukosa sangat rendah ({mucosal_ratio*100:.1f}%).")
            return DomainValidationResult(
                decision=DomainDecision.REJECT,
                confidence=0.20,
                reasons=reasons,
                metrics=metrics,
                message="Citra tidak sesuai dengan karakteristik citra kolonoskopi. Silakan unggah citra kolonoskopi yang valid.",
            )

        # 5. Elevated cool hue with moderate mucosal -> UNCERTAIN (NBI / cyan colonoscopy)
        if cool_ratio > self.cool_hue_reject_threshold:
            reasons.append(f"Dominasi rona dingin ({cool_ratio*100:.1f}%), kemungkinan pencitraan NBI / spektrum khusus.")
            return DomainValidationResult(
                decision=DomainDecision.UNCERTAIN,
                confidence=0.50,
                reasons=reasons,
                metrics=metrics,
                message="Sistem mendeteksi kemungkinan pencitraan spektrum khusus. Memerlukan verifikasi lanjutan.",
            )

        # 6. Flat uniform red surface check (original, preserved).
        if std_v < 8.5 and glint_ratio < 0.0001:
            reasons.append(f"Pencahayaan seragam datar (std_v={std_v:.1f}) tanpa gradien rongga lumen.")
            return DomainValidationResult(
                decision=DomainDecision.UNCERTAIN,
                confidence=0.45,
                reasons=reasons,
                metrics=metrics,
                message="Sistem tidak dapat memastikan bahwa citra ini adalah kolonoskopi. Silakan unggah citra yang lebih jelas.",
            )

        # Stage 4.6 — Flat bright medical image guard (general mucosal path only).
        # Citra medis datar (radiologi/foto medis non-endoskopi) memiliki tekstur
        # rendah (std_v rendah), gradien iluminasi sangat datar (ccr ~1.0), dan
        # luminans tinggi (cuci). Bukti:
        #   - medis download: std=9.25, ccr=1.03, lum=0.90
        #   - positif dengan ccr<1.2: images(12) std=34.8 lum=0.87 ccr=1.15;
        #     images(20) std=42.1 lum=0.68 ccr=1.05 (std>15, lum<0.85 -> aman)
        #   - sintetis (polyp/normal/vignetting): std 7-11 tetapi ccr>=1.12 atau
        #     lum<=0.80 -> tidak terdampak.
        # Kondisi tiga AND menjaga margin: tidak ada positif yang memenuhi ketiganya.
        if (
            std_v < 12.0
            and center_corner_ratio < 1.1
            and mean_v > 0.85
        ):
            reasons.append(
                f"Citra datar dan terang (std_v={std_v:.1f}, ccr={center_corner_ratio:.2f}, "
                f"lum={mean_v:.2f}) - kemungkinan citra medis non-endoskopi."
            )
            return DomainValidationResult(
                decision=DomainDecision.UNCERTAIN,
                confidence=0.45,
                reasons=reasons,
                metrics=metrics,
                message="Sistem tidak dapat memastikan bahwa citra ini adalah kolonoskopi. Silakan unggah citra yang lebih jelas.",
            )

        # --- Lighting / Ambiguity Assessment ---
        if mean_v < self.min_luminance_threshold:
            reasons.append(f"Pencahayaan sangat rendah (luminance {mean_v:.2f}).")
            return DomainValidationResult(
                decision=DomainDecision.UNCERTAIN,
                confidence=0.48,
                reasons=reasons,
                metrics=metrics,
                message="Sistem tidak dapat memastikan bahwa citra ini adalah kolonoskopi. Silakan unggah citra yang lebih jelas.",
            )

        if mucosal_ratio < self.mucosal_accept_threshold:
            reasons.append(f"Kesesuaian mukosa berada pada batas ambang marjinal ({mucosal_ratio*100:.1f}%).")
            return DomainValidationResult(
                decision=DomainDecision.UNCERTAIN,
                confidence=0.52,
                reasons=reasons,
                metrics=metrics,
                message="Sistem tidak dapat memastikan bahwa citra ini adalah kolonoskopi. Silakan unggah citra yang lebih jelas.",
            )

        # Stage 4.9 — Limited field of view WITH extreme axial-aperture evidence.
        # A low active_ratio alone only means a small lit field; it is NOT proof of a
        # non-endoscopic photograph. When the active region itself carries unmistakable
        # endoscopic evidence (near-black corners from the scope aperture -> ccr >= 1000,
        # strong mucosa, high local contrast, no cool/rectilinear artefact), the small
        # field is a capture limitation rather than a domain violation.
        #
        # Thresholds derived from CALIBRATION only (stage48_compare.csv, n=192 calib):
        #   - calib positives: ccr min 1.054, two extreme-aperture frames at
        #     16,229.5 and 13,163,230; in_vivo_blur/calib/images (21).jpg has
        #     active=0.483, ccr=1.3e7, mucosa=0.941, std=75.8, line=0.49.
        #   - calib negatives: max ccr = 163.4; ZERO negatives have ccr >= 1000.
        #     The one low-active negative (orang_ruangan/images (50).jpg) has
        #     active=0.367 but ccr=7.57 — no axial aperture.
        #   - The full evidence conjunction matches ONLY positives across all
        #     290 images (1 calib + 1 holdout), never a negative.
        # The frozen holdout is used for verification only, never for tuning.
        # This gate does not lower the active_ratio threshold: it only lets a frame
        # reach the normal composite-confidence decision when independent axial
        # aperture + mucosal + contrast evidence is present.
        limited_field_axial_evidence = (
            active_ratio < self.limited_field_active_max
            and center_corner_ratio >= self.limited_field_ccr_min
            and mucosal_ratio >= self.limited_field_mucosa_min
            and std_v >= self.limited_field_std_min
            and cool_ratio < self.limited_field_cool_max
            and line_density <= self.limited_field_line_max
        )
        if limited_field_axial_evidence:
            reasons.append(
                f"Area aktif terbatas ({active_ratio*100:.1f}%) tetapi aperture aksial endoskopi "
                f"terdeteksi (ccr={center_corner_ratio:.0f}) dengan mukosa kuat "
                f"({mucosal_ratio*100:.1f}%) dan kontras tinggi (std={std_v:.1f}) - "
                f"batas bidang pandang, bukan bukti non-endoskopi."
            )

        # Limited active field check (detecting non-endoscopic cropped subjects/people with large dark backgrounds)
        if active_ratio < self.limited_field_active_max and not limited_field_axial_evidence:
            reasons.append(
                f"Area aktif rendah ({active_ratio*100:.1f}%) - bidang pandang / area aktif "
                f"tidak memadai untuk keputusan Layer 1; bukan bukti non-endoskopi."
            )
            return DomainValidationResult(
                decision=DomainDecision.UNCERTAIN,
                confidence=0.42,
                reasons=reasons,
                metrics=metrics,
                message="Area aktif citra terbatas. Sistem memerlukan verifikasi lanjutan.",
            )

        # Stage 4.4 — Ambiguous non-colon endoscopy guard (general mucosal path only).
        # Citra endoskopi non-kolon (mis. ileum/cecum) dapat memiliki kromatisitas
        # mukosa tinggi, area aktif tinggi, tetapi gradien iluminasi (center-corner
        # ratio) yang lebih lemah dibanding kolonoskopi asli. Bukti empiris
        # (calibration + holdout, 190 positif ACCEPT tidak terdampak):
        #   - 11 sampel negatif (6 calib + 5 holdout) memiliki
        #     mean_saturation > 0.634, active_ratio > 0.827, dan
        #     center_corner_ratio <= 5.527.
        #   - 0 dari 190 positif ACCEPT dengan sat > 0.634 & active > 0.827
        #     memiliki ccr < 5.619 (margin ~0.09).
        # Eskalasi ke UNCERTAIN (-> Layer 2, fail-closed) alih-alih ACCEPT.
        # Jalur NBI (special-spectrum) dan grayscale struktural tidak terpengaruh
        # karena sudah return lebih awal.
        if (
            mucosal_ratio >= self.mucosal_accept_threshold
            and mean_s > 0.634
            and active_ratio > 0.825
            and center_corner_ratio < 5.55
        ):
            reasons.append(
                f"Ambigu: saturasi tinggi ({mean_s:.2f}), area aktif tinggi "
                f"({active_ratio * 100:.1f}%), gradien iluminasi lemah "
                f"(ccr={center_corner_ratio:.2f}) - anatomi saluran cerna tidak dapat "
                f"dibedakan pada Layer 1 (kolon vs ileum); verifikasi Layer 2 diperlukan."
            )
            return DomainValidationResult(
                decision=DomainDecision.UNCERTAIN,
                confidence=0.50,
                reasons=reasons,
                metrics=metrics,
                message="Sistem tidak dapat memastikan bahwa citra ini adalah kolonoskopi. Silakan unggah citra yang lebih jelas.",
            )

        # Compute composite confidence score
        # Line penalty is scaled smoothly up to max 0.35 so monitor photography with timestamp/overlays
        # is not unfairly penalized when mucosal tissue concordance is high.
        cool_penalty = min(0.60, cool_ratio * 2.0)
        line_penalty = min(0.35, max(0.0, line_density - 2.5) * 0.07)
        confidence = float(mucosal_ratio * (1.0 - cool_penalty) * (1.0 - line_penalty))
        confidence = max(0.0, min(1.0, confidence))

        if confidence >= 0.55:
            reasons.append(f"Kromatisitas mukosa terverifikasi ({mucosal_ratio*100:.1f}%), tidak ada anomali non-endoskopi.")
            return DomainValidationResult(
                decision=DomainDecision.ACCEPT,
                confidence=round(confidence, 2),
                reasons=reasons,
                metrics=metrics,
                message="Citra teridentifikasi sebagai citra kolonoskopi yang valid.",
            )

        return DomainValidationResult(
            decision=DomainDecision.UNCERTAIN,
            confidence=round(confidence, 2),
            reasons=["Skor keyakinan domain berada di rentang intermediet."],
            metrics=metrics,
            message="Sistem tidak dapat memastikan bahwa citra ini adalah kolonoskopi. Silakan unggah citra yang lebih jelas.",
        )

