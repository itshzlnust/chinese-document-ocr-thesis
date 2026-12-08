export interface BoundingBox {
  x: number; // percentage (0-100) or pixel
  y: number;
  width: number;
  height: number;
}

export interface ExampleSentence {
  id: string;
  chinese: string;
  pinyin: string;
  indonesian: string;
  english?: string;
}

export interface HanziStrokeData {
  character: string;
  strokes: string[]; // SVG path strings
  medians?: number[][][]; // Optional stroke skeleton points
  radicals?: string[];
}

export interface WordInfo {
  id: string;
  chinese: string;
  pinyin: string;
  hskLevel: number;
  radical: string;
  indonesianDef: string;
  englishDef: string;
  grammarNotes: string;
  examples: ExampleSentence[];
  dictionarySource?: string;
  dictionaryNote?: string;
  strokeData?: HanziStrokeData;
  bbox?: BoundingBox;
}

export interface DocumentWordToken extends WordInfo {
  bbox: BoundingBox; // Relative bounding box on image (0-100%)
  bboxSource?: string; // OCR engine that provided the box geometry
  sourceSentence?: string;
  lineIndex?: number;
}

export interface DocumentLayoutRegion {
  id: string;
  bbox: BoundingBox;
  label: string;
  content?: string;
  source: string;
}

export interface DocumentBlock {
  id: string;
  bbox: BoundingBox;
  chineseText: string;
  indonesianTranslation: string;
  tokens: DocumentWordToken[];
}

export interface OCRDocument {
  id: string;
  title: string;
  type: 'image' | 'pdf';
  imageUrl: string;
  width: number;
  height: number;
  blocks: DocumentBlock[];
  layoutRegions?: DocumentLayoutRegion[];
  fullChineseText: string;
  fullIndonesianText: string;
  pdfPageNumber?: number;
  pdfTotalPages?: number;
  fileObj?: File;
  ocrError?: string;
  ocrModel?: string;
  layoutError?: string;
}

export interface Flashcard {
  id: string;
  character: string;
  pinyin: string;
  hskLevel: number;
  radical: string;
  indonesianDef: string;
  englishDef: string;
  grammarNotes: string;
  examples: ExampleSentence[];
  addedAt: string;
  masteryLevel: number; // 0 to 5
  nextReviewDate?: string;
  tags?: string[];
  // SM2 Spaced Repetition fields as per LexiDoc proposal
  sourceSentence?: string;
  easinessFactor?: number; // EF (default 2.5)
  repetitionCount?: number; // n (review count)
  intervalDays?: number; // I(n)
  lastQualityGrade?: number; // q (1 to 5)
}

export type ActiveTab = 'dashboard' | 'reader' | 'translator' | 'flashcards' | 'api-settings';
