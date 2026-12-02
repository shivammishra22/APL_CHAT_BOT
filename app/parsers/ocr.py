"""Tesseract OCR with light pre-processing + confidence filtering.
Optional: caption figures with an Ollama vision model (ENABLE_VISION_CAPTIONS=true)."""
import base64
import io
import logging
from dataclasses import dataclass

import pytesseract
from PIL import Image, ImageOps

from app.config import get_settings

logger = logging.getLogger(__name__)


_cmd = get_settings().tesseract_cmd
if _cmd:
    pytesseract.pytesseract.tesseract_cmd = _cmd

    

@dataclass
class OcrResult:
    text: str
    confidence: float  # mean word confidence 0-100


def preprocess(img: Image.Image) -> Image.Image:
    img = ImageOps.exif_transpose(img)
    if img.mode not in ("L", "RGB"):
        img = img.convert("RGB")
    gray = ImageOps.grayscale(img)
    # Upscale small images: Tesseract works best around 300 DPI (~30px letter height)
    if min(gray.size) < 1000:
        scale = 1000 / min(gray.size)
        gray = gray.resize((int(gray.width * scale), int(gray.height * scale)), Image.LANCZOS)
    return ImageOps.autocontrast(gray)


def ocr_image(img: Image.Image, psm: int = 3) -> OcrResult:
    s = get_settings()
    proc = preprocess(img)
    config = f"--oem 3 --psm {psm}"
    data = pytesseract.image_to_data(proc, lang=s.ocr_lang, config=config,
                                     output_type=pytesseract.Output.DICT)
    confs = [float(c) for c, w in zip(data["conf"], data["text"]) if w.strip() and float(c) >= 0]
    confidence = sum(confs) / len(confs) if confs else 0.0
    text = pytesseract.image_to_string(proc, lang=s.ocr_lang, config=config)
    return OcrResult(text=text.strip(), confidence=round(confidence, 1))


def ocr_is_usable(res: OcrResult, min_chars: int = 20) -> bool:
    return len(res.text) >= min_chars and res.confidence >= get_settings().ocr_min_confidence


def caption_image(img: Image.Image) -> str | None:
    """Describe a chart/diagram/photo with a local vision model. Returns None if disabled/failed."""
    s = get_settings()
    if not s.enable_vision_captions:
        return None
    try:
        from langchain_core.messages import HumanMessage
        from langchain_ollama import ChatOllama

        buf = io.BytesIO()
        img.convert("RGB").save(buf, format="PNG")
        b64 = base64.b64encode(buf.getvalue()).decode()
        llm = ChatOllama(model=s.vision_model, base_url=s.ollama_base_url, temperature=0)
        msg = HumanMessage(content=[
            {"type": "text", "text": (
                "Describe this image for a company knowledge base. Transcribe all visible text, "
                "numbers and labels exactly. If it is a chart or table, list its values.")},
            {"type": "image_url", "image_url": f"data:image/png;base64,{b64}"},
        ])
        return llm.invoke([msg]).content.strip() or None
    except Exception as e:  # never fail ingestion because of captions
        logger.warning("Vision caption failed: %s", e)
        return None