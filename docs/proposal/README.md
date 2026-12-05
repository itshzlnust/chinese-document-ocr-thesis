# Chapter 3 proposal assets

These editable SVG figures and the static UI mockup summarize the proposed LexiDoc workflow. They distinguish pretrained-model inference from model pretraining and describe the custom SM2 scheduler; the proposal does not claim MonkeyOCRv2 or OPUS-MT retraining.

| Asset | Suggested proposal use |
| --- | --- |
| [LexiDoc system architecture](figures/lexidoc-architecture.svg) | Overall browser, API, OCR, translation, scheduler, and persistence components |
| [MonkeyOCR v2 parsing flow](figures/monkeyocrv2-pipeline.svg) | Page rendering, document parsing, structured text/layout output, and reader use |
| [MonkeyOCRv2 internal architecture](figures/monkeyocrv2-architecture.svg) | Pixel-reconstruction and text-generation pretraining objectives versus layout detection, crop recognition, and structured parsing inference |
| [OPUS-MT translation flow](figures/opus-mt-translation-flow.svg) | Bidirectional pretrained translation for selected text units |
| [OPUS-MT neural architecture](figures/opus-mt-neural-architecture.svg) | Marian Transformer encoder/decoder layers, self-attention, cross-attention, token generation, and direction-specific checkpoints |
| [SM2 review scheduling flow](figures/sm2-scheduling-flow.svg) | Recall grades, easiness update, interval selection, and saved review state |
| [Chapter 3 low-fidelity wireframe](../../public/proposal/chapter3-mockup.html) | Grayscale layout for the dashboard, split-screen reader, vocabulary popup, flashcards, and daily review |
| [DSRM research framework](figures/dsrm-research-framework.svg) | Peffers et al.'s six DSRM activities mapped to LexiDoc inputs, artifact, evidence, and outputs |
| [Research flowchart](figures/research-flowchart.svg) | Operational study steps for paired OCR/translation evaluation, functional checks, revision, and thesis communication |
| [Chapter 3 DSRM methodology draft](chapter3-dsrm-methodology.md) | Thesis-ready research design, DSRM phase table, data, measures, and scope notes |

The evaluation helper is at [`tools/evaluate_metrics.py`](../../tools/evaluate_metrics.py). It needs paired, line-aligned reference and system-output text. Use CER for OCR transcription and BLEU for translation against human references; the example PDF in the Drive folder is not itself a ground-truth transcript.

In the MonkeyOCRv2 figure, pixel reconstruction is shown only as a pretraining objective. The paper transfers the visual encoder and discards the pretraining vision and text decoders for downstream parsing. Its parsing model uses a vision encoder, MLP projector, and Qwen3-0.6B LLM to predict layout, recognize cropped elements, and assemble the structured result. The OPUS-MT figure follows the app's Marian Transformer checkpoints: six encoder layers, six decoder layers, eight attention heads, and 512-dimensional model states; these are not LSTM models. See [the MonkeyOCRv2 paper](https://arxiv.org/abs/2607.11562) and the [zh→en](https://huggingface.co/Helsinki-NLP/opus-mt-zh-en/blob/main/config.json) / [en→zh](https://huggingface.co/Helsinki-NLP/opus-mt-en-zh/blob/main/config.json) checkpoint configurations.
