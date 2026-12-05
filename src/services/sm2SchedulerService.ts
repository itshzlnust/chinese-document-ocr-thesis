/**
 * SuperMemo-2 (SM2) Adaptive Spaced Repetition Scheduling Engine
 * ==============================================================
 * Implements the core SRS requirements of LexiDoc (Thesis Proposal Section 3.5.5 F6 & FR-SRS-05):
 *
 * Recall Rating Grades:
 * - Again (q=1): Complete blackout / incorrect recall. Interval resets to 1 day.
 * - Hard  (q=3): Correct response with serious difficulty.
 * - Good  (q=4): Correct response after hesitation.
 * - Easy  (q=5): Perfect recall without hesitation.
 *
 * Mathematical Formula:
 *   EF' = EF + (0.1 - (5 - q) * (0.08 + (5 - q) * 0.02))
 *   Constraint: EF' >= 1.3
 *
 *   If q < 3:
 *     n = 0
 *     I(1) = 1 day
 *     EF unchanged
 *   Else:
 *     EF' = max(1.3, EF + (0.1 - (5 - q) * (0.08 + (5 - q) * 0.02)))
 *     n = n + 1
 *     I(1) = 1 day
 *     I(2) = 6 days
 *     I(n) = round(I(n-1) * EF) for n > 2
 */

export interface SM2ReviewResult {
  easinessFactor: number;
  repetitionCount: number;
  intervalDays: number;
  nextReviewDate: string; // YYYY-MM-DD
  grade: 1 | 3 | 4 | 5;
  masteryLevel: number;   // 0 to 5
}

export class SM2SchedulerService {
  /**
   * Compute next review schedule given user grade
   */
  public static calculateReview(
    card: {
      easinessFactor?: number;
      repetitionCount?: number;
      intervalDays?: number;
    },
    qualityGrade: 1 | 3 | 4 | 5
  ): SM2ReviewResult {
    const q = qualityGrade;
    const currentEF = card.easinessFactor ?? 2.5;
    const currentRep = card.repetitionCount ?? 0;
    const currentInterval = card.intervalDays ?? 1;

    // A lapse resets the repetition streak but leaves EF unchanged.
    let newEF = currentEF;
    let newRep = currentRep;
    let newInterval = 1;

    if (q < 3) {
      // Failed recall -> reset streak and review again tomorrow.
      newRep = 0;
      newInterval = 1;
    } else {
      // Successful recall updates EF using the proposal's SM2 equation.
      newEF += 0.1 - (5 - q) * (0.08 + (5 - q) * 0.02);
      newEF = Number(Math.max(1.3, newEF).toFixed(2));

      // Successful recall
      if (currentRep === 0) {
        newInterval = 1;
      } else if (currentRep === 1) {
        newInterval = 6;
      } else {
        newInterval = Math.round(currentInterval * newEF);
      }
      newRep = currentRep + 1;
    }

    // 3. Compute next review date
    const nextDate = new Date();
    nextDate.setHours(0, 0, 0, 0);
    nextDate.setDate(nextDate.getDate() + newInterval);
    const nextReviewDate = [
      nextDate.getFullYear(),
      String(nextDate.getMonth() + 1).padStart(2, '0'),
      String(nextDate.getDate()).padStart(2, '0'),
    ].join('-');

    // Compute visual mastery level (0 to 5)
    let masteryLevel = Math.min(5, Math.floor(newRep / 1.5) + (newEF >= 2.5 ? 1 : 0));
    if (q < 3) masteryLevel = Math.max(0, masteryLevel - 1);

    return {
      easinessFactor: newEF,
      repetitionCount: newRep,
      intervalDays: newInterval,
      nextReviewDate,
      grade: q,
      masteryLevel,
    };
  }

  /**
   * Check if a flashcard is due for review today or earlier
   */
  public static isDueToday(card: { nextReviewDate?: string }): boolean {
    if (!card.nextReviewDate) return true;
    const now = new Date();
    const today = [
      now.getFullYear(),
      String(now.getMonth() + 1).padStart(2, '0'),
      String(now.getDate()).padStart(2, '0'),
    ].join('-');
    return card.nextReviewDate <= today;
  }

  /**
   * Format interval in human readable string (e.g. "1 hari", "6 hari", "24 hari")
   */
  public static formatInterval(days: number): string {
    if (days <= 1) return '1 hari';
    if (days < 30) return `${days} hari`;
    const months = Math.round(days / 30);
    return `${months} bulan`;
  }
}

