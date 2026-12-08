import React, { useState, useEffect, useRef, useCallback } from 'react';
import { DocumentWordToken, HanziStrokeData } from '../types';
import { DictionaryService } from '../services/dictionary';
import { HanziVGService } from '../services/hanzivg';
import {
  NMTTranslationService,
  TranslationDirection,
  TranslationResult,
} from '../services/nmtTranslationService';
import { getAccuratePinyin } from '../data/cc_cedict_sample';
import {
  Volume2, Bookmark, BookmarkCheck, RotateCcw,
  BookOpen, PenTool, MessageSquare,
  FileText, X, Copy, Check,
  ChevronLeft, ChevronRight, Zap, Languages, RefreshCw
} from 'lucide-react';

interface HoverPopupProps {
  token: DocumentWordToken;
  position: { x: number; y: number };
  onClose: () => void;
  onToggleFlashcard: (token: DocumentWordToken) => void;
  isSavedInFlashcard: boolean;
}

type PopupSubTab = 'dictionary' | 'strokes' | 'grammar' | 'examples';

const isChinese = (text: string) => /[\u4e00-\u9fa5]/.test(text);

/** Compute ideal popup width for a Latin text token based on text length */
function computeLatinPopupWidth(text: string): number {
  const len = text.length;
  if (len <= 8)  return 240;
  if (len <= 18) return 280;
  if (len <= 36) return 340;
  if (len <= 60) return 380;
  return 420;
}

