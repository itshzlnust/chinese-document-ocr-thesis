# Chapter 3 Draft: Research Methodology (DSRM)

> Drafted for the proposal **Development of LexiDoc: A Document-Based Chinese-English Learning Space for Reading, Translating, and Reviewing Vocabulary**. This is a proposed procedure; report activities and results in past tense only after they have been completed.

## 3.1 Research Design

This study adopts the Design Science Research Methodology (DSRM) because its main contribution is a designed information-system artifact: the LexiDoc prototype. The study will develop the prototype, demonstrate it through representative learning tasks, and evaluate its technical performance and functional behavior. The process follows the six DSRM activities described by Peffers et al. (2007): problem identification and motivation, definition of solution objectives, design and development, demonstration, evaluation, and communication.

The study uses pretrained model checkpoints and a custom application workflow. It does not claim to retrain MonkeyOCRv2 or OPUS-MT. The artifact combines document parsing, translation, vocabulary support, and spaced-repetition review in one reading workflow.

## 3.2 Research Framework

The framework links the learning problem and prior knowledge to a software artifact and evidence about its performance. The primary artifact is the LexiDoc web application, including its document reader, pretrained OCR and translation integrations, vocabulary-card workflow, and SM2 scheduler.

![DSRM research framework applied to LexiDoc](figures/dsrm-research-framework.svg)

The study begins with the problem context and relevant literature, then defines objectives and evaluation criteria. Design and development produce the prototype. Demonstration exercises the intended user workflow. Evaluation compares the artifact with the predefined requirements and reports OCR, translation, and functional results. If a requirement is not met, the relevant design or implementation is revised and the affected evaluation is repeated. The final outputs are the prototype, a reproducible evaluation record, and the research report.

## 3.3 DSRM Activities

| DSRM activity | Proposed research procedure | Evidence or output |
| --- | --- | --- |
| 1. Identify the problem and motivate | Review the project references and related work; describe the difficulty of moving between Chinese document text, translation, and vocabulary review; define the study context and scope. Any learner needs not already evidenced by the project materials should be described as assumptions or elicited before being presented as findings. | Problem statement, scope, and requirements sources |
| 2. Define objectives for a solution | Convert the problem into measurable objectives: accept a supported document, return recognized text and layout, translate Chinese-English text in both directions, support word-level lookup and saving, and schedule card reviews from recall grades. Set evaluation measures and any acceptance criteria before collecting final results. | Objectives and evaluation plan |
| 3. Design and develop the artifact | Design the interface, data flow, and service boundaries; implement the web client and API workflow; connect pretrained MonkeyOCRv2-B-Parsing and OPUS-MT zh-en/en-zh; implement vocabulary-card persistence and the custom SM2 scheduling rules. Record model versions and configuration. | LexiDoc prototype, source code, interface, and technical documentation |
| 4. Demonstrate the artifact | Run a scripted end-to-end scenario: upload a Chinese document, inspect recognized page text and reading order, select a term, obtain a translation, save the term with its source sentence, and complete a review grade. | Demonstration log, screenshots, and generated outputs |
| 5. Evaluate the artifact | Evaluate OCR and translation outputs against paired references; verify application requirements with a fixed functional test checklist; check scheduler results against expected SM2 cases. Report results against the objectives. If issues are found, revise the relevant component and repeat the affected checks. | CER, BLEU/spBLEU, functional results, scheduler checks, and limitations |
| 6. Communicate the research | Document the motivation, objectives, artifact, design decisions, demonstration, evaluation method, results, and limitations in the final project report and presentation. | Thesis chapters, figures, results tables, and presentation |

## 3.4 Evaluation Data and Measures

### OCR transcription

