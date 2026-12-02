# PIXEL-T — Transfer Learning & Explainable AI untuk Segmentasi Polip Usus Berbasis Web

**PIXEL-T** (*Polyp Image eXplainable Learning Technology*) adalah aplikasi web berbasis kecerdasan buatan yang membantu dokter dan tenaga medis melakukan analisis visual citra kolonoskopi melalui **segmentasi semantik polip kolorektal** menggunakan **U-Net dengan encoder ResNet-50** (*Transfer Learning*) serta visualisasi **Explainable AI (Grad-CAM)** secara *end-to-end*.

---

## 1. Fitur Utama Aplikasi (12 Fungsionalitas Inti)

1. **Sign Up Akun Dokter (`/register`)** — Pendaftaran dokter baru yang secara otomatis tercatat pada `public.doctor_profiles` dengan `role = 'doctor'` dan `account_status = 'pending'` melalui *trigger* PostgreSQL `handle_new_doctor_signup()`.
2. **Sign In & Pemulihan Kata Sandi (`/login`, `/reset-password`)** — Autentikasi berbasis JWT melalui Supabase Auth dengan pengalihan peran otomatis serta fitur *Reset Password*.
3. **Admin Dashboard & Verifikasi Pendaftar (`/admin`)** — Halaman khusus administrator untuk memantau statistik pendaftar dan menyetujui (*Approve*) atau menolak (*Reject*) akun dokter sebelum dapat mengakses fitur analisis.
4. **Validasi Format, Ukuran & Keamanan Berkas** — Penerimaan citra `.jpg`, `.jpeg`, `.png` dengan batas maksimal `10 MB`, pemeriksaan MIME, integritas berkas menggunakan Pillow, serta perlindungan *path traversal*.
5. **Validasi Domain Citra 2-Layer (Heuristik + Gemini Fallback)** — Lapisan pertama (*Layer 1*) menganalisis ruang warna `CIE L*a*b*`, `HSV`, *vignetting*, refleksi spekular, dan transformasi *Hough*; kasus berstatus `UNCERTAIN` diteruskan ke *Layer 2* (**Gemini API `gemini-3.8-flash`**) dengan *Structured Outputs* JSON (`confidence >= 0.80`) dan prinsip *fail-closed*.
6. **Antrean Pekerjaan Asinkron (`POST /api/analysis` → `HTTP 202`)** — Pengelolaan tugas latar belakang melalui `AnalysisJobQueue` (kapasitas maksimum 4 pekerjaan: 1 aktif + 3 antrean) agar layanan web tetap responsif.
7. **Client Polling Loop (`GET /api/analysis/{id}`)** — Pemantauan progres analisis otomatis dari *frontend* setiap `2.000 ms` (maksimum `300` percobaan) hingga status terminal `completed` atau `failed`.
8. **Segmentasi Polip U-Net + Encoder ResNet-50 (`scSE` & `TTA 25x`)** — Pemrosesan citra `512 × 512` menggunakan 5 variasi skala (`0.85, 0.95, 1.0, 1.05, 1.15`) × 5 orientasi (*25 forward passes*), binerisasi *threshold* `0.55`, dan pascapemrosesan morfologi (`>= 25 px`).
9. **Visualisasi Explainable AI (Grad-CAM)** — Pembangkitan *heatmap* dan *overlay* pada target *layer* `decoder.blocks.4.conv2.0` untuk memperlihatkan fokus respons model terhadap citra masukan.
10. **Metrik Kuantitatif & Ringkasan Otomatis (`summary_text`)** — Perhitungan `area_pixels`, `area_ratio`, *bounding box*, serta kategorisasi otomatis (`POLYP_DETECTED`, `NO_POLYP_DETECTED`, atau `LOW_CONFIDENCE`).
11. **Riwayat Analisis & Paginasi (`/history`)** — Arsip pemeriksaan per dokter dilengkapi pencarian nama berkas, penyaringan status dan tanggal, serta paginasi `4` item per halaman.
12. **Penghapusan Riwayat, Profil Dokter & Sign Out (`/profile`)** — Penghapusan rekaman analisis beserta 4 artefak PNG di bucket privat `analysis-assets`, pembaruan biodata/avatar profil dokter, serta penghentian sesi yang aman.

---

## 2. Arsitektur & Technology Stack

- **Frontend:** React 18, TypeScript, Tailwind CSS v3, Vite 6, React Router v7, Lucide React
- **Backend API:** Python 3.11, Flask, Flask-CORS, Gunicorn
- **AI / Deep Learning:** PyTorch, Torchvision, `segmentation-models-pytorch` (U-Net + ResNet-50 + `scSE`), OpenCV, Pillow, NumPy, SciPy
- **Domain Validator (LLM):** Google GenAI SDK (`google-genai`, model `gemini-3.8-flash`)
- **Database, Auth & Storage:** Supabase (PostgreSQL dengan *Row-Level Security*, Supabase Auth, Supabase Private Storage `analysis-assets`)
- **Pengujian Otomatis:** Vitest + React Testing Library (*Frontend*), Pytest (*Backend, AI Pipeline, Env Safety*)

---

## 3. Struktur Direktori Repositori

