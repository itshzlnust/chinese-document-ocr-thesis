# 🐒 Chinese OCR Reader — MonkeyOCR v2

A premium web application for Chinese language learners. Upload a document (PDF or image), scan & identify **Hanzi characters** and **English text** per word with bounding box overlays, then explore dictionary definitions, HanziVG stroke animations, grammar notes, and example sentences — all in one interactive interface.

---

## ✨ Features

| Feature | Description |
|---|---|
| 📄 **Document Reader** | Upload PDF/image → real bounding box overlays per word |
| 🔍 **Adaptive Hover Popup** | Hanzi → full dictionary + stroke order; English → scanned text info |
| 🖊️ **HanziVG Stroke Order** | Animated stroke-by-stroke SVG rendering |
| 📖 **CC-CEDICT Dictionary** | Chinese → Indonesian + English definitions |
| 🌐 **ZH → ID Translation** | Full document translation (Mandarin to Indonesian) |
| 🃏 **Flashcard System** | Spaced repetition learning hub with 3D flip cards |

---

## 🚀 Quick Start (Frontend)

```bash
cd chinese-ocr-app
npm install
npm run dev
# → http://localhost:3000
```

---

## 🐍 Backend — MonkeyOCR v2 Setup

### Requirements
- Python 3.11
- Git
- CPU is supported; a GPU can be configured separately
- Enough memory and disk for the model weights and Python dependencies

### 1. Get the MonkeyOCRv2 parser

The application uses the **MonkeyOCRv2-B-Parsing** document parser. This is distinct from the smaller MonkeyOCRv2 vision encoder. Clone the upstream parser into the default location:

```bash
git clone https://github.com/Yuliang-Liu/MonkeyOCRv2.git vendor/MonkeyOCRv2
```

If the clone is elsewhere, set `MONKEYOCR_REPO` to its path before starting the backend. In PowerShell:

```powershell
$env:MONKEYOCR_REPO = 'D:\models\MonkeyOCRv2'
```

### 2. Create a Python environment and install PyTorch

```bash
py -3.11 -m venv .venv
.\.venv\Scripts\python.exe -m pip install --upgrade pip
.\.venv\Scripts\python.exe -m pip install torch==2.6.0 torchvision==0.21.0 --index-url https://download.pytorch.org/whl/cpu
```

PyTorch 2.6.0 is required to load the OPUS-MT PyTorch checkpoints with the safe `torch.load` behavior. This CPU install uses `float32` by default; no Flash Attention package is required.

### 3. Install PaddlePaddle and project dependencies

Install one PaddlePaddle build that matches the computer (CPU or GPU), then install the upstream parser and app packages:

```bash
# CPU PaddlePaddle
.\.venv\Scripts\python.exe -m pip install paddlepaddle==3.2.1 -i https://www.paddlepaddle.org.cn/packages/stable/cpu/

# App and MonkeyOCR parser dependencies
.\.venv\Scripts\python.exe -m pip install -r requirements.txt
```

