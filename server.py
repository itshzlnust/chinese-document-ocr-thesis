#!/usr/bin/env python3
"""FastAPI backend for MonkeyOCRv2 document text and PaddleOCR token boxes.

The default upstream checkout is ``vendor/MonkeyOCRv2`` and its parsing model
defaults to ``model_weight/MonkeyOCRv2-B-Parsing``. Override these locations
with ``MONKEYOCR_REPO`` and ``MONKEYOCR_PATH``. See README.md for setup.

MonkeyOCRv2 supplies page text and layout. PaddleOCR supplies measured
character/word geometry used for frontend bounding-box overlays.
"""

import io
import gzip
import os
import re
import sys
import uuid
import json
import time
import logging
import traceback
from threading import Lock
from pathlib import Path
from typing import Optional, List, Dict, Any, Tuple

# ─────────────────────────────────────────────────────────────
# UTF-8 stdout untuk Windows
# ─────────────────────────────────────────────────────────────
if hasattr(sys.stdout, "reconfigure"):
    try:
        sys.stdout.reconfigure(encoding="utf-8")
        sys.stderr.reconfigure(encoding="utf-8")
    except Exception:
        pass

# ─────────────────────────────────────────────────────────────
# Inject parsing repo ke sys.path agar core_runner dapat diimport
# ─────────────────────────────────────────────────────────────
APP_ROOT = Path(__file__).resolve().parent
MONKEY_REPO_ROOT = Path(os.getenv(
    "MONKEYOCR_REPO",
    str(APP_ROOT / "vendor" / "MonkeyOCRv2"),
)).expanduser().resolve()
MONKEY_PARSING_DIR = MONKEY_REPO_ROOT / "parsing"
LOCAL_MODEL_PATH = Path(os.getenv(
    "MONKEYOCR_PATH",
    str(MONKEY_REPO_ROOT / "model_weight" / "MonkeyOCRv2-B-Parsing"),
)).expanduser().resolve()
MONKEY_DEVICE = os.getenv("MONKEYOCR_DEVICE", "cpu")
MONKEY_DTYPE = os.getenv("MONKEYOCR_DTYPE", "auto")
MONKEY_ATTN_IMPLEMENTATION = os.getenv("MONKEYOCR_ATTN_IMPLEMENTATION", "eager")

for _inject in [str(MONKEY_PARSING_DIR)]:
    if _inject not in sys.path:
        sys.path.insert(0, _inject)

import torch
import numpy as np
from PIL import Image
from fastapi import FastAPI, UploadFile, File, Form
from fastapi.concurrency import run_in_threadpool
from fastapi.middleware.cors import CORSMiddleware
from pydantic import BaseModel

try:
    import jieba
except ImportError:
    jieba = None

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s [%(levelname)s] %(name)s — %(message)s",
)
logger = logging.getLogger("MonkeyOCRv2")
logger.info(f"Model path : {LOCAL_MODEL_PATH}")
logger.info(f"Parsing dir: {MONKEY_PARSING_DIR}")
logger.info(f"sys.path[0]: {sys.path[0]}")

# ─────────────────────────────────────────────────────────────
# App
# ─────────────────────────────────────────────────────────────
app = FastAPI(
    title="Document OCR Backend",
    description="MonkeyOCR text/layout parsing with PaddleOCR token boxes and fallback OCR.",
    version="3.0.0",
)
app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_methods=["*"],
    allow_headers=["*"],
)

# ─────────────────────────────────────────────────────────────
# Optional imports
# ─────────────────────────────────────────────────────────────
try:
    import pypdfium2 as pdfium
    HAS_PDFIUM = True
    logger.info("pypdfium2 tersedia — PDF rendering aktif")
except ImportError:
    HAS_PDFIUM = False
    logger.warning("pypdfium2 tidak terinstall — PDF rendering dinonaktifkan")

try:
    import pdfplumber
    HAS_PDFPLUMBER = True
except ImportError:
    HAS_PDFPLUMBER = False

# ─────────────────────────────────────────────────────────────
# Model holder — resmi MonkeyOCRv2_TransformersParsing
# ─────────────────────────────────────────────────────────────
class _ModelHolder:
    model = None           # MonkeyOCRv2_TransformersParsing instance
    is_loaded: bool = False
    load_error: Optional[str] = None


_mh = _ModelHolder()
_ALL_PROMPT: Dict = {}
_parse_end2end_fn = None
_get_layout_fn = None
_paddle_ocr_model = None
_paddle_ocr_attempted = False
_paddle_ocr_error: Optional[str] = None
_paddle_ocr_lock = Lock()
PADDLEOCR_DET_MODEL = os.getenv("PADDLEOCR_DET_MODEL", "PP-OCRv6_small_det")
PADDLEOCR_REC_MODEL = os.getenv("PADDLEOCR_REC_MODEL", "PP-OCRv6_small_rec")
PADDLEOCR_CPU_THREADS = max(1, min(int(os.getenv("PADDLEOCR_CPU_THREADS", "4")), 32))
PADDLEOCR_DET_LIMIT_SIDE_LEN = max(640, int(os.getenv("PADDLEOCR_DET_LIMIT_SIDE_LEN", "1280")))
_OPUS_MODELS = {
    ("zh", "en"): ("Helsinki-NLP/opus-mt-zh-en", APP_ROOT / "models" / "opus-mt-zh-en"),
    ("en", "zh"): ("Helsinki-NLP/opus-mt-en-zh", APP_ROOT / "models" / "opus-mt-en-zh"),
}
_opus_translators: Dict[str, Tuple[Any, Any]] = {}
_opus_load_errors: Dict[str, str] = {}
_opus_lock = Lock()


def _opus_health_status() -> Dict[str, Any]:
    return {
        "zh_en_loaded": "zh-en" in _opus_translators,
        "en_zh_loaded": "en-zh" in _opus_translators,
        "zh_en_available": _OPUS_MODELS[("zh", "en")][1].is_dir(),
        "en_zh_available": _OPUS_MODELS[("en", "zh")][1].is_dir(),
        "zh_en_error": _opus_load_errors.get("zh-en"),
        "en_zh_error": _opus_load_errors.get("en-zh"),
    }


def _load_paddle_ocr():
    """Load PaddleOCR on first use for character/word-level text regions."""
    global _paddle_ocr_model, _paddle_ocr_attempted, _paddle_ocr_error
    if _paddle_ocr_model is not None or _paddle_ocr_attempted:
        return _paddle_ocr_model

    with _paddle_ocr_lock:
        if _paddle_ocr_model is not None or _paddle_ocr_attempted:
            return _paddle_ocr_model
        _paddle_ocr_attempted = True
        try:
            from paddleocr import PaddleOCR

            _paddle_ocr_model = PaddleOCR(
                lang="ch",
                use_doc_orientation_classify=False,
                use_doc_unwarping=False,
                use_textline_orientation=False,
                text_detection_model_name=PADDLEOCR_DET_MODEL,
                text_recognition_model_name=PADDLEOCR_REC_MODEL,
                text_det_limit_side_len=PADDLEOCR_DET_LIMIT_SIDE_LEN,
                cpu_threads=PADDLEOCR_CPU_THREADS,
                device=os.getenv("PADDLEOCR_DEVICE") or "cpu",
            )
            logger.info(
                "PaddleOCR loaded for precise text boxes: %s + %s (CPU threads=%s)",
                PADDLEOCR_DET_MODEL,
                PADDLEOCR_REC_MODEL,
                PADDLEOCR_CPU_THREADS,
            )
        except Exception as exc:
            _paddle_ocr_error = str(exc)
            logger.warning(f"PaddleOCR unavailable: {exc}")
        return _paddle_ocr_model


