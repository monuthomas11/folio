"use client";

import { EvidencePanel } from "./evidence-panel";
import { RatingBadge } from "./rating-badge";
import { StatusPill, type StatusTone } from "@/components/ui/status-pill";
import { formatDate, formatTime } from "@/lib/format";
import type { EvidenceItem, Recommendation } from "@/lib/types";
import styles from "./watchlist-recommendation.module.css";

const THESIS_TONES: Record<string, StatusTone> = {
  VALID: "healthy",
  STRENGTHENING: "gain",
  WEAKENING: "warn",
  INVALIDATED: "danger",
  UNKNOWN: "neutral",
};

const QUALITY_TONES: Record<string, StatusTone> = {
  EXCELLENT: "gain",
  GOOD: "healthy",
  MODERATE: "warn",
  POOR: "danger",
};

function ScoreBar({ label, value }: { label: string; value: number | null | undefined }) {
  if (value == null) return null;
  const pct = Math.max(0, Math.min(100, value));
  return (
    <div className={styles.scoreRow}>
      <span className={styles.scoreLabel}>{label}</span>
      <span className={styles.scoreTrack} aria-hidden>
        <span className={styles.scoreFill} style={{ width: `${pct}%` }} />
      </span>
      <span className={`${styles.scoreValue} num`}>{value}/100</span>
    </div>
  );
}

function ConditionList({
  title,
  items,
  tone,
  empty,
}: {
  title: string;
  items: string[];
  tone: "keep" | "remove";
  empty: string;
}) {
  return (
    <div className={`${styles.conditions} ${styles[tone]}`}>
      <h4 className={styles.conditionsTitle}>{title}</h4>
      {items.length ? (
        <ul className={styles.conditionsList}>
          {items.map((item, i) => (
            <li key={i}>{item}</li>
          ))}
        </ul>
      ) : (
        <p className={styles.conditionsEmpty}>{empty}</p>
      )}
    </div>
  );
}

export function WatchlistRecommendation({ rec }: { rec: Recommendation }) {
  const generatedAt = rec.analysisTimestamps?.generatedAt;
  const thesisTone = THESIS_TONES[rec.thesisStatus ?? ""] ?? "neutral";
  const qualityTone = QUALITY_TONES[rec.dataQuality] ?? "neutral";

  return (
    <section className={styles.wrap} aria-label="AI watchlist review">
      <header className={styles.head}>
        <div className={styles.headLeft}>
          <RatingBadge rating={rec.rating} />
          <span className={styles.action}>{rec.action.replace(/_/g, " ")}</span>
        </div>
        {generatedAt && (
          <span className={styles.generated}>
            Reviewed {formatDate(generatedAt)} at {formatTime(generatedAt)}
          </span>
        )}
      </header>

      <div className={styles.pills}>
        {rec.thesisStatus && (
          <StatusPill tone={thesisTone}>Thesis: {rec.thesisStatus.toLowerCase()}</StatusPill>
        )}
        <StatusPill tone={qualityTone}>Data quality: {rec.dataQuality.toLowerCase()}</StatusPill>
        {rec.qualityFlags.map((flag) => (
          <StatusPill key={flag} tone="warn">
            {flag.replace(/_/g, " ").toLowerCase()}
          </StatusPill>
        ))}
      </div>

      <p className={styles.summary}>{rec.summary}</p>

      {rec.confidence != null && (
        <div className={styles.confidence}>
          <div className={styles.confidenceHead}>
            <span className={styles.confidenceLabel}>Analysis confidence</span>
            <span className={`num ${styles.confidenceValue}`}>{rec.confidence}/100</span>
          </div>
          <div className={styles.confidenceTrack} aria-hidden>
            <span className={styles.confidenceFill} style={{ width: `${rec.confidence}%` }} />
          </div>
        </div>
      )}

      {rec.scores && (
        <div className={styles.scores}>
          <ScoreBar label="Business quality" value={rec.scores.businessQuality} />
          <ScoreBar label="Fundamental" value={rec.scores.fundamental} />
          <ScoreBar label="Valuation" value={rec.scores.valuation} />
          <ScoreBar label="Technical" value={rec.scores.technical} />
        </div>
      )}

      <div className={styles.conditionGrid}>
        <ConditionList
          title="Keep if"
          items={rec.keepConditions}
          tone="keep"
          empty="No explicit keep conditions recorded."
        />
        <ConditionList
          title="Remove if"
          items={rec.removeConditions}
          tone="remove"
          empty="No explicit remove conditions recorded."
        />
      </div>

      <EvidencePanel items={rec.evidence as EvidenceItem[] | null} />
    </section>
  );
}