```text
WEB_PIXELT/
├── Backend/
│   ├── ai/
│   │   ├── config/            # Konfigurasi & verifikasi SHA-256 model (model_config.py)
│   │   ├── inference/         # domain_validator.py, segmentation.py, gradcam.py, pipeline.py, model_service.py
│   │   └── models/            # Lokasi checkpoint .pth (diabaikan oleh Git)
│   ├── src/
│   │   ├── config/            # Pengaturan aplikasi & koneksi Supabase
│   │   ├── controllers/       # Handler permintaan API analysis & admin
│   │   ├── core/              # Autentikasi JWT/RBAC & penanganan galat terstruktur
│   │   ├── repositories/      # Akses tabel PostgreSQL analyses
│   │   ├── routes/            # Blueprint REST API (/api/analysis, /api/history, /api/admin, /api/health)
│   │   ├── services/          # Logika layanan, antrean, Gemini validator, & Supabase Storage
│   │   ├── __init__.py        # Flask Application Factory
│   │   └── main.py            # Entry point server Backend & graceful shutdown
│   ├── gunicorn.conf.py       # Konfigurasi worker Gunicorn (1 worker untuk antrean in-memory)
│   ├── pyproject.toml         # Deklarasi dependensi utama & opsional Python
│   ├── requirements.txt       # Entry point instalasi pengembangan (-e .[dev])
│   └── .env.example           # Templat variabel lingkungan Backend
├── Frontend/
│   ├── e2e/                   # Pengujian end-to-end Playwright
│   ├── src/
│   │   ├── assets/            # Logo & aset gaya animasi
│   │   ├── components/        # Komponen UI modular (AppShell, Button, Card, Modal, guards)
│   │   ├── context/           # AuthContext.tsx (sesi, peran, & status akun)
│   │   ├── hooks/             # Custom React hooks (useTheme, useOpeningAnimation)
│   │   ├── pages/             # Halaman admin, analysis, auth, dashboard, history, profile
│   │   ├── utils/             # Klien REST API (analysis.ts, auth.ts, profile.ts, supabase.ts)
│   │   ├── App.tsx            # Root providers & tata letak utama
│   │   └── AppRoutes.tsx      # Konfigurasi routing & Role-Based Access Control
│   ├── package.json
│   └── .env.example           # Templat variabel lingkungan Frontend
├── database/
│   ├── migrations/            # Skema SQL migrasi berurutan (001 s.d. 009)
│   └── README.md              # Dokumentasi skema & penerapan migrasi PostgreSQL
├── supabase/
│   └── migrations/            # Salinan sinkronisasi migrasi Supabase CLI
├── tests/
│   ├── ai/                    # Pengujian validator domain, model integration, Grad-CAM, & metrik
│   ├── backend/               # Pengujian endpoint Flask, antrean, LLM gate, & keamanan RLS
│   └── frontend/              # Pemeriksaan keamanan variabel environment frontend
├── .env.example               # Referensi variabel lingkungan global
├── .gitignore                 # Pengecualian .env, .venv, node_modules, dist, cache, & checkpoint .pth
└── README.md
```

---

## 4. Panduan Instalasi & Pengoperasian Lokal

### Prasyarat
- **Python 3.10+** (diuji dengan Python 3.11)
- **Node.js 22+** dan **npm**
- Proyek **Supabase** aktif (migrasi `001` s.d. `009` di folder `database/migrations/`)
- Berkas *checkpoint* model terverifikasi diletakkan di `Backend/ai/models/PIXEL-T_Scenario1_UNet_ResNet50_Ver22_best.pth`

### A. Menjalankan Backend (Port `5000`)

```bash
cd Backend
python -m venv .venv
.venv\Scripts\activate          # Windows PowerShell/CMD
# source .venv/bin/activate     # Linux/macOS

python -m pip install -r requirements.txt
copy .env.example .env          # Isi kredensial Supabase, GEMINI_API_KEY, dan SECRET_KEY
python src/main.py
```

### B. Menjalankan Frontend (Port `5173`)

```bash
cd Frontend
npm ci
copy .env.example .env          # Isi VITE_SUPABASE_URL, VITE_SUPABASE_ANON_KEY, dan VITE_API_BASE_URL
npm run dev
```

Akses aplikasi melalui `http://localhost:5173` dan periksa kesehatan API melalui `http://localhost:5000/api/health`.

---

## 5. Pengujian & Build Produksi

Dari **root repositori** (menggunakan lingkungan Python virtual `Backend/.venv` atau `.venv`):

```bash
pytest -q tests/backend tests/frontend tests/ai
```

Dari direktori **`Frontend/`**:

```bash
npm test
npm run build
```

---

## 6. Informasi Peneliti Skripsi

- **Judul Skripsi:** *Transfer Learning dan Explainable AI untuk Segmentasi Polip Usus Menggunakan Citra Endoskopi Berbasis Web*
- **Peneliti:** Kharis Neville Awuy (NIM `105022210117`)
- **Program Studi:** Informatika, Fakultas Ilmu Komputer — Universitas Klabat
- **Pembimbing & Penguji:** Green Arther Sandag, S.Kom., M.S. | Stenly R. Pungus, MT., MM., PhD | Lidya Chitra Laoh, S.Kom., M.MSI

---

## 7. Penafian Medis (*Medical Disclaimer*)

> **Hasil segmentasi polip dan visualisasi Grad-CAM yang ditampilkan oleh PIXEL-T merupakan informasi pendukung visual berbasis AI dan tidak dimaksudkan sebagai alat diagnosis medis atau pengganti penilaian klinis tenaga medis profesional.**