def _load_monkey_model():
    global _ALL_PROMPT, _parse_end2end_fn, _get_layout_fn
    if _mh.is_loaded:
        return
    if not LOCAL_MODEL_PATH.exists():
        _mh.load_error = f"Model path tidak ada: {LOCAL_MODEL_PATH}"
        logger.error(_mh.load_error)
        return

    try:
        logger.info("Mengimport cpu.core_runner dari MonkeyOCRv2 parsing resmi...")
        from cpu.core_runner import (
            MonkeyOCRv2_TransformersParsing,
            ALL_PROMPT,
            parse_end2end_output,
            get_layout,
        )
        _ALL_PROMPT.update(ALL_PROMPT)
        _parse_end2end_fn = parse_end2end_output
        _get_layout_fn = get_layout

        logger.info(
            "Loading MonkeyOCRv2 from %s (device=%s, dtype=%s)...",
            LOCAL_MODEL_PATH,
            MONKEY_DEVICE,
            MONKEY_DTYPE,
        )
        _mh.model = MonkeyOCRv2_TransformersParsing(
            model_path=str(LOCAL_MODEL_PATH),
            device=MONKEY_DEVICE,
            dtype=MONKEY_DTYPE,
            attn_implementation=MONKEY_ATTN_IMPLEMENTATION,
        )
        _mh.is_loaded = True
        logger.info("MonkeyOCR v2-B-Parsing loaded")

    except Exception as exc:
        _mh.load_error = str(exc)
        logger.error(f"Gagal memuat model: {exc}")
        logger.error(traceback.format_exc())


@app.on_event("startup")
async def startup():
    _load_monkey_model()


# ─────────────────────────────────────────────────────────────
# PDF helpers
# ─────────────────────────────────────────────────────────────

def _pdf_page_to_pil(pdf_bytes: bytes, page_num: int = 1, scale: float = 150 / 72) -> Tuple[Optional[Image.Image], int]:
    """
    Render halaman PDF ke PIL Image menggunakan pypdfium2.
    Mengembalikan (image, total_halaman).
    """
    if not HAS_PDFIUM:
        return None, 1
    try:
        doc = pdfium.PdfDocument(pdf_bytes)
        total_pages = len(doc)
        idx = min(max(0, page_num - 1), total_pages - 1)
        page = doc[idx]
        bitmap = page.render(scale=scale, rotation=0)
        pil_img = bitmap.to_pil()
        return pil_img.convert("RGB"), total_pages
    except Exception as exc:
        logger.warning(f"pypdfium2 render gagal: {exc}")
        return None, 1


def _pdf_words_pdfplumber(pdf_bytes: bytes, page_num: int = 1) -> Tuple[List[Dict], int]:
    """Fallback: ekstrak kata dari PDF text layer via pdfplumber."""
    if not HAS_PDFPLUMBER:
        return [], 1
    words = []
    total_pages = 1
    try:
        with pdfplumber.open(io.BytesIO(pdf_bytes)) as pdf:
            total_pages = len(pdf.pages)
            idx = min(max(0, page_num - 1), total_pages - 1)
            page = pdf.pages[idx]
            pw, ph = float(page.width), float(page.height)
            for w in page.extract_words(x_tolerance=4, y_tolerance=4):
                text = w["text"].strip()
                if text:
                    words.append({
                        "text": text,
                        "x1": float(w["x0"]),
                        "y1": float(w["top"]),
                        "x2": float(w["x1"]),
                        "y2": float(w["bottom"]),
                        "page_w": pw,
                        "page_h": ph,
                    })
    except Exception as exc:
        logger.warning(f"pdfplumber gagal: {exc}")
    return words, total_pages


# ─────────────────────────────────────────────────────────────
# Inferensi MonkeyOCRv2 — end2end mode (layout + konten sekaligus)
# ─────────────────────────────────────────────────────────────

def _infer_end2end(image: Image.Image) -> Tuple[List[Dict], List[Dict]]:
    """
    Jalankan MonkeyOCRv2 end2end inference pada PIL image.
    Mengembalikan (records, layouts).
    records: [{label, bbox:[x1,y1,x2,y2], content, page_num}, ...]
    layouts: [{bbox:[x1,y1,x2,y2], label}, ...]
    """
    if not _mh.is_loaded:
        return [], []
    try:
        end2end_prompt = _ALL_PROMPT.get("END2END", (
            "List the document elements in reading order, "
            "including their categories, coordinates, and the content of each element."
        ))
        raw_outputs = _mh.model.batch_inference(
            [image],
            [end2end_prompt],
            max_tokens=4096,
        )
        raw = raw_outputs[0]
        logger.info(f"MonkeyOCR raw output (first 200): {raw[:200]}")
        records, layouts = _parse_end2end_fn(raw, image.size)
        logger.info(f"Parsed {len(records)} records, {len(layouts)} layout blocks")
        return records, layouts
    except Exception as exc:
        logger.warning(f"MonkeyOCR end2end inference gagal: {exc}")
        logger.warning(traceback.format_exc())
        return [], []


# ─────────────────────────────────────────────────────────────
# Konversi bbox dan token helpers
# ─────────────────────────────────────────────────────────────

HANZI_RE = re.compile(r"[\u4e00-\u9fa5]")
EN_RE = re.compile(r"[a-zA-Z]")


def _is_hanzi_or_en(text: str) -> bool:
    return bool(HANZI_RE.search(text)) or bool(EN_RE.search(text))


def _pixel_to_pct(x1: float, y1: float, x2: float, y2: float,
                  img_w: float, img_h: float) -> Dict[str, float]:
    """Konversi pixel bbox ke persentase untuk frontend."""
    if img_w <= 0 or img_h <= 0:
        return {"x": 0.0, "y": 0.0, "width": 0.1, "height": 0.1}
    x1 = min(max(x1, 0.0), img_w)
    y1 = min(max(y1, 0.0), img_h)
    x2 = min(max(x2, x1), img_w)
    y2 = min(max(y2, y1), img_h)
    return {
        "x":      round(x1 / img_w * 100, 2),
        "y":      round(y1 / img_h * 100, 2),
        "width":  round(max(0.1, (x2 - x1) / img_w * 100), 2),
        "height": round(max(0.1, (y2 - y1) / img_h * 100), 2),
    }