export const HoverPopup: React.FC<HoverPopupProps> = ({
  token,
  position,
  onClose,
  onToggleFlashcard,
  isSavedInFlashcard,
}) => {
  const [subTab, setSubTab] = useState<PopupSubTab>('dictionary');
  const [strokeAnimKey, setStrokeAnimKey] = useState(0);
  const [isPlayingStrokes, setIsPlayingStrokes] = useState(true);
  const [animSpeed] = useState(1.1);
  const [showNumbers, setShowNumbers] = useState(true);
  const [copied, setCopied] = useState(false);
  const [charIndex, setCharIndex] = useState(0);
  const [translationDirection, setTranslationDirection] = useState<TranslationDirection>(
    isChinese(token.chinese) ? 'zh-en' : 'en-zh'
  );
  const [translationResponse, setTranslationResponse] = useState<TranslationResult | null>(null);
  const [translationError, setTranslationError] = useState<string | null>(null);
  const [nmtLoading, setNmtLoading] = useState(false);
  const [translateSourceSentence, setTranslateSourceSentence] = useState(false);
  const [activeDef, setActiveDef] = useState<string>(token.englishDef || token.indonesianDef || '');
  const popupRef = useRef<HTMLDivElement>(null);

  const isChineseToken = isChinese(token.chinese);

  // Extract individual Hanzi characters from token (e.g. "基于" → ['基','于'])
  const hanziChars = Array.from(token.chinese).filter((c) => /[\u4e00-\u9fa5]/.test(c));
  const activeChar = hanziChars[charIndex] ?? token.chinese.charAt(0);

  // Accurate Pinyin resolution (strictly eliminates 'zì zì')
  const isPlaceholderPinyin =
    !token.pinyin ||
    /^\(OCR output\)$/i.test(token.pinyin) ||
    token.pinyin === 'zì' ||
    token.pinyin === 'zì zì' ||
    /^[\u4e00-\u9fff\s]+$/.test(token.pinyin);
  const displayPinyin = isPlaceholderPinyin ? getAccuratePinyin(token.chinese) : token.pinyin;

  // HanziVG stroke data with real stroke paths
  const [strokeData, setStrokeData] = useState<HanziStrokeData>(() =>
    HanziVGService.getStrokesForCharacter(activeChar)
  );

  // Asynchronously fetch authentic stroke vectors on character switch
  useEffect(() => {
    let isMounted = true;
    const initial = HanziVGService.getStrokesForCharacter(activeChar);
    setStrokeData(initial);

    HanziVGService.fetchStrokesForCharacter(activeChar).then((data) => {
      if (isMounted && data) {
        setStrokeData(data);
      }
    });

    return () => { isMounted = false; };
  }, [activeChar]);

  // Compute radical
  const displayRadical = HanziVGService.getRadical(activeChar);

  // Keep the popup within narrow browser windows.
  const idealPopupWidth = isChineseToken ? 420 : computeLatinPopupWidth(token.chinese);
  const popupWidth = Math.min(idealPopupWidth, Math.max(240, window.innerWidth - 24));
  const translationInput = translateSourceSentence
    ? token.sourceSentence || token.chinese
    : token.chinese;
  const translationSource = translationDirection === 'zh-en' ? 'Chinese' : 'English';
  const translationTarget = translationDirection === 'zh-en' ? 'English' : 'Chinese';
  const grammarNotes = token.grammarNotes?.trim() || '';
  const displayGrammarNotes =
    grammarNotes &&
    grammarNotes !== 'CC-CEDICT entry.' &&
    !grammarNotes.startsWith('Chinese character / term (') &&
    !grammarNotes.startsWith('Terdeteksi sebagai ') &&
    !grammarNotes.startsWith('Label:')
      ? grammarNotes
      : 'A word-level grammar note is not available for this term yet. Mandarin clauses commonly use Subject + Verb + Object (SVO); the role of this word depends on its sentence context.';
  const plecoLookupUrl =
    'plecoapi://x-callback-url/df?hw=' +
    encodeURIComponent(token.chinese) +
    '&py=' +
    encodeURIComponent(displayPinyin);

  // Reset state on token change. Machine translation is only requested after the user clicks Translate.
  useEffect(() => {
    setSubTab('dictionary');
    setStrokeAnimKey((prev) => prev + 1);
    setIsPlayingStrokes(true);
    setCopied(false);
    setCharIndex(0);
    setTranslationResponse(null);
    setTranslationError(null);
    setTranslationDirection(isChineseToken ? 'zh-en' : 'en-zh');
    setTranslateSourceSentence(false);

    const rawDef = token.englishDef || token.indonesianDef || '';
    const isGeneric =
      !rawDef ||
      rawDef.startsWith('Chinese vocabulary item:') ||
      rawDef.startsWith('Chinese text detected:') ||
      rawDef.startsWith('Definition of') ||
      rawDef.startsWith('Arti kosakata');

    setActiveDef(
      isChineseToken && isGeneric
        ? 'No complete local entry is available for this phrase. Try the component gloss or request a translation.'
        : rawDef
    );
  }, [token.id, token.chinese, token.englishDef, isChineseToken]);

  const handleNMTTranslate = useCallback(async () => {
    setTranslationError(null);
    setTranslationResponse(null);
    setNmtLoading(true);
    try {
      const result = await NMTTranslationService.translate(translationInput, translationDirection);
      if (!result.translated.trim()) {
        setTranslationError('The translation service returned an empty result.');
      } else {
        setTranslationResponse(result);
      }
    } catch {
      setTranslationError('Translation failed. Check the backend connection and try again.');
    } finally {
      setNmtLoading(false);
    }
  }, [translationDirection, translationInput]);

  // Replay strokes on character switch
  useEffect(() => {
    setStrokeAnimKey((prev) => prev + 1);
    setIsPlayingStrokes(true);
  }, [charIndex]);

  // Viewport clamp
  const leftPx = Math.max(
    12,
    Math.min(position.x - popupWidth / 2, window.innerWidth - popupWidth - 12)
  );
  const estimatedHeight = isChineseToken ? 520 : 260;
  const availableHeight = Math.max(200, window.innerHeight - 24);
  const popupHeight = Math.min(estimatedHeight, availableHeight);
  const spaceBelow = window.innerHeight - position.y - 14 - 12;
  const topPx =
    spaceBelow >= popupHeight
      ? position.y + 14
      : Math.max(12, position.y - popupHeight - 14);

  const handlePlayAudio = (e: React.MouseEvent) => {
    e.stopPropagation();
    DictionaryService.speak(token.chinese, isChineseToken ? 'zh-CN' : 'en-US');
  };

  const handleReplayStrokes = (e: React.MouseEvent) => {
    e.stopPropagation();
    setStrokeAnimKey((prev) => prev + 1);
    setIsPlayingStrokes(true);
  };

  const handleCopyText = () => {
    void navigator.clipboard.writeText(translationInput);
    setCopied(true);
    setTimeout(() => setCopied(false), 1500);
  };

  const translationPanel = (
    <div className="rounded-xl overflow-hidden border border-indigo-500/30 bg-slate-900/70">
      <div className="px-3 py-2 space-y-2 bg-indigo-950/40 border-b border-indigo-500/20">
        <div className="flex items-center justify-between gap-2">
          <span className="text-[9px] font-semibold text-indigo-300 uppercase tracking-wider flex items-center gap-1.5">
            <Languages className="w-3 h-3 text-indigo-400" /> Translate selection
          </span>
          <button
            onClick={handleNMTTranslate}
            disabled={nmtLoading}
            className="flex items-center gap-1 px-2.5 py-1 rounded-lg text-[10px] font-semibold transition-all bg-indigo-600/30 hover:bg-indigo-600/50 text-indigo-200 border border-indigo-500/40 disabled:opacity-50"
          >
            {nmtLoading ? (
              <>
                <RefreshCw className="w-2.5 h-2.5 animate-spin" /> Translating...
              </>
            ) : (
              <>
                <Zap className="w-2.5 h-2.5" /> {translationResponse ? 'Translate again' : 'Translate'}
              </>
            )}
          </button>
        </div>
        <div className="flex items-center gap-1">
          {([
            { value: 'zh-en', label: 'ZH → EN' },
            { value: 'en-zh', label: 'EN → ZH' },
          ] as { value: TranslationDirection; label: string }[]).map(({ value, label }) => (
            <button
              key={value}
              onClick={() => {
                setTranslationDirection(value);
                setTranslationResponse(null);
                setTranslationError(null);
              }}
              aria-pressed={translationDirection === value}
              className={
                translationDirection === value
                  ? 'flex-1 px-2 py-1 rounded-md text-[10px] font-semibold bg-indigo-500/30 text-indigo-100 border border-indigo-400/40'
                  : 'flex-1 px-2 py-1 rounded-md text-[10px] font-medium text-slate-400 border border-transparent hover:text-slate-200'
              }
            >
              {label}
            </button>
          ))}
          {token.sourceSentence && token.sourceSentence !== token.chinese && (
            <label className="ml-auto flex items-center gap-1 text-[10px] text-slate-400 cursor-pointer">
              <input
                type="checkbox"
                checked={translateSourceSentence}
                onChange={(event) => {
                  setTranslateSourceSentence(event.target.checked);
                  setTranslationResponse(null);
                  setTranslationError(null);
                }}
                className="accent-indigo-500"
              />
              Full sentence
            </label>
          )}
        </div>
      </div>
      <div className="px-3 py-2.5 space-y-2">
        <p className="text-[10px] text-slate-500 break-words">
          {translationSource} → {translationTarget}: <span className="text-slate-300">{translationInput}</span>
        </p>
        {translationError ? (
          <p role="alert" className="text-xs text-rose-300 leading-relaxed">{translationError}</p>
        ) : translationResponse ? (
          <div className="space-y-1">
            <p className="text-xs text-indigo-100 leading-relaxed font-medium break-words">
              {translationResponse.translated}
            </p>
            <p className="text-[9px] text-slate-500">
              {translationResponse.model}
              {translationResponse.timeMs !== undefined ? ' · ' + translationResponse.timeMs + ' ms' : ''}
            </p>
          </div>
        ) : (
          <p className="text-[11px] text-slate-400 italic">
            Translate the selected word or switch on Full sentence for its reader context.
          </p>
        )}
        <div className="flex flex-wrap items-center gap-2 pt-1 border-t border-slate-800">
          <button
            onClick={handleCopyText}
            className="px-2 py-1 rounded-md text-[10px] text-slate-300 bg-slate-800 hover:bg-slate-700"
          >
            {copied ? 'Copied' : 'Copy text'}
          </button>
          {isChineseToken && (
            <a
              href={plecoLookupUrl}
              title="Open this term in Pleco if the app is installed"
              className="px-2 py-1 rounded-md text-[10px] text-amber-200 bg-amber-500/10 border border-amber-500/20 hover:bg-amber-500/20"
            >
              Open in Pleco
            </a>
          )}
          <a
            href="https://papago.naver.com/"
            target="_blank"
            rel="noopener noreferrer"
            title="Open Papago separately; paste the copied selection there"
            className="px-2 py-1 rounded-md text-[10px] text-sky-200 bg-sky-500/10 border border-sky-500/20 hover:bg-sky-500/20"
          >
            Open Papago
          </a>
          <span className="ml-auto text-[9px] text-slate-500">External lookup is user initiated.</span>
        </div>
      </div>
    </div>
  );

  return (
    <div
      ref={popupRef}
      className="fixed z-50 rounded-2xl shadow-2xl shadow-black/80 text-slate-100 overflow-hidden font-sans border border-rose-500/30"
      style={{
        left: `${leftPx}px`,
        top: `${topPx}px`,
        width: `${popupWidth}px`,
        maxHeight: 'calc(100vh - 24px)',
        overflowY: 'auto',
        background: 'rgba(10, 14, 28, 0.98)',
        backdropFilter: 'blur(24px)',
        WebkitBackdropFilter: 'blur(24px)',
        animation: 'fadeInScale 0.15s ease-out both',
      }}
      onClick={(e) => e.stopPropagation()}
    >
      <style>{`
        @keyframes fadeInScale {
          from { opacity: 0; transform: scale(0.94) translateY(6px); }
          to   { opacity: 1; transform: scale(1) translateY(0); }
        }
      `}</style>

      {/* ══════════════════ HEADER ══════════════════ */}
      <div
        className="p-3 flex items-center justify-between gap-2 border-b border-slate-800/80"
        style={{
          background: isChineseToken
            ? 'linear-gradient(135deg, rgba(159,18,57,0.4) 0%, rgba(15,23,42,0.85) 100%)'
            : 'linear-gradient(135deg, rgba(49,46,129,0.4) 0%, rgba(15,23,42,0.85) 100%)',
        }}
      >
        {isChineseToken ? (
          <>
            <div className="flex items-center gap-3 min-w-0">
              {/* Character Badge with Audio button */}
              <div
                className="relative shrink-0 min-w-[56px] px-2.5 py-1.5 flex items-center justify-center rounded-xl shadow-inner bg-slate-950/80 border border-rose-500/40"
              >
                <span className="text-2xl font-bold font-chinese text-slate-100 leading-none whitespace-nowrap">
                  {token.chinese}
                </span>
                <button
                  onClick={handlePlayAudio}
                  className="absolute -bottom-1.5 -right-1.5 p-1 rounded-full bg-rose-600 hover:bg-rose-500 text-white shadow-lg transition-transform hover:scale-110"
                  title="Pronounce Hanzi"
                >
                  <Volume2 className="w-2.5 h-2.5" />
                </button>
              </div>

              <div className="space-y-1 min-w-0 flex-1">
                <span className="block text-[9px] font-semibold uppercase tracking-[0.16em] text-rose-400">
                  Pinyin
                </span>
                <div className="flex items-center gap-2 min-w-0">
                  <h2 className="text-base font-bold text-rose-200 font-mono tracking-wide leading-tight break-words">
                    {displayPinyin}
                  </h2>
                  {token.hskLevel > 0 && (
                    <span className="shrink-0 px-1.5 py-0.5 text-[10px] font-bold bg-amber-500/15 text-amber-300 border border-amber-500/30 rounded-full">
                      HSK {token.hskLevel}
                    </span>
                  )}
                </div>
                <p className="text-[11px] text-slate-400 truncate">
                  {hanziChars.length > 1
                    ? `${hanziChars.length} characters · choose HanziVG for stroke details`
                    : displayRadical
                      ? <>Radical: <span className="text-slate-200 font-medium">{displayRadical}</span></>
                      : 'Pronunciation and meaning'}
                </p>
              </div>
            </div>

            {/* Header Actions */}
            <div className="flex items-center gap-1.5 shrink-0">
              <button
                onClick={handleCopyText}
                className="p-1.5 rounded-lg bg-slate-800/70 hover:bg-slate-700 text-slate-400 hover:text-slate-100 transition-colors"
                title="Copy character"
              >
                {copied ? <Check className="w-3.5 h-3.5 text-emerald-400" /> : <Copy className="w-3.5 h-3.5" />}
              </button>
              <button
                onClick={() => {
                  if (!isSavedInFlashcard) {
                    onToggleFlashcard({
                      ...token,
                      pinyin: displayPinyin,
                      radical: hanziChars.length === 1 ? displayRadical : '',
                      englishDef: translationResponse?.translated || activeDef,
                      sourceSentence: token.sourceSentence || token.chinese,
                    });
                  }
                }}
                disabled={isSavedInFlashcard}
                className={`p-1.5 rounded-lg border transition-colors ${
                  isSavedInFlashcard
                    ? 'bg-amber-500/20 border-amber-500/50 text-amber-300'
                    : 'bg-slate-800/70 border-slate-700 text-slate-400 hover:text-amber-300'
                }`}
                title={isSavedInFlashcard ? 'Already in Flashcards' : 'Save to Flashcards'}
                aria-label={isSavedInFlashcard ? 'Already in Flashcards' : 'Save to Flashcards'}
              >
                {isSavedInFlashcard ? <BookmarkCheck className="w-3.5 h-3.5" /> : <Bookmark className="w-3.5 h-3.5" />}
              </button>
              <button
                onClick={onClose}
                className="p-1.5 rounded-lg bg-slate-800/70 hover:bg-rose-950/60 text-slate-400 hover:text-rose-300 transition-colors"
                title="Close"
              >
                <X className="w-3.5 h-3.5" />
              </button>
            </div>
          </>
        ) : (
          /* Latin Header */
          <div className="flex items-start justify-between gap-2 w-full">
            <div className="flex-1 min-w-0 space-y-1">
              <p className="text-sm font-semibold text-slate-100 leading-snug break-words">
                {token.chinese}
              </p>
              <div className="flex items-center gap-2 flex-wrap text-[10px] text-slate-400 font-mono">
                <span className="px-1.5 py-0.5 rounded-full bg-indigo-500/20 text-indigo-300 border border-indigo-500/30">
                  Scanned Latin Token
                </span>
                {token.bbox && (
                  <span>
                    Pos: ({token.bbox.x.toFixed(1)}%, {token.bbox.y.toFixed(1)}%)
                  </span>
                )}
              </div>
            </div>

            <div className="flex items-center gap-1 shrink-0">
              <button
                onClick={handlePlayAudio}
                className="p-1.5 rounded-lg bg-indigo-700/40 hover:bg-indigo-600/50 text-indigo-300 transition-colors"
                title="Pronounce"
              >
                <Volume2 className="w-3.5 h-3.5" />
              </button>
              <button
                onClick={handleCopyText}
                className="p-1.5 rounded-lg bg-slate-800/70 hover:bg-slate-700 text-slate-400 hover:text-slate-100 transition-colors"
                title="Copy text"
              >
                {copied ? <Check className="w-3.5 h-3.5 text-emerald-400" /> : <Copy className="w-3.5 h-3.5" />}
              </button>
              <button
                onClick={onClose}
                className="p-1.5 rounded-lg bg-slate-800/70 hover:bg-rose-950/60 text-slate-400 hover:text-rose-300 transition-colors"
              >
                <X className="w-3.5 h-3.5" />
              </button>
            </div>
          </div>
        )}
      </div>

      {/* ══════════════════ LATIN BODY ══════════════════ */}
      {!isChineseToken && (
        <div className="p-3 space-y-2 text-xs">
          <div
            className="p-2.5 rounded-xl space-y-0.5 bg-indigo-950/30 border border-indigo-500/20"
          >
            <span className="text-[9px] font-semibold text-indigo-400 uppercase tracking-wider">
              Scanned Context
            </span>
            <p className="text-xs text-slate-200 leading-relaxed break-words">
              {token.chinese}
            </p>
          </div>
          {token.bbox && (
            <div className="flex items-center justify-between text-[10px] text-slate-500 px-1 font-mono">
              <span>Bounding Box: ({token.bbox.x.toFixed(1)}%, {token.bbox.y.toFixed(1)}%)</span>
              <span>W:{token.bbox.width.toFixed(1)}% H:{token.bbox.height.toFixed(1)}%</span>
            </div>
          )}
          {translationPanel}
        </div>
      )}

      {/* ══════════════════ CHINESE TABS ══════════════════ */}
      {isChineseToken && (
        <>
          <div
            className="flex p-1 gap-1 text-xs border-b border-slate-800 bg-slate-950/60"
          >
            {([
              { key: 'dictionary', icon: BookOpen, label: 'Dictionary' },
              { key: 'strokes', icon: PenTool, label: 'HanziVG' },
              { key: 'grammar', icon: FileText, label: 'Grammar' },
              { key: 'examples', icon: MessageSquare, label: 'Examples' },
            ] as { key: PopupSubTab; icon: React.FC<{ className?: string }>; label: string }[]).map(
              ({ key, icon: Icon, label }) => (
                <button
                  key={key}
                  onClick={() => setSubTab(key)}
                  className={`flex-1 py-1.5 rounded-lg flex items-center justify-center gap-1 font-medium transition-all ${
                    subTab === key
                      ? 'bg-rose-600/30 text-rose-300 border border-rose-500/40 shadow-sm'
                      : 'text-slate-400 hover:text-slate-200 hover:bg-slate-800/50'
                  }`}
                >
                  <Icon className="w-3.5 h-3.5" />
                  <span>{label}</span>
                </button>
              )
            )}
          </div>

          <div className="p-3 space-y-2.5 min-h-[220px] max-h-[285px] overflow-y-auto">

            {/* TAB 1: DICTIONARY */}
            {subTab === 'dictionary' && (
              <div className="space-y-2 text-xs">
                {/* Primary English Definition */}
                <div
                  className="p-3 rounded-xl space-y-1 bg-slate-900/80 border border-slate-800"
                >
                  <span className="text-[9px] font-semibold text-rose-400 uppercase tracking-wider">
                    English Definition ({token.dictionarySource || 'Local dictionary'})
                  </span>
                  <p className="text-sm font-semibold text-slate-100 leading-relaxed break-words">
                    {activeDef}
                  </p>
                  {token.dictionaryNote && (
                    <p className="pt-1 text-[11px] leading-relaxed text-amber-200/80">
                      {token.dictionaryNote}
                    </p>
                  )}
                </div>

                {/* Indonesian Definition (if present and clean) */}
                {token.indonesianDef && !token.indonesianDef.startsWith('Arti kosakata') && (
                  <div
                    className="p-2.5 rounded-xl space-y-0.5 bg-slate-900/50 border border-slate-800/60"
                  >
                    <span className="text-[9px] font-semibold text-slate-400 uppercase tracking-wider">
                      Indonesian Definition
                    </span>
                    <p className="text-xs text-slate-300 leading-relaxed">{token.indonesianDef}</p>
                  </div>
                )}

                {translationPanel}
              </div>
            )}

            {/* TAB 2: HANZIVG STROKE ORDER ANIMATION */}
            {subTab === 'strokes' && (
              <div className="space-y-2">
                {/* Character pills for multi-character compound words */}
                {hanziChars.length > 1 && (
                  <div className="flex items-center gap-1.5 flex-wrap">
                    {hanziChars.map((ch, i) => (
                      <button
                        key={i}
                        onClick={() => setCharIndex(i)}
                        className={`flex items-center gap-1.5 px-3 py-1 rounded-lg text-sm font-bold font-chinese transition-all ${
                          i === charIndex
                            ? 'bg-rose-600/40 text-rose-200 border border-rose-500/60 shadow-lg shadow-rose-950/40'
                            : 'bg-slate-800/60 text-slate-400 border border-slate-700/50 hover:text-slate-200 hover:bg-slate-700/60'
                        }`}
                      >
                        <span>{ch}</span>
                        <span className="text-[10px] font-medium font-mono text-amber-300">
                          {getAccuratePinyin(ch)}
                        </span>
                        <span className={`text-[10px] font-mono ${
                          i === charIndex ? 'text-rose-400' : 'text-slate-500'
                        }`}>({i + 1}/{hanziChars.length})</span>
                      </button>
                    ))}
                  </div>
                )}

                {/* Top stroke details */}
                <div className="flex items-center justify-between text-xs text-slate-400">
                  <div className="flex items-center gap-2">
                    <span className="text-xl font-bold font-chinese text-slate-100 leading-none">
                      {activeChar}
                    </span>
                    <div className="min-w-0">
                      <p className="text-sm font-semibold font-mono text-rose-200">
                        {getAccuratePinyin(activeChar)}
                      </p>
                      <p className="text-[10px] text-slate-400">
                        {strokeData.strokes.length > 0
                          ? `${strokeData.strokes.length} strokes`
                          : 'Stroke order unavailable offline'}
                        {displayRadical && <> · Radical: {displayRadical}</>}
                      </p>
                    </div>
                  </div>

                  {strokeData.strokes.length > 0 ? (
                    <div className="flex items-center gap-1">
                    <button
                      onClick={handleReplayStrokes}
                      className="px-2 py-1 rounded-lg flex items-center gap-1 text-slate-200 bg-slate-800/80 hover:bg-slate-700 border border-slate-700 text-xs transition-colors"
                      title="Replay stroke sequence"
                    >
                      <RotateCcw className="w-3 h-3 text-rose-400" />
                      <span>Replay</span>
                    </button>
                    <button
                      onClick={() => setShowNumbers(!showNumbers)}
                      className={`px-2 py-1 rounded-lg border text-xs transition-colors ${
                        showNumbers
                          ? 'bg-rose-500/20 text-rose-300 border-rose-500/40'
                          : 'bg-slate-800/80 text-slate-400 border-slate-700 hover:text-slate-200'
                      }`}
                    >
                      {showNumbers ? 'Hide numbers' : 'Show numbers'}
                    </button>
                  </div>
                  ) : null}
                </div>

                {/* Stroke canvas (Tianzige Grid + Exact HanziVG Stroke Vectors) */}
                <div
                  className="relative w-full rounded-xl overflow-hidden bg-slate-950/90 border border-slate-800"
                  style={{ height: '160px' }}
                >
                  {strokeData.strokes.length === 0 ? (
                    <div className="absolute inset-0 flex flex-col items-center justify-center gap-2 px-5 text-center">
                      <span className="text-4xl font-bold font-chinese text-slate-500">{activeChar}</span>
                      <p className="text-xs text-slate-400 leading-relaxed">
                        Authentic stroke vectors are not bundled for this character. Connect to the internet to load its HanziWriter data.
                      </p>
                    </div>
                  ) : <>
                  {/* Tianzige grid */}
                  <svg
                    className="absolute inset-0 w-full h-full"
                    viewBox="0 0 100 100"
                    style={{ stroke: 'rgba(100,116,139,0.25)', fill: 'none' }}
                  >
                    <line x1="0" y1="50" x2="100" y2="50" strokeDasharray="2,2" />
                    <line x1="50" y1="0" x2="50" y2="100" strokeDasharray="2,2" />
                    <line x1="0" y1="0" x2="100" y2="100" strokeDasharray="1,4" />
                    <line x1="100" y1="0" x2="0" y2="100" strokeDasharray="1,4" />
                    <rect x="4" y="4" width="92" height="92" strokeWidth="0.8" />
                  </svg>

                  {/* Stroke animation SVG */}
                  <svg
                    key={strokeAnimKey}
                    viewBox="0 0 1024 1024"
                    className="absolute inset-0 m-auto w-32 h-32 z-10"
                    style={{ top: '50%', left: '50%', transform: 'translate(-50%, -50%)' }}
                  >
                    {strokeData.strokes.map((pathStr, index) => {
                      const delay = (index * 0.3).toFixed(2);
                      const isClosed = pathStr.trim().endsWith('Z') || pathStr.trim().endsWith('z');

                      return (
                        <g key={index}>
                          {/* Ghost background stroke */}
                          <path
                            d={pathStr}
                            fill={isClosed ? 'rgba(244,63,94,0.15)' : 'none'}
                            stroke="rgba(244,63,94,0.18)"
                            strokeWidth={isClosed ? '2' : '52'}
                            strokeLinecap="round"
                            strokeLinejoin="round"
                          />
                          {/* Animated active stroke */}
                          <path
                            d={pathStr}
                            fill={isClosed ? '#F43F5E' : 'none'}
                            stroke="#F43F5E"
                            strokeWidth={isClosed ? '2' : '48'}
                            strokeLinecap="round"
                            strokeLinejoin="round"
                            strokeDasharray={isClosed ? '3000' : '1500'}
                            strokeDashoffset={isClosed ? '3000' : '1500'}
                            style={{
                              animation: isPlayingStrokes
                                ? `strokeDraw ${animSpeed}s ease-in-out ${delay}s forwards`
                                : 'none',
                            }}
                          />
                          {/* Stroke number marker */}
                          {showNumbers && (
                            <text
                              x={parseInt(pathStr.split(',')[0].replace(/[^0-9]/g, '')) || (index * 60 + 120)}
                              y={Math.max(60, (parseInt(pathStr.split(',')[1]) || (index * 60 + 120)) - 40)}
                              fill="#F59E0B"
                              fontSize="64"
                              fontWeight="bold"
                              opacity="0.9"
                            >
                              {index + 1}
                            </text>
                          )}
                        </g>
                      );
                    })}
                  </svg>

                  {/* Previous / Next buttons for multi-character tokens */}
                  {hanziChars.length > 1 && (
                    <>
                      <button
                        onClick={() => setCharIndex((i) => Math.max(0, i - 1))}
                        disabled={charIndex === 0}
                        className="absolute left-2 top-1/2 -translate-y-1/2 z-20 p-1.5 rounded-lg bg-slate-900/80 border border-slate-700 text-slate-200 disabled:opacity-30 disabled:pointer-events-none hover:bg-slate-800 transition-all"
                        title="Previous Character"
                      >
                        <ChevronLeft className="w-4 h-4" />
                      </button>

                      <button
                        onClick={() => setCharIndex((i) => Math.min(hanziChars.length - 1, i + 1))}
                        disabled={charIndex === hanziChars.length - 1}
                        className="absolute right-2 top-1/2 -translate-y-1/2 z-20 p-1.5 rounded-lg bg-slate-900/80 border border-slate-700 text-slate-200 disabled:opacity-30 disabled:pointer-events-none hover:bg-slate-800 transition-all"
                        title="Next Character"
                      >
                        <ChevronRight className="w-4 h-4" />
                      </button>

                      {/* Dot indicators */}
                      <div className="absolute bottom-2 left-0 right-0 flex justify-center gap-1.5 z-20">
                        {hanziChars.map((_, i) => (
                          <button
                            key={i}
                            onClick={() => setCharIndex(i)}
                            className="transition-all rounded-full"
                            style={{
                              width: i === charIndex ? '16px' : '6px',
                              height: '6px',
                              background: i === charIndex ? '#F43F5E' : 'rgba(100,116,139,0.5)',
                            }}
                          />
                        ))}
                      </div>
                    </>
                  )}
                  </>}
                </div>
              </div>
            )}

            {/* TAB 3: GRAMMAR & USAGE NOTES */}
            {subTab === 'grammar' && (
              <div className="space-y-2 text-xs">
                <div
                  className="p-3 rounded-xl space-y-1.5 bg-slate-900/80 border border-slate-800"
                >
                  <span className="text-[9px] font-semibold text-amber-400 uppercase tracking-wider flex items-center gap-1.5">
                    <FileText className="w-3 h-3" /> Word Usage
                  </span>
                  <p className="text-xs text-slate-200 leading-relaxed">
                    {displayGrammarNotes}
                  </p>
                </div>
                <div className="p-3 rounded-xl space-y-2 bg-slate-900/80 border border-slate-800">
                  <span className="text-[9px] font-semibold text-sky-300 uppercase tracking-wider">
                    Common Mandarin order · SVO
                  </span>
                  <div className="grid grid-cols-3 gap-1.5 text-center">
                    {[
                      { label: 'Subject', hanzi: '主语' },
                      { label: 'Verb', hanzi: '谓语' },
                      { label: 'Object', hanzi: '宾语' },
                    ].map((part) => (
                      <div key={part.label} className="rounded-lg border border-sky-500/20 bg-sky-950/30 px-1 py-1.5">
                        <span className="block text-[10px] text-slate-300">{part.label}</span>
                        <span className="block text-sm font-chinese text-sky-200">{part.hanzi}</span>
                      </div>
                    ))}
                  </div>
                  <p className="text-xs text-slate-300 leading-relaxed">
                    Example: <span className="font-chinese text-slate-100">学生展示图表</span> —
                    {' '}学生 = subject, 展示 = verb, 图表 = object.
                  </p>
                  <p className="text-[11px] text-slate-400 leading-relaxed">
                    Mandarin is usually SVO, not SOV. The 把 construction moves the object before the verb:
                    {' '}<span className="font-chinese text-slate-300">我把书放在桌上</span> (I put the book on the table).
                    A word’s role still depends on its sentence.
                  </p>
                </div>
                {token.sourceSentence && token.sourceSentence !== token.chinese && (
                  <div className="p-2.5 rounded-xl space-y-1 bg-slate-900/50 border border-slate-800/60">
                    <span className="text-[9px] font-semibold text-slate-400 uppercase tracking-wider">
                      OCR line context
                    </span>
                    <p className="text-xs text-slate-300 leading-relaxed font-chinese">
                      {token.sourceSentence}
                    </p>
                  </div>
                )}
              </div>
            )}

            {/* TAB 4: EXAMPLE SENTENCES */}
            {subTab === 'examples' && (
              <div className="space-y-2 text-xs">
                {token.examples.length === 0 ? (
                  <p className="text-slate-400 text-center py-8 text-xs">No example sentences recorded.</p>
                ) : (
                  token.examples.map((ex) => (
                    <div
                      key={ex.id}
                      className="p-3 rounded-xl space-y-1.5 bg-slate-900/80 border border-slate-800 hover:border-slate-700 transition-colors"
                    >
                      <p className="font-bold text-slate-100 font-chinese text-sm leading-relaxed">{ex.chinese}</p>
                      <p className="text-[11px] text-amber-400 font-medium font-mono">{ex.pinyin}</p>
                      <p className="text-xs text-slate-300 leading-relaxed">{ex.english || ex.indonesian}</p>
                    </div>
                  ))
                )}
              </div>
            )}
          </div>
        </>
      )}

      {/* ══════════════════ FOOTER ══════════════════ */}
      <div
        className="px-3 py-1.5 flex items-center justify-between text-[10px] text-slate-500 border-t border-slate-800 bg-slate-950"
      >
        <span className="flex items-center gap-1.5">
          <span className="w-1.5 h-1.5 rounded-full bg-emerald-500 animate-pulse" />
          MonkeyOCR v2 + HanziVG Vector Engine
        </span>
        <button onClick={onClose} className="hover:text-slate-300 transition-colors">
          Press Esc to close
        </button>
      </div>
    </div>
  );
};
