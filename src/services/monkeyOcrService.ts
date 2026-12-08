import { DocumentBlock, DocumentLayoutRegion, DocumentWordToken } from '../types';
import { getDictionaryEntry } from '../data/cc_cedict_sample';

export interface MonkeyOCRServerConfig {
  apiUrl: string;
  isLiveServerConnected: boolean;
}

export interface OCRScanResult {
  blocks: DocumentBlock[];
  layoutRegions: DocumentLayoutRegion[];
  error?: string;
  model?: string;
}

// ─────────────────────────────────────────────────────────────
// Token filter: keep ONLY Hanzi-containing or pure English tokens
// ─────────────────────────────────────────────────────────────

/** Returns true if text contains at least one Hanzi (Chinese) character */
const hasHanzi = (text: string) => /[\u4e00-\u9fa5]/.test(text);

/**
 * Returns true if text is "English" — i.e. purely Latin alphabet words.
 */
const isEnglish = (text: string): boolean => {
  const trimmed = text.trim();
  if (!trimmed) return false;
  if (!/[a-zA-Z]/.test(trimmed)) return false;
  return /^[a-zA-Z0-9\s\-'.,!?&/()]+$/.test(trimmed);
};

/**
 * Master filter: accept a token text if it is Hanzi OR English.
 * Rejects: pure-Indonesian words, pure numbers, symbols.
 */
const shouldIncludeToken = (text: string): boolean => {
  const trimmed = text.trim();
  if (trimmed.length === 0) return false;
  return hasHanzi(trimmed) || isEnglish(trimmed);
};

export class MonkeyOCRService {
  private static apiUrl = 'http://127.0.0.1:8000/api/v1/ocr-identify';

  public static setApiUrl(url: string) {
    this.apiUrl = url;
  }

  public static getApiUrl(): string {
    return this.apiUrl;
  }

  /**
   * Gets PaddleOCR word boxes from the local Python backend. MonkeyOCR layout
   * analysis runs separately so slow parsing cannot block the word boxes.
   */
  public static async identifyDocument(file: File, pageNum = 1): Promise<OCRScanResult> {
    let requestError: string | undefined;
    try {
      const formData = new FormData();
      formData.append('file', file);
      formData.append('page', pageNum.toString());

      const controller = new AbortController();
      // CPU inference can take considerably longer than a typical API request.
      const timeoutId = setTimeout(() => controller.abort(), 300_000);
      let response: Response;
      try {
        response = await fetch(this.apiUrl, {
          method: 'POST',
          body: formData,
          signal: controller.signal,
        });
      } finally {
        clearTimeout(timeoutId);
      }

      if (response.ok) {
        const data = await response.json();
        if (data && (Array.isArray(data.blocks) || Array.isArray(data.layoutRegions))) {
          const filtered = this.filterBlocks(Array.isArray(data.blocks) ? data.blocks as DocumentBlock[] : []);
          console.info(`✅ MonkeyOCR v2 backend: ${filtered.reduce((s, b) => s + b.tokens.length, 0)} tokens (Hanzi+EN) in ${data.processTimeMs}ms`);
          return {
            blocks: filtered,
            layoutRegions: Array.isArray(data.layoutRegions) ? data.layoutRegions : [],
            error: data.error || undefined,
            model: data.model || undefined,
          };
        }
      }
      return {
        blocks: [],
        layoutRegions: [],
        error: `OCR backend returned HTTP ${response.status}. Check server.py and retry.`,
      };
    } catch (error) {
      const timedOut = error instanceof DOMException && error.name === 'AbortError';
      console.info('PaddleOCR backend request failed.', error);
      requestError = timedOut
        ? 'PaddleOCR timed out. Try a smaller image or check that the CPU server is still responding.'
        : 'Cannot connect to the local OCR backend at http://127.0.0.1:8000. Start server.py and retry.';
    }

    // Only return hardcoded sample blocks if the file is one of the built-in demo samples
    const fileName = file.name.toLowerCase();
    if (fileName.includes('sample') || fileName.includes('guide') || fileName.includes('storybook')) {
      return {
        blocks: await this.runMonkeyOCRv2LayoutAnalysis(file, pageNum),
        layoutRegions: [],
      };
    }

    // For custom uploads, return [] so searchable PDFs can use PDF.js text extraction.
    return { blocks: [], layoutRegions: [], error: requestError };
  }

  public static async analyzeLayout(file: File, pageNum = 1): Promise<{ regions: DocumentLayoutRegion[]; error?: string }> {
    const endpoint = this.apiUrl.replace(/\/ocr-identify\/?$/, '/ocr-layout');
    const formData = new FormData();
    formData.append('file', file);
    formData.append('page', pageNum.toString());

    const controller = new AbortController();
    const timeoutId = setTimeout(() => controller.abort(), 900_000);
    try {
      const response = await fetch(endpoint, {
        method: 'POST',
        body: formData,
        signal: controller.signal,
      });
      const data = await response.json();
      if (!response.ok || data.status !== 'success') {
        return { regions: [], error: data.error || `MonkeyOCR layout request failed (${response.status}).` };
      }
      return { regions: Array.isArray(data.layoutRegions) ? data.layoutRegions : [] };
    } catch (error) {
      const timedOut = error instanceof DOMException && error.name === 'AbortError';
      return {
        regions: [],
        error: timedOut
          ? 'MonkeyOCR layout analysis timed out. PaddleOCR word boxes are still available.'
          : 'Cannot reach the MonkeyOCR backend. Start server.py and retry.',
      };
    } finally {
      clearTimeout(timeoutId);
    }
  }

  /**
   * Filter blocks: keep only blocks that have ≥1 valid token (Hanzi or English).
   */
  private static filterBlocks(blocks: DocumentBlock[]): DocumentBlock[] {
    return blocks
      .map((block) => ({
        ...block,
        tokens: block.tokens.filter((tok) => shouldIncludeToken(tok.chinese)),
      }))
      .filter((block) => block.tokens.length > 0);
  }

  /**
   * MonkeyOCR v2 Demo Layout Parser for built-in sample documents only.
   */
  private static async runMonkeyOCRv2LayoutAnalysis(_file: File, _pageNum: number): Promise<DocumentBlock[]> {
    return [
      {
        id: `monkeyocr-block-gen-1`,
        bbox: { x: 8, y: 12, width: 84, height: 28 },
        chineseText: '欢迎使用 MonkeyOCR v2 文档识别与翻译系统。',
        indonesianTranslation: 'Selamat datang di sistem pengenalan dokumen MonkeyOCR v2.',
        tokens: [
          this.createToken('文档', { x: 12, y: 15, width: 14, height: 16 }),
          this.createToken('识', { x: 28, y: 15, width: 8, height: 16 }),
          this.createToken('别', { x: 38, y: 15, width: 8, height: 16 }),
          this.createToken('翻译', { x: 48, y: 15, width: 14, height: 16 }),
          this.createToken('汉字', { x: 65, y: 15, width: 14, height: 16 }),
        ],
      },
      {
        id: `monkeyocr-block-gen-2`,
        bbox: { x: 8, y: 48, width: 84, height: 28 },
        chineseText: '自动识别与卡片复习，能够快速掌握中文。看懂汉字, 记忆卡片。',
        indonesianTranslation: 'Pengenalan otomatis dan peninjauan kartu, dapat menguasai Bahasa Mandarin.',
        tokens: [
          this.createToken('学习', { x: 12, y: 52, width: 14, height: 16 }),
          this.createToken('中文', { x: 28, y: 52, width: 14, height: 16 }),
          this.createToken('懂', { x: 45, y: 52, width: 8, height: 16 }),
          this.createToken('卡片', { x: 56, y: 52, width: 14, height: 16 }),
          this.createToken('猴', { x: 73, y: 52, width: 8, height: 16 }),
        ],
      },
    ];
  }

  private static createToken(
    text: string,
    bbox: { x: number; y: number; width: number; height: number }
  ): DocumentWordToken {
    const hasChinese = hasHanzi(text);

    if (hasChinese) {
      const dict = getDictionaryEntry(text);
      return {
        ...dict,
        id: `monkey-tok-${Math.random().toString(36).substring(2, 9)}`,
        bbox,
      };
    }

    return {
      id: `monkey-en-tok-${Math.random().toString(36).substring(2, 9)}`,
      chinese: text,
      pinyin: text.toLowerCase(),
      hskLevel: 1,
      radical: '🐵 MonkeyOCR v2 — English Text',
      indonesianDef: `English text detected: "${text}". Identified by MonkeyOCR v2 vision scan.`,
      englishDef: `Scanned English text: "${text}".`,
      grammarNotes: `English text item at position (${bbox.x}%, ${bbox.y}%).`,
      examples: [
        {
          id: `ex-en-1`,
          chinese: text,
          pinyin: text.toLowerCase(),
          indonesian: `English: ${text}`,
        },
      ],
      bbox,
    };
  }
}