# ─────────────────────────────────────────────────────────────
# CC-CEDICT inline mini dictionary
# ─────────────────────────────────────────────────────────────
_DICT: Dict[str, Dict] = {
    "学习": {"pinyin": "xué xí",  "hsk": 1, "radical": "子",  "id": "Belajar; menuntut ilmu.",          "en": "To learn; to study."},
    "汉字": {"pinyin": "hàn zì",   "hsk": 2, "radical": "宀",  "id": "Aksara Han; karakter Mandarin.",   "en": "Chinese character; Hanzi."},
    "翻译": {"pinyin": "fān yì",   "hsk": 3, "radical": "讠",  "id": "Menerjemahkan; terjemahan.",       "en": "To translate; translation."},
    "中文": {"pinyin": "zhōng wén","hsk": 1, "radical": "文",  "id": "Bahasa Mandarin.",                 "en": "Chinese language."},
    "文档": {"pinyin": "wén dàng", "hsk": 4, "radical": "木",  "id": "Dokumen; berkas.",                 "en": "Document; file."},
    "识别": {"pinyin": "shí bié",  "hsk": 3, "radical": "讠",  "id": "Mengidentifikasi; mengenali.",     "en": "To identify; to recognize."},
    "指导": {"pinyin": "zhǐ dǎo",  "hsk": 3, "radical": "手",  "id": "Membimbing; petunjuk.",            "en": "To guide; to instruct."},
    "学生": {"pinyin": "xué sheng","hsk": 1, "radical": "子",  "id": "Pelajar; mahasiswa.",              "en": "Student."},
    "教师": {"pinyin": "jiào shī", "hsk": 2, "radical": "攵",  "id": "Guru; pengajar; dosen.",           "en": "Teacher."},
    "实习": {"pinyin": "shí xí",   "hsk": 4, "radical": "宀",  "id": "Magang; praktik kerja.",          "en": "Internship; practicum."},
    "系统": {"pinyin": "xì tǒng",  "hsk": 3, "radical": "纟",  "id": "Sistem.",                         "en": "System."},
    "开发": {"pinyin": "kāi fā",   "hsk": 3, "radical": "开",  "id": "Pengembangan; mengembangkan.",     "en": "Development; to develop."},
    "大学": {"pinyin": "dà xué",   "hsk": 1, "radical": "大",  "id": "Universitas; perguruan tinggi.",   "en": "University."},
    "研究": {"pinyin": "yán jiū",  "hsk": 3, "radical": "石",  "id": "Penelitian; meneliti.",            "en": "Research; to study."},
    "技术": {"pinyin": "jì shù",   "hsk": 3, "radical": "手",  "id": "Teknologi; teknik.",               "en": "Technology; technique."},
    "工作": {"pinyin": "gōng zuò", "hsk": 1, "radical": "工",  "id": "Pekerjaan; bekerja.",              "en": "Work; to work."},
    "计算机": {"pinyin": "jì suàn jī", "hsk": 3, "radical": "讠", "id": "Komputer.",                    "en": "Computer."},
    "人工智能": {"pinyin": "rén gōng zhì néng", "hsk": 5, "radical": "人", "id": "Kecerdasan buatan.", "en": "Artificial intelligence."},
    "数据": {"pinyin": "shù jù",   "hsk": 4, "radical": "攴",  "id": "Data.",                            "en": "Data."},
    "图像": {"pinyin": "tú xiàng", "hsk": 4, "radical": "囗",  "id": "Gambar; citra.",                   "en": "Image; picture."},
    "文字": {"pinyin": "wén zì",   "hsk": 2, "radical": "文",  "id": "Karakter tulisan; teks.",          "en": "Written character; text."},
    "语言": {"pinyin": "yǔ yán",   "hsk": 2, "radical": "讠",  "id": "Bahasa.",                          "en": "Language."},
    "模型": {"pinyin": "mó xíng",  "hsk": 4, "radical": "木",  "id": "Model.",                           "en": "Model."},
    "算法": {"pinyin": "suàn fǎ",  "hsk": 5, "radical": "竹",  "id": "Algoritma.",                       "en": "Algorithm."},
}


CC_CEDICT_PATH = APP_ROOT / "data" / "cedict_ts.u8.gz"
_CC_CEDICT: Dict[str, List[Dict[str, str]]] = {}
_CC_CEDICT_MAX_TERM_LENGTH = 1


def _cedict_pinyin_to_tone(pinyin: str) -> str:
    """Convert CC-CEDICT numbered pinyin syllables to readable tone marks."""
    tone_marks = {
        "a": "āáǎà", "e": "ēéěè", "i": "īíǐì",
        "o": "ōóǒò", "u": "ūúǔù", "ü": "ǖǘǚǜ",
    }

    def mark_syllable(syllable: str) -> str:
        value = syllable.lower().replace("u:", "ü").replace("v", "ü")
        match = re.fullmatch(r"(.+?)([0-5])", value)
        if not match:
            return value
        base, tone_text = match.groups()
        tone = int(tone_text)
        if tone not in range(1, 5):
            return base
        if "a" in base:
            index = base.index("a")
        elif "e" in base:
            index = base.index("e")
        elif "ou" in base:
            index = base.index("o")
        else:
            index = max((i for i, char in enumerate(base) if char in "iouü"), default=-1)
        if index < 0:
            return base
        char = base[index]
        return base[:index] + tone_marks[char][tone - 1] + base[index + 1:]

    return " ".join(mark_syllable(part) for part in pinyin.split())


def _load_cc_cedict() -> None:
    global _CC_CEDICT_MAX_TERM_LENGTH
    if not CC_CEDICT_PATH.is_file():
        logger.warning(f"CC-CEDICT data not found: {CC_CEDICT_PATH}")
        return

    entry_re = re.compile(r"^(\S+)\s+(\S+)\s+\[([^\]]+)\]\s+/(.*)/\s*$")
    loaded = 0
    try:
        with gzip.open(CC_CEDICT_PATH, "rt", encoding="utf-8") as dictionary:
            for line in dictionary:
                if not line or line.startswith("#"):
                    continue
                match = entry_re.match(line.strip())
                if not match:
                    continue
                traditional, simplified, numbered_pinyin, raw_definitions = match.groups()
                definitions = [part.strip() for part in raw_definitions.split("/") if part.strip()]
                if not definitions:
                    continue
                entry = {
                    "pinyin": _cedict_pinyin_to_tone(numbered_pinyin),
                    "english": "; ".join(definitions),
                }
                for term in {traditional, simplified}:
                    entries = _CC_CEDICT.setdefault(term, [])
                    if entry not in entries:
                        entries.append(entry)
                loaded += 1
        _CC_CEDICT_MAX_TERM_LENGTH = max(map(len, _CC_CEDICT), default=1)
        logger.info(f"Loaded {loaded} CC-CEDICT entries ({len(_CC_CEDICT)} headwords)")
    except (OSError, EOFError, UnicodeError) as exc:
        _CC_CEDICT.clear()
        logger.warning(f"Unable to load CC-CEDICT: {exc}")


def _cc_cedict_entry(text: str) -> Optional[Dict[str, str]]:
    entries = _CC_CEDICT.get(text)
    if not entries:
        return None
    definitions: List[str] = []
    for entry in entries:
        for definition in entry["english"].split("; "):
            if definition not in definitions:
                definitions.append(definition)
    return {"pinyin": entries[0]["pinyin"], "english": "; ".join(definitions)}


def _cc_cedict_components(text: str) -> List[str]:
    """Greedily split an unknown Hanzi phrase into the longest CC-CEDICT terms."""
    if not text or not all(HANZI_RE.fullmatch(char) for char in text):
        return []

    components: List[str] = []
    offset = 0
    while offset < len(text):
        limit = min(_CC_CEDICT_MAX_TERM_LENGTH, len(text) - offset)
        match = next(
            (
                text[offset:offset + width]
                for width in range(limit, 0, -1)
                if text[offset:offset + width] in _CC_CEDICT
            ),
            None,
        )
        if match is None:
            return []
        components.append(match)
        offset += len(match)

    return components if len(components) > 1 else []


