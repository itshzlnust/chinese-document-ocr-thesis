import * as pdfjsLib from 'pdfjs-dist';
import { DocumentBlock, DocumentWordToken } from '../types';
import { getDictionaryEntry } from '../data/cc_cedict_sample';

// Set PDF.js Global Worker
pdfjsLib.GlobalWorkerOptions.workerSrc = `https://cdnjs.cloudflare.com/ajax/libs/pdf.js/3.11.174/pdf.worker.min.js`;

/** Returns true if text contains Chinese characters */
const hasHanzi = (text: string) => /[\u4e00-\u9fa5]/.test(text);

/** Returns true if text is valid Latin/English text */
const isEnglish = (text: string): boolean => {
  const trimmed = text.trim();
  if (!trimmed) return false;
  if (!/[a-zA-Z]/.test(trimmed)) return false;
  return /^[a-zA-Z0-9\s\-'.,!?&/()]+$/.test(trimmed);
};

/** Filter to keep only Hanzi or English tokens, rejecting pure numbers, symbols, and single punctuation */
const shouldIncludeToken = (text: string): boolean => {
  const trimmed = text.trim().replace(/^[0-9\s\.,:;、，。！？\(\)\[\]#\-—–]+|[0-9\s\.,:;、，。！？\(\)\[\]#\-—–]+$/g, '');
  if (trimmed.length === 0) return false;
  return hasHanzi(trimmed) || isEnglish(trimmed);
};

export class OCRScannerService {
  /**
   * Scans a PDF document using PDF.js text layer extraction to get word-level bounding boxes
   */
  public static async scanPDFDocument(file: File, pageNum = 1): Promise<DocumentBlock[]> {
    try {
      const arrayBuffer = await file.arrayBuffer();
      const loadingTask = pdfjsLib.getDocument({ data: arrayBuffer });
      const pdf = await loadingTask.promise;
      const validPageNum = Math.min(Math.max(1, pageNum), pdf.numPages);
      const page = await pdf.getPage(validPageNum);

      const viewport = page.getViewport({ scale: 1.0 });
      const textContent = await page.getTextContent();

      const tokens: DocumentWordToken[] = [];
      let fullText = '';

      for (let i = 0; i < textContent.items.length; i++) {
        const item = textContent.items[i] as any;
        const str = item.str ? item.str.trim() : '';

        if (!str || str.length === 0) continue;

        // Extract transform matrix [scaleX, skewY, skewX, scaleY, translateX, translateY]
        const tx = item.transform;
        const xPdf = tx[4];
        const yPdf = tx[5];
        const fontSize = Math.abs(tx[3]) || item.height || 12;
        const itemWidth = item.width || (str.length * fontSize * 0.6);

        // Convert PDF coordinates (origin at bottom-left) to Viewport Percentage (origin at top-left)
        const leftPx = xPdf;
        const topPx = viewport.height - yPdf - fontSize;

        const xPercent = Math.min(Math.max(0.5, (leftPx / viewport.width) * 100), 96);
        const yPercent = Math.min(Math.max(0.5, (topPx / viewport.height) * 100), 96);
        const widthPercent = Math.min(Math.max(1.8, (itemWidth / viewport.width) * 100), 96);
        const heightPercent = Math.min(Math.max(1.6, ((fontSize * 1.3) / viewport.height) * 100), 16);

        fullText += str + ' ';

        // Perform Word-Level Segmentation on text item
        const wordTokens = this.segmentStringIntoWordTokens(str, {
          x: Number(xPercent.toFixed(2)),
          y: Number(yPercent.toFixed(2)),
          width: Number(widthPercent.toFixed(2)),
          height: Number(heightPercent.toFixed(2)),
        });

        tokens.push(...wordTokens);
      }

      if (tokens.length > 0) {
        return [
          {
            id: `scanned-pdf-block-1`,
            bbox: { x: 1, y: 1, width: 98, height: 98 },
            chineseText: fullText.substring(0, 150),
            indonesianTranslation: 'Teks dokumen PDF teridentifikasi secara word-level.',
            tokens,
          },
        ];
      }

      return [];
    } catch (err) {
      console.warn('PDF text layer extraction fallback:', err);
      return [];
    }
  }

  /**
   * Segments a Chinese/English text line into 1–3 character Chinese words and English words
   */
  private static segmentLineIntoWords(line: string): string[] {
    const result: string[] = [];
    // Split by whitespace or non-Hanzi boundaries
    const chunks = line.split(/(\s+|[a-zA-Z0-9\-_]+|[，。！？、：；（）\(\)\[\]])/);

    for (const chunk of chunks) {
      if (!chunk) continue;

      if (hasHanzi(chunk)) {
        // Group Chinese characters into 2-character words (or 3-chars if remaining)
        let i = 0;
        while (i < chunk.length) {
          if (i + 2 <= chunk.length) {
            result.push(chunk.substring(i, i + 2));
            i += 2;
          } else {
            result.push(chunk.substring(i, i + 1));
            i += 1;
          }
        }
      } else {
        result.push(chunk);
      }
    }

    return result;
  }

  /**
   * Segments a string (line or phrase) into individual word tokens with tight sub-bounding boxes
   */
  private static segmentStringIntoWordTokens(
    fullStr: string,
    itemBbox: { x: number; y: number; width: number; height: number }
  ): DocumentWordToken[] {
    const tokens: DocumentWordToken[] = [];
    const trimmed = fullStr.trim();
    if (!trimmed) return tokens;

    const words = this.segmentLineIntoWords(trimmed);
    const totalChars = Math.max(trimmed.length, 1);
    let charOffset = 0;

    for (let i = 0; i < words.length; i++) {
      const word = words[i];
      const clean = word.trim().replace(/^[0-9\s\.,:;、，。！？\(\)\[\]#\-—–]+|[0-9\s\.,:;、，。！？\(\)\[\]#\-—–]+$/g, '');
      if (!clean || !shouldIncludeToken(clean)) {
        charOffset += word.length;
        continue;
      }

      const wordRatio = word.length / totalChars;
      const startRatio = charOffset / totalChars;

      const wordX = Number((itemBbox.x + itemBbox.width * startRatio).toFixed(2));
      const wordWidth = Number((itemBbox.width * wordRatio).toFixed(2));

      tokens.push(
        this.createTokenFromText(clean, {
          x: Math.min(Math.max(wordX, 0.5), 96),
          y: itemBbox.y,
          width: Math.max(wordWidth, 1.8),
          height: itemBbox.height,
        })
      );

      charOffset += word.length;
    }

    return tokens;
  }

  /**
   * Generates token info with dictionary lookup or English transliteration
   */
  private static createTokenFromText(
    text: string,
    bbox: { x: number; y: number; width: number; height: number }
  ): DocumentWordToken {
    const hasChinese = hasHanzi(text);

    if (hasChinese) {
      const dict = getDictionaryEntry(text);
      return {
        ...dict,
        id: `scanned-tok-${Math.random().toString(36).substring(2, 9)}`,
        bbox,
      };
    }

    // English word token
    return {
      id: `scanned-en-tok-${Math.random().toString(36).substring(2, 9)}`,
      chinese: text,
      pinyin: text.toLowerCase(),
      hskLevel: 1,
      radical: '🐵 Word-Level OCR',
      indonesianDef: `Word-level text detected: "${text}". Identified via document layout scanner.`,
      englishDef: `Scanned word item: "${text}".`,
      grammarNotes: `Word-level token: "${text}" at coordinates (${bbox.x}%, ${bbox.y}%).`,
      examples: [
        {
          id: `ex-word-1`,
          chinese: text,
          pinyin: text.toLowerCase(),
          indonesian: `Word item: ${text}`,
        },
      ],
      bbox,
    };
  }
}
