# PIXEL-T

## 1. Description & Purpose
PIXEL-T adalah aplikasi web berbasis AI yang membantu dokter atau tenaga medis menganalisis citra endoskopi/kolonoskopi melalui segmentasi polip usus menggunakan model **U-Net + ResNet50** dan Explainable AI (**Grad-CAM**). Sistem menampilkan citra asli, binary mask, segmentation overlay, visualisasi Grad-CAM, serta ringkasan analisis yang diturunkan secara valid dari output model.

## 2. Target Users
- Dokter dan tenaga medis yang menangani pemeriksaan kolonoskopi/endoskopi polip usus.

## 3. Technology Stack
- **Frontend:** React, TypeScript, Vite, Tailwind CSS
- **Backend:** Python, Flask, Flask-CORS
- **Database:** Supabase / PostgreSQL
- **Authentication:** Supabase Auth
- **Storage:** Supabase Storage
- **AI Framework:** PyTorch
- **Primary Model:** U-Net + ResNet50
- **Explainable AI (XAI):** Grad-CAM

## 4. Repository Structure
```text
PIXEL-T/
├── backend/
│   ├── src/                 # Flask routes, controllers, services, repositories, config
│   ├── ai/                  # PIXEL-T inference and model configuration
│   ├── pyproject.toml       # Canonical Python dependency metadata
│   └── requirements.txt     # Development install entry point
├── frontend/
│   ├── src/                 # React pages, components, hooks, and utilities
│   ├── package.json
│   └── vite.config.ts
├── database/
│   ├── migrations/
│   └── README.md
├── tests/                   # Backend, frontend, and AI tests
├── docs/                    # Specifications, audits, and reports
├── references/              # Thesis source material
├── diagram-skripsi/         # Thesis diagrams
├── scripts/tools/diagrams/  # Thesis document and diagram tools
├── package.json             # Root-only document/diagram tooling
└── README.md
```

## 5. Prasyarat
- **Python 3.10+** (backend and AI; tested with Python 3.11)
- **Node.js 22+** (frontend and root tooling)
- **Git**
- Project **Supabase** (Auth, PostgreSQL, and Storage)

## 6. Konfigurasi Environment

Backend dan frontend memakai file environment terpisah:

- Salin `backend/.env.example` menjadi `backend/.env` untuk Flask, Supabase server credentials, validasi domain, dan opsi model. Jangan pernah mengisi service-role key ke environment frontend.
- Salin `frontend/.env.example` menjadi `frontend/.env` untuk Vite. `VITE_API_BASE_URL` adalah URL API kanonis dan harus menyertakan `/api`; `VITE_API_URL` hanya fallback kompatibilitas untuk origin lama.
- `.env.example` di root adalah fallback backend. Preferensikan `backend/.env`; frontend tidak membaca file root tersebut.
- Jangan commit file `.env` atau secret. `VITE_SUPABASE_ANON_KEY` memang tersedia di browser; `SUPABASE_SERVICE_ROLE_KEY` hanya untuk backend.

Checkpoint model tidak disimpan di Git. Tempatkan file yang telah disediakan pada `backend/ai/models/PIXEL-T_Scenario1_UNet_ResNet50_Ver22_best.pth`. Tanpa `MODEL_CHECKPOINT_PATH`, aplikasi mencari checkpoint relatif terhadap lokasi modul AI. Path absolut dapat dikonfigurasi lewat environment; path relatif di-resolve dari current working directory. Contoh di bawah ini menjalankan backend dari `backend/`, sehingga nilai `ai/models/...` pada template berlaku.

## 7. Instalasi dan Pengembangan

### Backend (port 5000)

```bash
cd backend
python -m venv .venv
.venv\Scripts\activate          # Windows
# source .venv/bin/activate     # Linux/macOS
python -m pip install -r requirements.txt

# Salin .env.example menjadi .env, lalu isi nilai yang diperlukan.
python src/main.py
```

`requirements.txt` memasang project dependencies beserta extras development dari `pyproject.toml`. Untuk environment produksi, jalankan dari root repository: `python -m pip install -e "backend[production]"`.

### Frontend (port 5173)

```bash
cd frontend
npm ci
# Salin .env.example menjadi .env, lalu isi nilai yang diperlukan.
npm run dev
```

Frontend tersedia di `http://localhost:5173`; backend menyediakan health check di `http://localhost:5000/api/health`.

## 8. Testing

Jalankan dari root repository:

```bash
pytest -q
```

Jalankan tes dan production build frontend dari `frontend/`:

```bash
npm test
npm run build
```

Build menjalankan TypeScript project checks (`tsc -b`) sebelum Vite. Tes backend yang memakai model atau Supabase dapat memiliki skip/fixture sesuai konfigurasi lokal.

Manifest Node di root hanya untuk tooling dokumen/diagram; tidak diperlukan untuk menjalankan aplikasi. Jika memakai tooling tersebut, instal dependency dari root repository dengan `npm ci`.

## 9. Database dan Deployment

- Skema Supabase dan urutan migration dijelaskan di [database/README.md](./database/README.md); repo tidak mengonfigurasi migration runner otomatis.
- Contoh Gunicorn dijalankan dari root repository:

  ```bash
  gunicorn --chdir backend -c backend/gunicorn.conf.py src.main:app
  ```

- Gunicorn dikonfigurasi satu worker karena analysis queue saat ini in-memory dan process-local. Deployment multi-worker atau multi-instance memerlukan perubahan arsitektur queue yang berada di luar cakupan dokumentasi ini.

## 10. Medical Disclaimer
> **Hasil yang ditampilkan merupakan keluaran analisis model AI dan ditujukan sebagai informasi pendukung bagi tenaga medis. Hasil ini tidak dimaksudkan sebagai diagnosis medis atau pengganti penilaian profesional tenaga medis.**