def _cc_cedict_composition(text: str) -> Optional[Dict[str, Any]]:
    """Create a clearly labeled approximate gloss when a whole phrase is absent."""
    components = _cc_cedict_components(text)
    if not components:
        return None

    component_entries = [_cc_cedict_entry(part) for part in components]
    if any(entry is None for entry in component_entries):
        return None

    pinyin = " ".join(entry["pinyin"] for entry in component_entries if entry)
    glosses: List[str] = []
    for entry in component_entries:
        if not entry:
            continue
        gloss = next(
            (
                definition
                for definition in entry["english"].split("; ")
                if definition and not definition.startswith(("CL:", "also pr."))
            ),
            entry["english"],
        )
        glosses.append(gloss)

    return {
        "pinyin": pinyin,
        "english": " + ".join(glosses),
        "components": components,
        "note": "No exact phrase entry was found. This gloss is assembled from CC-CEDICT components; use the sentence context to confirm the meaning.",
    }


_load_cc_cedict()


_CHINESE_WORDS = sorted(
    (word for word in _DICT if HANZI_RE.fullmatch(word)),
    key=len,
    reverse=True,
)
_OCR_TOKEN_RE = re.compile(r"[\u4e00-\u9fa5]+|[A-Za-z0-9]+(?:['’\-][A-Za-z0-9]+)*")
if jieba is not None:
    for _dictionary_word in _CHINESE_WORDS:
        jieba.add_word(_dictionary_word)


def _split_chinese_run(text: str) -> List[Tuple[str, int, int]]:
    """Segment Chinese text and retain offsets for merging character boxes."""
    result: List[Tuple[str, int, int]] = []
    if jieba is not None:
        offset = 0
        for word in jieba.cut(text, HMM=False):
            end = offset + len(word)
            result.append((word, offset, end))
            offset = end
        if offset == len(text):
            return result

    result.clear()
    offset = 0
    while offset < len(text):
        word = next((item for item in _CHINESE_WORDS if text.startswith(item, offset)), text[offset])
        end = offset + len(word)
        result.append((word, offset, end))
        offset = end
    return result


def _tokenize_ocr_content(text: str) -> List[str]:
    """Keep English words whole and segment Chinese using available dictionary terms."""
    tokens: List[str] = []
    for match in _OCR_TOKEN_RE.finditer(text):
        value = match.group(0)
        if HANZI_RE.fullmatch(value):
            tokens.extend(word for word, _, _ in _split_chinese_run(value))
        elif EN_RE.search(value):
            tokens.append(value)
    return tokens


def _as_nested_list(value: Any) -> List:
    if hasattr(value, "tolist"):
        value = value.tolist()
    if not isinstance(value, list) or not value:
        return []
    if isinstance(value[0], (str, int, float)):
        return [value]
    return value


def _as_box_lines(value: Any) -> List:
    lines = _as_nested_list(value)
    if lines and isinstance(lines[0], list) and lines[0] and isinstance(lines[0][0], (int, float)):
        return [lines]
    return lines


def _box_to_xyxy(value: Any) -> Optional[Tuple[float, float, float, float]]:
    try:
        coords = np.asarray(value, dtype=float)
        if coords.ndim == 1 and coords.size == 4:
            x1, y1, x2, y2 = coords.tolist()
        elif coords.size >= 4:
            points = coords.reshape(-1, 2)
            x1, y1 = points.min(axis=0).tolist()
            x2, y2 = points.max(axis=0).tolist()
        else:
            return None
        if x2 <= x1 or y2 <= y1:
            return None
        return float(x1), float(y1), float(x2), float(y2)
    except (TypeError, ValueError):
        return None


def _infer_paddle_word_regions(image: Image.Image) -> List[Dict[str, Any]]:
    """Return PaddleOCR's native per-character/word boxes in image pixel coordinates."""
    model = _load_paddle_ocr()
    if model is None:
        return []

    try:
        # PaddleOCR's NumPy image input uses BGR channel order.
        image_bgr = np.asarray(image.convert("RGB"))[:, :, ::-1].copy()
        results = model.predict(image_bgr, return_word_box=True)
        regions: List[Dict[str, Any]] = []
        for result in results or []:
            if not isinstance(result, dict):
                continue
            # PaddleOCR normally returns an OCRResult dict. Accept the nested form
            # too, which some wrappers expose as {"res": {...}}.
            nested_result = result.get("res")
            if isinstance(nested_result, dict):
                result = nested_result

            word_lines = _as_nested_list(result.get("text_word", []))
            box_lines = _as_box_lines(
                result.get("text_word_boxes", result.get("text_word_region", []))
            )
            before = len(regions)
            for line_index, (line_words, line_boxes) in enumerate(zip(word_lines, box_lines)):
                for text, raw_box in zip(line_words, line_boxes):
                    clean_text = str(text or "").strip()
                    bbox = _box_to_xyxy(raw_box)
                    if clean_text and bbox:
                        regions.append({"text": clean_text, "bbox": bbox, "line": line_index})

            # Older or custom Paddle pipelines can omit return_word_box fields.
            # Keep their measured line boxes instead of fabricating word positions.
            if len(regions) == before:
                rec_texts = result.get("rec_texts", [])
                rec_boxes = result.get("rec_boxes", [])
                if hasattr(rec_texts, "tolist"):
                    rec_texts = rec_texts.tolist()
                if hasattr(rec_boxes, "tolist"):
                    rec_boxes = rec_boxes.tolist()
                if isinstance(rec_texts, list) and isinstance(rec_boxes, list):
                    for line_index, (text, raw_box) in enumerate(zip(rec_texts, rec_boxes)):
                        clean_text = str(text or "").strip()
                        bbox = _box_to_xyxy(raw_box)
                        if clean_text and bbox:
                            regions.append({"text": clean_text, "bbox": bbox, "line": line_index})
        return regions
    except Exception as exc:
        logger.warning(f"PaddleOCR word-box inference failed: {exc}")
        return []


def _record_paddle_characters(
    regions: List[Dict[str, Any]],
    record_box: Tuple[float, float, float, float],
) -> List[Dict[str, Any]]:
    x1, y1, x2, y2 = record_box
    pad_x = max(2.0, (x2 - x1) * 0.02)
    pad_y = max(2.0, (y2 - y1) * 0.02)
    chars: List[Dict[str, Any]] = []
    for region in regions:
        bx1, by1, bx2, by2 = region["bbox"]
        center_x, center_y = (bx1 + bx2) / 2, (by1 + by2) / 2
        if not (x1 - pad_x <= center_x <= x2 + pad_x and y1 - pad_y <= center_y <= y2 + pad_y):
            continue
        for char in region["text"].casefold():
            if HANZI_RE.fullmatch(char) or (char.isascii() and char.isalnum()):
                chars.append({"char": char, "bbox": region["bbox"]})
    return chars


def _find_paddle_bbox(
    text: str,
    paddle_chars: List[Dict[str, Any]],
    cursor: int,
) -> Tuple[Optional[Tuple[float, float, float, float]], int]:
    needle = [char for char in text.casefold() if HANZI_RE.fullmatch(char) or (char.isascii() and char.isalnum())]
    if not needle:
        return None, cursor

    page_text = [entry["char"] for entry in paddle_chars]
    for start in range(cursor, len(page_text) - len(needle) + 1):
        if page_text[start:start + len(needle)] == needle:
            matched = [entry["bbox"] for entry in paddle_chars[start:start + len(needle)]]
            return (
                min(box[0] for box in matched),
                min(box[1] for box in matched),
                max(box[2] for box in matched),
                max(box[3] for box in matched),
            ), start + len(needle)
    return None, cursor