Use the public [OmniDocBench dataset](https://huggingface.co/datasets/opendatalab/OmniDocBench) as an external document-parsing evaluation source. It contains page images with block- and span-level text annotations and reading-order labels, including Chinese and English documents. For CER, choose a consistent comparison unit (page, block, or text line), join the reference and recognized text in the annotated reading order, and keep each output paired with its matching reference. The CER is:

`CER = (substitutions + deletions + insertions) / number of reference characters`

Report CER as a proportion or percentage and state the normalization and whitespace rules. OmniDocBench's own text metric is normalized edit distance, so a CER computed for this study should be identified as a supplementary measure, not as the benchmark's official score. The dataset is for research use and is not for commercial use.

### Machine translation

Use the [FLORES-200](https://huggingface.co/datasets/facebook/flores) English (`eng_Latn`) and Simplified Chinese (`zho_Hans`) parallel sentences. Use the `dev` split for pipeline development and keep the `devtest` split for final evaluation; the devtest split contains 1,012 aligned sentences per language. Compare each generated translation with its paired human reference. For comparison with published FLORES results, use the official SentencePiece-tokenized spBLEU procedure. If the project helper `tools/evaluate_metrics.py` is used instead, label its CJK character-token result as custom character-token BLEU; do not compare it directly with FLORES spBLEU. FLORES-200 is licensed CC BY-SA 4.0.

### Functional and scheduling verification

Use a fixed checklist and record each case as passed or failed. The minimum cases cover document upload and page handling; OCR text, bounding boxes, and reading order display; lookup-popup actions; both translation directions; saving and reopening a flashcard; and review grading. Test SM2 interval, repetition-count, easiness-factor, and next-review-date updates against predetermined input cases, including the lapse/Again path.

| Evaluation target | Input and comparison | Reported result |
| --- | --- | --- |
| OCR | OmniDocBench page/block/line image and annotated transcription, paired by ID | CER; optionally the official normalized text edit distance |
| Translation | FLORES-200 devtest source sentence and paired human translation | Corpus spBLEU with the FLORES tokenizer; optionally custom BLEU, clearly labeled |
| Application functions | Fixed task checklist against expected behavior | Passed cases / total cases, with failures described |
| SM2 scheduler | Fixed recall grades and known card states against expected intervals and dates | Case-by-case agreement and any implementation defects |

Record the dataset version, sample count, model checkpoint, decoding settings, preprocessing, software revision, and metric tokenizer with each result. Do not use the final evaluation split for prompt, parameter, or preprocessing tuning. Define any numeric acceptance threshold with the supervisor before testing; where no defensible threshold exists, report measured values without inventing a pass mark.

## 3.5 Scope and Interpretation

The base evaluation assesses document parsing, translation quality, application behavior, and scheduler correctness. These measures do not establish that learners improve their Chinese proficiency. A claim about learning gains would require a separate learner study with an approved participant protocol, comparison design, and learning outcome measure. A usability study may be added if it is required by the approved scope; its participant criteria, sample size, instrument, and consent procedure must be specified before data collection.

The sample thesis PDF is contextual material and is not a ground-truth OCR transcript. Any thesis pages used in a supplementary in-domain evaluation must have independently verified transcriptions and translations, and must be kept separate from development data.

## 3.6 Research Flow

![LexiDoc DSRM research flowchart](figures/research-flowchart.svg)

The flowchart expands the DSRM activities into operational steps. It separates paired-dataset model evaluation from application functional checks, merges their results for analysis, and returns unresolved requirements to the artifact revision step.

## References

- Peffers, K., Tuunanen, T., Rothenberger, M. A., & Chatterjee, S. (2007). A design science research methodology for information systems research. *Journal of Management Information Systems, 24*(3), 45-77. https://doi.org/10.2753/MIS0742-1222240302
- Ouyang, L., et al. (2024). *OmniDocBench: Benchmarking Diverse PDF Document Parsing with Comprehensive Annotations*. https://arxiv.org/abs/2412.07626
- NLLB Team. (2022). *No Language Left Behind: Scaling Human-Centered Machine Translation*. https://arxiv.org/abs/2207.04672
