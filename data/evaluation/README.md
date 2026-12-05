# Evaluation data format

Put paired UTF-8 reference and system-output files here, one matching example
per line, in the same order. For OCR, each reference line must be a human-
verified transcription of the corresponding input page or image. For translation
BLEU, each reference line must be a human translation for the same source item.

Run from the repository root:

```powershell
python tools/evaluate_metrics.py --references data/evaluation/references.txt --hypotheses data/evaluation/hypotheses.txt
```

The script reports character error rate (CER) and unsmoothed corpus BLEU-4 on
the 0–1 scale. CER normalizes Unicode with NFKC and ignores whitespace. BLEU
uses character tokens for CJK text and word/punctuation tokens for Latin text by
default; choose `--bleu-tokenization char` or `word` to override it.

The thesis/reference folder currently contains a sample Chinese document PDF,
but no verified transcription paired with it. That file alone cannot produce a
valid CER or BLEU score. Do not treat OCR output as its own reference.

## Suggested public evaluation sets

- **OCR CER / MonkeyOCRv2:** [OmniDocBench](https://huggingface.co/datasets/opendatalab/OmniDocBench) pairs 1,651 PDF-page images with JSON annotations, including text recognition labels, text-line spans, and reading order. It includes Chinese and English content and academic-document pages, so it is a good external test for page-level document parsing. The official evaluator reports normalized text edit distance; for CER, flatten the recognized text and matching reference text in reading order and create one paired line per page for this helper. The dataset is licensed for research use, not commercial use.
- **Translation BLEU / OPUS-MT:** [FLORES-200](https://huggingface.co/datasets/facebook/flores) `devtest` provides 1,012 aligned sentences per language, including English (`eng_Latn`) and Simplified Chinese (`zho_Hans`). Use `dev` for pipeline checks and reserve `devtest` for the reported evaluation. FLORES reports SentencePiece-tokenized spBLEU and chrF++; use its provided SentencePiece procedure for a comparable spBLEU result. This helper's default CJK BLEU uses character tokens, so label it as custom character-token BLEU rather than standard FLORES spBLEU. FLORES-200 is CC BY-SA 4.0.

FLORES-200 is general-domain rather than academic prose. If the proposal claims performance on thesis reading, supplement it with a held-out set of passages from the target document domain and independent human references. Keep those passages out of prompt tuning and report the set separately from FLORES.