def _paddle_regions_to_tokens(
    regions: List[Dict[str, Any]],
    img_w: int,
    img_h: int,
) -> Tuple[List[Dict], List[str]]:
    """Fallback OCR output from Paddle regions, segmenting Chinese text."""
    by_line: Dict[int, List[Dict[str, Any]]] = {}
    for region in regions:
        by_line.setdefault(int(region["line"]), []).append(region)

    tokens: List[Dict] = []
    text_parts: List[str] = []
    for line_index, line_regions in sorted(by_line.items()):
        line_texts = [str(region["text"]).strip() for region in line_regions if str(region["text"]).strip()]
        line_context = (
            "".join(line_texts)
            if line_texts and all(HANZI_RE.fullmatch(value) for value in line_texts)
            else " ".join(line_texts)
        )[:240]
        chinese_chars: List[Dict[str, Any]] = []
        latin_parts: List[Dict[str, Any]] = []

        def append_region_token(text: str, boxes: List[Tuple[float, float, float, float]]):
            if not text or not boxes:
                return
            x1 = min(box[0] for box in boxes)
            y1 = min(box[1] for box in boxes)
            x2 = max(box[2] for box in boxes)
            y2 = max(box[3] for box in boxes)
            bbox_pct = _pixel_to_pct(x1, y1, x2, y2, img_w, img_h)
            tokens.append(_make_token(
                text,
                bbox_pct,
                "paddle-ocr",
                "paddleocr",
                source_sentence=line_context or None,
                line_index=line_index,
            ))
            text_parts.append(text)

        def flush_chinese():
            if not chinese_chars:
                return
            text = "".join(item["char"] for item in chinese_chars)
            for word, start, end in _split_chinese_run(text):
                boxes = [item["bbox"] for item in chinese_chars[start:end]]
                append_region_token(word, boxes)
            chinese_chars.clear()

        def flush_latin():
            if latin_parts:
                append_region_token(
                    "".join(part["text"] for part in latin_parts),
                    [part["bbox"] for part in latin_parts],
                )
                latin_parts.clear()

        for region in line_regions:
            text = region["text"].strip()
            if text and all(HANZI_RE.fullmatch(char) for char in text):
                flush_latin()
                chinese_chars.extend({"char": char, "bbox": region["bbox"]} for char in text)
                continue

            flush_chinese()
            if text and all(char.isascii() and char.isalnum() for char in text):
                if len(text) == 1 and latin_parts:
                    previous = latin_parts[-1]["bbox"]
                    current = region["bbox"]
                    gap = current[0] - previous[2]
                    max_gap = max(2.0, min(previous[3] - previous[1], current[3] - current[1]) * 0.55)
                    if gap > max_gap:
                        flush_latin()
                elif len(text) > 1:
                    flush_latin()
                    append_region_token(text, [region["bbox"]])
                    continue
                latin_parts.append(region)
                continue

            flush_latin()
            if _is_hanzi_or_en(text):
                append_region_token(text, [region["bbox"]])

        flush_latin()
        flush_chinese()
    return tokens, text_parts


def _make_token(
    text: str,
    bbox_pct: Dict[str, float],
    label: str = "text",
    box_source: str = "unknown",
    source_sentence: Optional[str] = None,
    line_index: Optional[int] = None,
) -> Dict:
    """Build a frontend token from recognized text and its measured box."""
    tok_id = f"tok-{uuid.uuid4().hex[:8]}"
    has_zh = bool(HANZI_RE.search(text))
    context_fields = {"sourceSentence": source_sentence, "lineIndex": line_index}

    if has_zh and text in _DICT:
        d = _DICT[text]
        return {
            "id": tok_id,
            "chinese": text,
            "pinyin": d["pinyin"],
            "hskLevel": d["hsk"],
            "radical": d["radical"],
            "indonesianDef": d["id"],
            "englishDef": d["en"],
            "grammarNotes": "",
            "examples": [{"id": "ex-1", "chinese": f"这是{text}的例子。",
                           "pinyin": f"Zhè shì {d['pinyin']} de lìzi.",
                           "indonesian": f"Ini adalah contoh penggunaan '{text}'."}],
            "bbox": bbox_pct,
            "label": label,
            "bboxSource": box_source,
            **context_fields,
        }

    if has_zh:
        cedict = _cc_cedict_entry(text)
        if cedict:
            return {
                "id": tok_id,
                "chinese": text,
                "pinyin": cedict["pinyin"],
                "hskLevel": 0,
                "radical": "",
                "indonesianDef": "",
                "englishDef": cedict["english"],
                "grammarNotes": "",
                "examples": [],
                "dictionarySource": "CC-CEDICT",
                "bbox": bbox_pct,
                "label": label,
                "bboxSource": box_source,
                **context_fields,
            }

        composed = _cc_cedict_composition(text)
        if composed:
            return {
                "id": tok_id,
                "chinese": text,
                "pinyin": composed["pinyin"],
                "hskLevel": 0,
                "radical": "",
                "indonesianDef": "",
                "englishDef": composed["english"],
                "grammarNotes": "",
                "examples": [],
                "dictionarySource": "CC-CEDICT components",
                "dictionaryNote": composed["note"],
                "bbox": bbox_pct,
                "label": label,
                "bboxSource": box_source,
                **context_fields,
            }

    if has_zh:
        return {
            "id": tok_id,
            "chinese": text,
            "pinyin": "(OCR output)",
            "hskLevel": 0,
            "radical": "",
            "indonesianDef": "",
            "englishDef": "",
            "grammarNotes": "",
            "dictionaryNote": "No full CC-CEDICT phrase or complete component breakdown was found for this OCR term.",
            "examples": [],
            "bbox": bbox_pct,
            "label": label,
            "bboxSource": box_source,
            **context_fields,
        }

    # Teks Latin/Inggris
    return {
        "id": tok_id,
        "chinese": text,
        "pinyin": text.lower()[:40],
        "hskLevel": 1,
        "radical": "OCR",
        "indonesianDef": f"Teks terdeteksi: \"{text}\"",
        "englishDef": f"Detected text: \"{text}\"",
        "grammarNotes": f"Label: {label} | W:{bbox_pct['width']}% H:{bbox_pct['height']}%",
        "examples": [{"id": "ex-en", "chinese": text, "pinyin": text.lower(), "indonesian": text}],
        "bbox": bbox_pct,
        "label": label,
        "bboxSource": box_source,
        **context_fields,
    }


def _records_to_tokens(
    records: List[Dict],
    img_w: int,
    img_h: int,
    paddle_regions: Optional[List[Dict[str, Any]]] = None,
) -> Tuple[List[Dict], List[str]]:
    """
    Konversi list records MonkeyOCR (dari parse_end2end_output) ke frontend tokens.
    Setiap record: {label, bbox:[x1,y1,x2,y2], content, page_num}
    """
    tokens: List[Dict] = []
    text_parts: List[str] = []

    for rec in records:
        bbox_raw = rec.get("bbox", [])
        content: str = (rec.get("content") or "").strip()
        label: str = rec.get("label", "text")

        if not content or len(bbox_raw) < 4:
            continue

        x1, y1, x2, y2 = (
            float(bbox_raw[0]), float(bbox_raw[1]),
            float(bbox_raw[2]), float(bbox_raw[3]),
        )

        words = _tokenize_ocr_content(content)
        if not words:
            continue

        paddle_chars = _record_paddle_characters(paddle_regions or [], (x1, y1, x2, y2))
        paddle_cursor = 0

        for word in words:
            if not word or not _is_hanzi_or_en(word):
                continue

            measured_box, next_cursor = _find_paddle_bbox(word, paddle_chars, paddle_cursor)
            if measured_box:
                wx1, wy1, wx2, wy2 = measured_box
                paddle_cursor = next_cursor
                box_source = "paddleocr"
            else:
                # If OCR strings disagree, retain MonkeyOCR's real layout box.
                # Do not synthesize a word box by dividing the block evenly.
                wx1, wy1, wx2, wy2 = x1, y1, x2, y2
                box_source = "monkeyocr-layout"

            bbox_pct = _pixel_to_pct(wx1, wy1, wx2, wy2, img_w, img_h)
            tokens.append(_make_token(word, bbox_pct, label, box_source))
            text_parts.append(word)

    return tokens, text_parts


