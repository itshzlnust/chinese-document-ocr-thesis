import { OCRDocument, DocumentBlock, DocumentLayoutRegion } from '../types';
import { PDFRendererService } from './pdfRenderer';
import { MonkeyOCRService } from './monkeyOcrService';
import { OCRScannerService } from './ocrScanner';

export class OCREngine {
  /**
   * Process custom uploaded file (image or PDF) with word-level OCR bounding box detection
   */
  public static async processCustomDocument(file: File, pageNum = 1): Promise<OCRDocument> {
    const isPdf = file.type.includes('pdf') || file.name.toLowerCase().endsWith('.pdf');
    let imageUrl = '';
    let pdfTotalPages = 1;

    if (isPdf) {
      // 1. Render PDF page to crisp Canvas image URL using PDFRendererService
      const pdfResult = await PDFRendererService.renderPDFPage(file, pageNum);
      imageUrl = pdfResult.dataUrl;
      pdfTotalPages = pdfResult.totalPages;
    } else {
      imageUrl = URL.createObjectURL(file);
    }

    let blocksToUse: DocumentBlock[] = [];
    let layoutRegions: DocumentLayoutRegion[] = [];

    // Prefer the MonkeyOCR + PaddleOCR backend so boxes come from Paddle for both PDFs and images.
    const ocrResult = await MonkeyOCRService.identifyDocument(file, pageNum);
    blocksToUse = ocrResult.blocks;
    layoutRegions = ocrResult.layoutRegions;

    // If the backend is unavailable, digital PDFs can still use their embedded text layer.
    if (isPdf && (blocksToUse.length === 0 || blocksToUse[0].tokens.length === 0)) {
      blocksToUse = await OCRScannerService.scanPDFDocument(file, pageNum);
    }

    return {
      id: `doc-upload-${Date.now()}`,
      title: file.name,
      type: isPdf ? 'pdf' : 'image',
      imageUrl,
      width: 1000,
      height: 1200,
      blocks: blocksToUse,
      layoutRegions,
      fullChineseText: blocksToUse.map((b) => b.chineseText).join(' '),
      fullIndonesianText: `Word-level OCR Terjemahan Dokumen "${file.name}"`,
      pdfPageNumber: pageNum,
      pdfTotalPages,
      fileObj: file,
      ocrError: blocksToUse.length === 0 && layoutRegions.length === 0
        ? ocrResult.error || 'PaddleOCR did not return any text boxes.'
        : undefined,
      ocrModel: ocrResult.model,
    };
  }

  public static async analyzeLayout(file: File, pageNum = 1) {
    return MonkeyOCRService.analyzeLayout(file, pageNum);
  }
}
