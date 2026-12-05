#!/usr/bin/env python3
"""Compute CER and corpus BLEU from paired UTF-8 reference/hypothesis files.

Each input file contains one example per line, with matching lines in the same
order. CER ignores whitespace and compares Unicode code points. BLEU uses
character tokens for CJK text and word/punctuation tokens for Latin text unless
--bleu-tokenization selects a mode explicitly. BLEU is unsmoothed corpus BLEU-4.
"""

from __future__ import annotations

import argparse
import math
import re
import sys
import unicodedata
from collections import Counter
from pathlib import Path


CJK_RE = re.compile(r"[\u3400-\u4dbf\u4e00-\u9fff\uf900-\ufaff]")
WORD_PUNCT_RE = re.compile(r"\w+|[^\w\s]", re.UNICODE)


def normalize(text: str) -> str:
    return unicodedata.normalize("NFKC", text).strip()


def edit_distance(reference: list[str], hypothesis: list[str]) -> int:
    """Levenshtein distance using O(min(n, m)) memory."""
    if len(reference) < len(hypothesis):
        reference, hypothesis = hypothesis, reference
    previous = list(range(len(hypothesis) + 1))
    for row, ref_item in enumerate(reference, start=1):
        current = [row]
        for col, hyp_item in enumerate(hypothesis, start=1):
            current.append(min(
                current[-1] + 1,
                previous[col] + 1,
                previous[col - 1] + (ref_item != hyp_item),
            ))
        previous = current
    return previous[-1]


def bleu_tokens(text: str, mode: str) -> list[str]:
    text = normalize(text)
    if mode == "char" or (mode == "auto" and CJK_RE.search(text)):
        return [char for char in text if not char.isspace()]
    return WORD_PUNCT_RE.findall(text)


def corpus_bleu(references: list[str], hypotheses: list[str], mode: str) -> float:
    clipped = [0] * 4
    possible = [0] * 4
    ref_length = 0
    hyp_length = 0

    for reference, hypothesis in zip(references, hypotheses):
        ref_tokens = bleu_tokens(reference, mode)
        hyp_tokens = bleu_tokens(hypothesis, mode)
        ref_length += len(ref_tokens)
        hyp_length += len(hyp_tokens)
        for order in range(1, 5):
            ref_ngrams = Counter(
                tuple(ref_tokens[i:i + order])
                for i in range(max(0, len(ref_tokens) - order + 1))
            )
            hyp_ngrams = Counter(
                tuple(hyp_tokens[i:i + order])
                for i in range(max(0, len(hyp_tokens) - order + 1))
            )
            possible[order - 1] += sum(hyp_ngrams.values())
            clipped[order - 1] += sum(
                min(count, ref_ngrams[ngram])
                for ngram, count in hyp_ngrams.items()
            )

    if not ref_length or not hyp_length:
        return 0.0
    if any(total == 0 or match == 0 for match, total in zip(clipped, possible)):
        return 0.0
    brevity_penalty = min(1.0, math.exp(1 - ref_length / hyp_length))
    geometric_mean = math.exp(sum(
        0.25 * math.log(match / total)
        for match, total in zip(clipped, possible)
    ))
    return brevity_penalty * geometric_mean


def read_lines(path: Path) -> list[str]:
    try:
        return path.read_text(encoding="utf-8-sig").splitlines()
    except OSError as exc:
        raise ValueError(f"Cannot read {path}: {exc}") from exc


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--references", required=True, type=Path, help="UTF-8 ground-truth text, one example per line")
    parser.add_argument("--hypotheses", required=True, type=Path, help="UTF-8 OCR/translation output, paired line by line")
    parser.add_argument("--bleu-tokenization", choices=("auto", "char", "word"), default="auto")
    args = parser.parse_args()

    try:
        references = read_lines(args.references)
        hypotheses = read_lines(args.hypotheses)
    except ValueError as exc:
        parser.error(str(exc))
    if len(references) != len(hypotheses):
        parser.error(
            f"Line counts differ: {len(references)} references vs "
            f"{len(hypotheses)} hypotheses. Pair each output with one reference."
        )
    if not references:
        parser.error("The paired files are empty.")

    edits = 0
    reference_characters = 0
    for reference, hypothesis in zip(references, hypotheses):
        ref_chars = [c for c in normalize(reference) if not c.isspace()]
        hyp_chars = [c for c in normalize(hypothesis) if not c.isspace()]
        edits += edit_distance(ref_chars, hyp_chars)
        reference_characters += len(ref_chars)

    cer = edits / reference_characters if reference_characters else None
    bleu = corpus_bleu(references, hypotheses, args.bleu_tokenization)
    print(f"Examples: {len(references)}")
    if cer is None:
        print("CER: undefined (references contain no non-whitespace characters)")
    else:
        print(f"CER: {cer:.6f} ({cer * 100:.2f}%)")
        print(f"CER edits: {edits} / {reference_characters} reference characters")
    print(f"Corpus BLEU-4: {bleu:.6f} (0–1 scale; unsmoothed)")
    print(f"BLEU tokenization: {args.bleu_tokenization}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