def _records_to_layout_regions(
    records: List[Dict],
    img_w: int,
    img_h: int,
) -> List[Dict[str, Any]]:
    """Expose MonkeyOCR's element boxes for the colored page-layout overlay."""
    regions: List[Dict[str, Any]] = []
    for index, record in enumerate(records):
        bbox = record.get("bbox", [])
        if len(bbox) < 4:
            continue
        x1, y1, x2, y2 = (float(value) for value in bbox[:4])
        if x2 <= x1 or y2 <= y1:
            continue
        regions.append({
            "id": f"layout-{index}",
            "bbox": _pixel_to_pct(x1, y1, x2, y2, img_w, img_h),
            "label": str(record.get("label") or "text"),
            "content": str(record.get("content") or ""),
            "source": "monkeyocrv2",
        })
    return regions


# ─────────────────────────────────────────────────────────────
# Pydantic schemas
# ─────────────────────────────────────────────────────────────

class OCRResponse(BaseModel):
    status: str
    model: str
    filename: str
    page: int
    totalPages: int
    processTimeMs: float
    imageWidth: Optional[int] = None
    imageHeight: Optional[int] = None
    blocks: List[Dict]
    layoutRegions: List[Dict]
    fullText: str
    modelLoaded: bool
    error: Optional[str] = None


# ─────────────────────────────────────────────────────────────
# API Routes
# ─────────────────────────────────────────────────────────────

@app.get("/")
async def root():
    return {
        "status": "online",
        "service": "MonkeyOCR + PaddleOCR document recognition",
        "model_path": str(LOCAL_MODEL_PATH),
        "model_loaded": _mh.is_loaded or _paddle_ocr_model is not None,
        "monkey_model_loaded": _mh.is_loaded,
        "paddle_model_loaded": _paddle_ocr_model is not None,
        "load_error": _mh.load_error,
        "paddle_load_error": _paddle_ocr_error,
        "paddle_detection_model": PADDLEOCR_DET_MODEL,
        "paddle_recognition_model": PADDLEOCR_REC_MODEL,
        "paddle_cpu_threads": PADDLEOCR_CPU_THREADS,
        "paddle_detection_limit_side_len": PADDLEOCR_DET_LIMIT_SIDE_LEN,
        "docs_url": "/docs",
        "endpoints": {
            "ocr_identify": "POST /api/v1/ocr-identify",
            "ocr_layout": "POST /api/v1/ocr-layout",
            "translate": "POST /api/v1/translate",
            "health": "GET /api/v1/health",
        }
    }


@app.get("/api/v1/health")
async def health():
    return {
        "status": "ok",
        "model": _ocr_model_name(),
        "model_path": str(LOCAL_MODEL_PATH),
        "model_loaded": _mh.is_loaded or _paddle_ocr_model is not None,
        "monkey_model_loaded": _mh.is_loaded,
        "paddle_model_loaded": _paddle_ocr_model is not None,
        "load_error": _mh.load_error,
        "paddle_load_error": _paddle_ocr_error,
        "monkey_device": MONKEY_DEVICE,
        "paddle_device": os.getenv("PADDLEOCR_DEVICE") or "cpu",
        "paddle_detection_model": PADDLEOCR_DET_MODEL,
        "paddle_recognition_model": PADDLEOCR_REC_MODEL,
        "paddle_cpu_threads": PADDLEOCR_CPU_THREADS,
        "paddle_detection_limit_side_len": PADDLEOCR_DET_LIMIT_SIDE_LEN,
        "cuda_available": torch.cuda.is_available(),
        "pdfium": HAS_PDFIUM,
        "pdfplumber": HAS_PDFPLUMBER,
        "parsing_dir": str(MONKEY_PARSING_DIR),
        "prompts_available": list(_ALL_PROMPT.keys()),
        "translation_models": _opus_health_status(),
    }


def _ocr_model_name() -> str:
    if _mh.is_loaded and _paddle_ocr_model is not None:
        return "MonkeyOCR v2 + PaddleOCR token geometry"
    if _mh.is_loaded:
        return "MonkeyOCR v2 (fallback boxes; PaddleOCR unavailable)"
    if _paddle_ocr_model is not None:
        return "PaddleOCR (native token geometry)"
    return "OCR models unavailable"


@app.post("/api/v1/ocr-identify", response_model=OCRResponse)
async def ocr_identify(
    file: UploadFile = File(...),
    page: int = Form(default=1),
):
    """
    Endpoint OCR utama.

    PaddleOCR supplies text and measured word boxes immediately. MonkeyOCR
    layout parsing is a separate, optional request so slow CPU parsing cannot
    prevent word boxes from appearing.

    Semua token difilter hanya Hanzi + Latin.
    """
    t0 = time.perf_counter()
    content = await file.read()
    filename = file.filename or "document"
    is_pdf = filename.lower().endswith(".pdf") or (file.content_type or "").startswith("application/pdf")

    all_tokens: List[Dict] = []
    full_text_parts: List[str] = []
    layout_regions: List[Dict[str, Any]] = []
    total_pages = 1
    img_w: Optional[int] = None
    img_h: Optional[int] = None

    # ── PDF ──────────────────────────────────────────────────
    if is_pdf:
        img, total_pages = _pdf_page_to_pil(content, page)

        if img is None:
            # Fallback pdfplumber text extraction
            logger.info("PDF render gagal, mencoba pdfplumber fallback...")
            pdf_words, total_pages = _pdf_words_pdfplumber(content, page)
            if pdf_words:
                pw = pdf_words[0]["page_w"]
                ph = pdf_words[0]["page_h"]
                img_w, img_h = int(pw), int(ph)
                for w in pdf_words:
                    text = w["text"]
                    if not _is_hanzi_or_en(text):
                        continue
                    bbox_pct = _pixel_to_pct(w["x1"], w["y1"], w["x2"], w["y2"], pw, ph)
                    all_tokens.append(_make_token(text, bbox_pct, "pdf-text", "pdf-text-layer"))
                    full_text_parts.append(text)
        else:
            img_w, img_h = img.width, img.height
            logger.info(f"PDF halaman {page} dirender: {img_w}x{img_h}px")
            paddle_regions = await run_in_threadpool(_infer_paddle_word_regions, img)
            if paddle_regions:
                all_tokens, full_text_parts = _paddle_regions_to_tokens(
                    paddle_regions, img_w, img_h
                )
            elif not all_tokens:
                logger.warning("OCR models returned no regions; trying the PDF text layer...")
                pdf_words, _ = _pdf_words_pdfplumber(content, page)
                for w in pdf_words:
                    if not _is_hanzi_or_en(w["text"]):
                        continue
                    bp = _pixel_to_pct(w["x1"], w["y1"], w["x2"], w["y2"], img_w, img_h)
                    all_tokens.append(_make_token(w["text"], bp, "pdf-text", "pdf-text-layer"))
                    full_text_parts.append(w["text"])

    # ── Image ─────────────────────────────────────────────────
    else:
        try:
            img = Image.open(io.BytesIO(content)).convert("RGB")
            img_w, img_h = img.width, img.height
        except Exception as exc:
            img = Image.new("RGB", (800, 1000), "white")
            img_w, img_h = 800, 1000
            logger.warning(f"Gagal membuka image: {exc}")

        paddle_regions = await run_in_threadpool(_infer_paddle_word_regions, img)
        if paddle_regions:
            all_tokens, full_text_parts = _paddle_regions_to_tokens(
                paddle_regions, img_w, img_h
            )
        elif not all_tokens:
            logger.warning("PaddleOCR produced no text for this image")

    # Bangun blok respons
    blocks = []
    if all_tokens:
        blocks.append({
            "id": "block-main",
            "bbox": {"x": 0, "y": 0, "width": 100, "height": 100},
            "chineseText": " ".join(full_text_parts[:80]),
            "indonesianTranslation": "Hasil OCR: PaddleOCR word boxes",
            "tokens": all_tokens,
        })

    elapsed = round((time.perf_counter() - t0) * 1000, 1)
    logger.info(
        f"[{filename} p{page}/{total_pages}] "
        f"{len(all_tokens)} tokens | {elapsed}ms | "
        f"monkey={'loaded' if _mh.is_loaded else 'offline'} | "
        f"paddle={'loaded' if _paddle_ocr_model is not None else 'offline'}"
    )

    return OCRResponse(
        status="success",
        model="PaddleOCR word boxes" if _paddle_ocr_model is not None else "PDF text layer",
        filename=filename,
        page=page,
        totalPages=total_pages,
        processTimeMs=elapsed,
        imageWidth=img_w,
        imageHeight=img_h,
        blocks=blocks,
        layoutRegions=layout_regions,
        fullText=" ".join(full_text_parts),
        modelLoaded=_paddle_ocr_model is not None,
        error=(
            _paddle_ocr_error or "PaddleOCR did not detect text in this file."
            if not all_tokens else None
        ),
    )


