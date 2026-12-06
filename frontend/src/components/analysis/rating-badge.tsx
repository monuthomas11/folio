import type { AnalysisRating, WatchlistAnalysisRating } from "@/lib/types";
import styles from "./rating-badge.module.css";

type Rating = AnalysisRating | WatchlistAnalysisRating;

const RATING_META: Record<Rating, { tone: string; label: string }> = {
  BUY: { tone: styles.buy, label: "BUY" },
  HOLD: { tone: styles.hold, label: "HOLD" },
  REDUCE: { tone: styles.reduce, label: "REDUCE" },
  EXIT: { tone: styles.exit, label: "EXIT" },
  KEEP: { tone: styles.keep, label: "KEEP" },
  REMOVE: { tone: styles.remove, label: "REMOVE" },
};

export function RatingBadge({
  rating,
  size = "md",
}: {
  rating: Rating;
  size?: "sm" | "md";
}) {
  const meta = RATING_META[rating] ?? { tone: styles.hold, label: rating };
  return (
    <span
      className={`${styles.badge} ${meta.tone} ${size === "sm" ? styles.sm : ""}`}
    >
      {meta.label}
    </span>
  );
}