For a GPU PaddlePaddle build, use the matching command from the [PaddlePaddle install guide](https://www.paddlepaddle.org.cn/install/quick) instead of installing the CPU package. Do not install CPU and GPU builds together.

PaddleOCR is initialized on the first OCR request with PP-OCRv6 small detection and recognition models, four CPU threads, and a 1280-pixel detector limit. These settings keep CPU scans responsive while preserving measured word boxes. Override them with `PADDLEOCR_DET_MODEL`, `PADDLEOCR_REC_MODEL`, `PADDLEOCR_CPU_THREADS`, or `PADDLEOCR_DET_LIMIT_SIDE_LEN` when needed. MonkeyOCR layout analysis is available separately from the reader after word boxes appear; this keeps its slower CPU parsing from holding up PaddleOCR results. The reader draws blue text-region boxes, green figure/chart boxes, and amber table boxes, with PaddleOCR word boxes above them. Searchable PDFs can also use their embedded PDF text layer. Tesseract is not used.

### 4. Download a parsing checkpoint

Run from the app root. The downloader writes weights into `vendor/MonkeyOCRv2/model_weight/`, where the server looks by default.

```bash
# Recommended model
.\.venv\Scripts\python.exe download_model.py --name MonkeyOCRv2-B-Parsing --type huggingface

# Smaller parsing model
.\.venv\Scripts\python.exe download_model.py --name MonkeyOCRv2-S-Parsing --type huggingface
```

### 5. Download both local OPUS-MT translation models

These are separate CPU-friendly translation checkpoints for Chinese → English and English → Simplified Chinese. Download them before going offline; the app also attempts to fetch a missing model on its first translation request.

```powershell
.\.venv\Scripts\python.exe download_model.py --name opus-mt-zh-en --type huggingface
.\.venv\Scripts\python.exe download_model.py --name opus-mt-en-zh --type huggingface
```

English → Chinese uses the `cmn_Hans` target-language prefix required by the model. The base models are OPUS-MT releases, not thesis-specific fine-tunes. Community fine-tunes exist, but use a domain fine-tune only after checking its training data and license. See the model cards for [zh → en](https://huggingface.co/Helsinki-NLP/opus-mt-zh-en) and [en → zh](https://huggingface.co/Helsinki-NLP/opus-mt-en-zh).

The bundled `data/cedict_ts.u8.gz` dictionary is CC-CEDICT data. Its source and share-alike license are documented in [data/CC-CEDICT-LICENSE.md](data/CC-CEDICT-LICENSE.md).

Use `--type modelscope` if that source is faster, and install `modelscope` in the same environment first.

### 5. Start the backend

```bash
.\.venv\Scripts\python.exe server.py
# API health → http://localhost:8000/api/v1/health
# Swagger docs → http://localhost:8000/docs
```

Then start the frontend from another terminal with `npm install` and `npm run dev`.

---

## 📡 API Endpoints

| Method | Endpoint | Description |
|---|---|---|
| `POST` | `/api/v1/ocr-identify` | Upload file → get PaddleOCR text and word boxes |
| `POST` | `/api/v1/ocr-layout` | Upload file → get MonkeyOCR page-layout regions |
| `POST` | `/api/v1/translate` | Local OPUS-MT ZH ⇄ EN translation |
| `GET` | `/api/v1/health` | Server + model status |

---

## 🗂️ Project Structure

```
chinese-ocr-app/
├── server.py               ← FastAPI Backend (MonkeyOCR v2)
├── download_model.py       ← Model weight downloader
├── requirements.txt        ← Python dependencies
├── model_weight/           ← Downloaded model weights (gitignored)
├── src/
│   ├── components/
│   │   ├── HoverPopup.tsx      ← Adaptive popup (Hanzi vs English)
│   │   ├── DocumentReader.tsx  ← PDF viewer + bbox overlay
│   │   ├── Sidebar.tsx
│   │   ├── FlashcardHub.tsx
│   │   └── DocumentTranslator.tsx
│   ├── services/
│   │   ├── monkeyOcrService.ts ← OCR client + Hanzi/EN filter
│   │   ├── ocrEngine.ts
│   │   ├── pdfRenderer.ts
│   │   ├── dictionary.ts
│   │   └── hanzivg.ts
│   ├── data/
│   │   ├── cc_cedict_sample.ts
│   │   ├── hanzivg_data.ts
│   │   └── sample_documents.ts
│   └── types/index.ts
└── public/
```

---

## 🔧 Tech Stack

**Frontend**: React 18 + TypeScript + Vite + TailwindCSS + PDF.js + Lucide React  
**Backend**: FastAPI + PyTorch + MonkeyOCR v2 + PaddleOCR + pdfplumber + Uvicorn
**OCR Model**: [MonkeyOCR v2](https://github.com/Yuliang-Liu/MonkeyOCRv2)  
**Stroke Data**: [HanziVG](https://github.com/Connum/hanzivg)  
**Dictionary**: CC-CEDICT (Chinese → Indonesian + English)

---

## 📝 Notes

- Model weights are **not included** in this repo (use `download_model.py`)
- Tesseract is not used. Searchable PDFs can fall back to their embedded PDF.js text layer; scanned PDFs and images require the backend.
- Only **Hanzi** and **English** tokens are scanned and displayed (Indonesian labels are excluded)