@app.post("/api/v1/ocr-layout")
async def ocr_layout(
    file: UploadFile = File(...),
    page: int = Form(default=1),
):
    """Run the slower MonkeyOCR layout parser independently of Paddle word boxes."""
    content = await file.read()
    filename = file.filename or "document"
    is_pdf = filename.lower().endswith(".pdf") or (file.content_type or "").startswith("application/pdf")
    if is_pdf:
        img, total_pages = _pdf_page_to_pil(content, page)
        if img is None:
            return {"status": "error", "error": "Could not render this PDF page for MonkeyOCR."}
    else:
        try:
            img = Image.open(io.BytesIO(content)).convert("RGB")
            total_pages = 1
        except Exception as exc:
            return {"status": "error", "error": f"Could not open image: {exc}"}

    if not _mh.is_loaded:
        return {"status": "error", "error": _mh.load_error or "MonkeyOCR model is not loaded."}

    try:
        records, _ = await run_in_threadpool(_infer_end2end, img)
        regions = _records_to_layout_regions(records, img.width, img.height)
        return {
            "status": "success",
            "model": "MonkeyOCR v2",
            "page": page,
            "totalPages": total_pages,
            "layoutRegions": regions,
        }
    except Exception as exc:
        logger.exception("MonkeyOCR layout inference failed")
        return {"status": "error", "error": str(exc)}


def _build_translation_prompt(text: str, source_lang: str, target_lang: str) -> str:
    """Bangun prompt terjemahan sesuai pasangan bahasa."""
    lang_labels = {
        "zh": "Mandarin (Zhōngwén)",
        "en": "English",
        "id": "Bahasa Indonesia",
    }
    src = lang_labels.get(source_lang, source_lang)
    tgt = lang_labels.get(target_lang, target_lang)
    return (
        f"Translate the following {src} text into {tgt}.\n"
        f"Source ({src}):\n{text}\n\n"
        f"Translation ({tgt}):"
    )


def _generate_translation(text: str, source_lang: str, target_lang: str) -> str:
    """Jalankan teks-only inference menggunakan model MonkeyOCR v2 (VLM) sebagai NMT backbone.

    Model ini adalah vision-language model, sehingga teks dikirim bersama
    gambar kosong melalui generate langsung (memfilter mm_token_type_ids yang
    tidak didukung oleh generate) agar output teks tersedia.
    """
    import torch

    processor = _mh.model.processor
    lm_model = _mh.model.model
    prompt = _build_translation_prompt(text, source_lang, target_lang)

    blank_image = Image.new("RGB", (256, 256), "white")
    messages = [{
        "role": "user",
        "content": [
            {"type": "image", "image": blank_image},
            {"type": "text", "text": prompt},
        ],
    }]
    rendered = processor.apply_chat_template(
        messages, tokenize=False, add_generation_prompt=True,
    )
    inputs = processor(
        text=[rendered],
        images=[blank_image],
        padding=True,
        return_tensors="pt",
    )
    # generate tidak menerima mm_token_type_ids; buang jika ada.
    inputs.pop("mm_token_type_ids", None)
    inputs = {
        k: (
            v.to(device=lm_model.device, dtype=lm_model.dtype)
            if torch.is_tensor(v) and v.is_floating_point()
            else v.to(device=lm_model.device)
            if torch.is_tensor(v)
            else v
        )
        for k, v in inputs.items()
    }
    input_len = inputs["input_ids"].shape[1]
    # Model override prepare_inputs_for_generation mengakses cache_position[0],
    # yang None saat generate dipanggil langsung. Beri cache_position secara eksplisit.
    inputs["cache_position"] = torch.arange(input_len, device=lm_model.device)

    with torch.no_grad():
        out = lm_model.generate(
            **inputs,
            max_new_tokens=512,
            do_sample=False,
        )

    gen_tokens = getattr(out, "sequences", out)
    trimmed = gen_tokens[0][input_len:]
    return processor.tokenizer.decode(trimmed, skip_special_tokens=True).strip()


def _online_translate_fallback(text: str, source_lang: str, target_lang: str) -> str:
    """Fallback translation via urllib when local model is offline or loading."""
    import urllib.request
    import urllib.parse
    sl = "zh-CN" if source_lang.lower() in ["zh", "zh-cn", "chinese"] else source_lang.lower()
    tl = "zh-CN" if target_lang.lower() in ["zh", "zh-cn", "chinese"] else target_lang.lower()
    try:
        url = f"https://translate.googleapis.com/translate_a/single?client=gtx&sl={sl}&tl={tl}&dt=t&q={urllib.parse.quote(text)}"
        req = urllib.request.Request(url, headers={"User-Agent": "Mozilla/5.0"})
        with urllib.request.urlopen(req, timeout=6) as resp:
            data = json.loads(resp.read().decode("utf-8"))
            if isinstance(data, list) and isinstance(data[0], list):
                translated_str = "".join(it[0] for it in data[0] if it and it[0])
                if translated_str:
                    return translated_str
    except Exception as exc:
        logger.warning(f"Fallback online translation failed: {exc}")
    return text


def _load_opus_translator(source_lang: str, target_lang: str) -> Tuple[Any, Any, str]:
    pair = (source_lang, target_lang)
    model_id, local_dir = _OPUS_MODELS[pair]
    cache_key = f"{source_lang}-{target_lang}"
    if cache_key in _opus_translators:
        tokenizer, model = _opus_translators[cache_key]
        return tokenizer, model, model_id

    with _opus_lock:
        if cache_key in _opus_translators:
            tokenizer, model = _opus_translators[cache_key]
            return tokenizer, model, model_id

        local_weights = local_dir / "pytorch_model.bin"
        if local_weights.is_file() and (local_dir / "config.json").is_file():
            model_ref = str(local_dir)
            local_only = True
        else:
            model_ref = model_id
            local_only = os.getenv("HF_HUB_OFFLINE", "0").lower() in {"1", "true", "yes"}

        try:
            from transformers import AutoModelForSeq2SeqLM, AutoTokenizer

            logger.info(f"Loading local CPU translation model {model_id} from {model_ref}")
            tokenizer = AutoTokenizer.from_pretrained(model_ref, local_files_only=local_only)
            model = AutoModelForSeq2SeqLM.from_pretrained(model_ref, local_files_only=local_only)
            model.to("cpu")
            model.eval()
            _opus_translators[cache_key] = (tokenizer, model)
            _opus_load_errors.pop(cache_key, None)
            logger.info(f"Loaded local CPU translation model {model_id}")
            return tokenizer, model, model_id
        except Exception as exc:
            _opus_load_errors[cache_key] = str(exc)
            raise


def _translate_with_opus(text: str, source_lang: str, target_lang: str) -> Tuple[str, str]:
    tokenizer, model, model_id = _load_opus_translator(source_lang, target_lang)
    model_input = f">>cmn_Hans<< {text}" if (source_lang, target_lang) == ("en", "zh") else text
    encoded = tokenizer(model_input, return_tensors="pt", truncation=True, max_length=512)
    with torch.inference_mode():
        generated = model.generate(
            **encoded,
            max_new_tokens=256,
            num_beams=4,
            early_stopping=True,
        )
    return tokenizer.decode(generated[0], skip_special_tokens=True).strip(), model_id


def _translate_chunk_with_model(text: str, source_lang: str, target_lang: str) -> Tuple[str, str]:
    """Translate using local OPUS-MT for zh/en, with graceful online fallbacks."""
    if not text or not text.strip():
        return "", "none"

    source = source_lang.lower().split("-")[0]
    target = target_lang.lower().split("-")[0]
    pair = (source, target)
    if pair in _OPUS_MODELS:
        try:
            return _translate_with_opus(text, source, target)
        except Exception as exc:
            logger.warning(f"Local OPUS-MT {source}-{target} unavailable; using fallback: {exc}")
    elif _mh.is_loaded:
        try:
            return _generate_translation(text, source, target), "MonkeyOCRv2-B-Parsing"
        except Exception as exc:
            logger.warning(f"Local MonkeyOCR translation failed, using fallback: {exc}")

    fallback = _online_translate_fallback(text, source, target)
    return fallback, "Google Translate fallback" if fallback != text else "Source text (fallback unavailable)"


def _translate_chunk(text: str, source_lang: str, target_lang: str) -> str:
    return _translate_chunk_with_model(text, source_lang, target_lang)[0]


@app.post("/api/v1/translate")
async def translate(
    text: str = Form(...),
    source_lang: str = Form(default="zh"),
    target_lang: str = Form(default="id"),
    direction: Optional[str] = Form(default=None),
):
    """
    Terjemahan teks tunggal menggunakan MonkeyOCR v2-B-Parsing atau Neural Translation.
    Mendukung pasangan bahasa arbitrer (source_lang/target_lang atau direction).
    """
    if direction and "-" in direction:
        parts = direction.split("-")
        source_lang = parts[0]
        target_lang = parts[1]

    translated, model_name = await run_in_threadpool(
        _translate_chunk_with_model, text, source_lang, target_lang
    )

    return {
        "status": "success",
        "original": text,
        "translated": translated,
        "model": model_name,
        "source_lang": source_lang,
        "target_lang": target_lang,
    }


@app.post("/api/v1/translate-document")
async def translate_document(
    file: UploadFile = File(...),
    source_lang: str = Form(default="en"),
    target_lang: str = Form(default="zh"),
    direction: Optional[str] = Form(default=None),
    max_chars_per_chunk: int = Form(default=1200),
):
    """
    Terjemahan seluruh dokumen PDF halaman per halaman.
    """
    if direction and "-" in direction:
        parts = direction.split("-")
        source_lang = parts[0]
        target_lang = parts[1]

    content = await file.read()
    filename = file.filename or "document"
    is_pdf = filename.lower().endswith(".pdf") or (file.content_type or "").startswith("application/pdf")

    if not is_pdf:
        return {
            "status": "error",
            "error": "Hanya file PDF yang didukung untuk terjemahan dokumen.",
            "model": "MonkeyOCRv2-B-Parsing (Local CPU)",
        }

    if not HAS_PDFPLUMBER:
        return {
            "status": "error",
            "error": "pdfplumber tidak tersedia — tidak dapat mengekstrak teks PDF.",
            "model": "MonkeyOCRv2-B-Parsing (Local CPU)",
        }

    pages: List[Dict[str, Any]] = []
    full_original_parts: List[str] = []
    full_translated_parts: List[str] = []
    models_used = set()

    try:
        with pdfplumber.open(io.BytesIO(content)) as pdf:
            total_pages = len(pdf.pages)
            for idx, page in enumerate(pdf.pages, start=1):
                page_w = float(page.width)
                page_h = float(page.height)
                words = page.extract_words(x_tolerance=4, y_tolerance=4)
                # Urutkan kata berdasarkan posisi (top, then x0) untuk membaca alami
                words.sort(key=lambda w: (round(w["top"], 1), w["x0"]))
                page_text = " ".join(w["text"] for w in words if w["text"].strip())

                # Potong teks halaman menjadi chunk
                chunks = []
                buf = ""
                for word in page_text.split(" "):
                    if len(buf) + len(word) + 1 > max_chars_per_chunk and buf:
                        chunks.append(buf)
                        buf = word
                    else:
                        buf = (buf + " " + word).strip() if buf else word
                if buf:
                    chunks.append(buf)

                translated_chunks = []
                for chunk in chunks:
                    translated, model_name = await run_in_threadpool(
                        _translate_chunk_with_model, chunk, source_lang, target_lang
                    )
                    translated_chunks.append(translated)
                    models_used.add(model_name)
                page_translation = "\n".join(translated_chunks)

                pages.append({
                    "page": idx,
                    "page_w": page_w,
                    "page_h": page_h,
                    "original": page_text,
                    "translated": page_translation,
                    "word_count": len(words),
                })

                full_original_parts.append(f"--- Halaman {idx} ---\n{page_text}")
                full_translated_parts.append(f"--- Halaman {idx} ---\n{page_translation}")

    except Exception as exc:
        logger.error(f"translate-document gagal: {exc}")
        logger.error(traceback.format_exc())
        return {
            "status": "error",
            "error": str(exc),
            "model": "Helsinki-NLP OPUS-MT / fallback",
        }

    return {
        "status": "success",
        "filename": filename,
        "source_lang": source_lang,
        "target_lang": target_lang,
        "total_pages": total_pages,
        "pages": pages,
        "full_original": "\n\n".join(full_original_parts),
        "full_translated": "\n\n".join(full_translated_parts),
        "model": ", ".join(sorted(models_used)) or "No translation chunks",
    }


# ─────────────────────────────────────────────────────────────
if __name__ == "__main__":
    import uvicorn
    uvicorn.run(app, host="0.0.0.0", port=8000, reload=False)
