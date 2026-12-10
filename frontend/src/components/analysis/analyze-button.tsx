"use client";

import { useCallback, useEffect, useRef, useState } from "react";
import { ApiError, api, pollRun, type RunStatus } from "@/lib/api";
import { Button } from "@/components/ui/button";
import { IconRefresh } from "@/components/icons";
import type { AnalysisRun, AnalysisRunDetail } from "@/lib/types";
import styles from "./analyze-button.module.css";

interface AnalyzeButtonProps {
  kind: "holding" | "portfolio" | "watchlist";
  holdingId?: string;
  watchlistItemId?: string;
  disabled?: boolean;
  autoResume?: boolean;
  onStart?: () => void;
  onComplete: (run: AnalysisRunDetail) => void;
  onError?: (message: string) => void;
  onCancelled?: () => void;
}

const STAGE_LABELS: Record<string, string> = {
  FETCHING_MARKET_DATA: "Fetching market data…",
  FETCHING_FUNDAMENTALS: "Fetching fundamentals…",
  PROCESSING_TECHNICALS: "Computing technicals…",
  BUILDING_EVIDENCE: "Building evidence pack…",
  ANALYZING_STOCK: "Running stock analysis…",
  PORTFOLIO_CONTEXT: "Checking portfolio context…",
  FINAL_RECONCILIATION: "Final reconciliation…",
};

function stageLabel(stage: string | null): string {
  const match = /^([A-Z_]+) (\d+)\/(\d+)$/.exec(stage ?? "");
  const label = STAGE_LABELS[match ? match[1] : (stage ?? "")] ?? "Analyzing…";
  return match ? `${label} (${match[2]} of ${match[3]})` : label;
}

function isActive(run: AnalysisRun | null | undefined): run is AnalysisRun {
  return !!run && (run.status === "CREATED" || run.status === "RUNNING");
}

function isAlreadyInProgress(err: unknown): boolean {
  return (
    err instanceof ApiError &&
    err.status === 409 &&
    err.message.toLowerCase().includes("already in progress")
  );
}

export function AnalyzeButton({
  kind,
  holdingId,
  watchlistItemId,
  disabled,
  autoResume = true,
  onStart,
  onComplete,
  onError,
  onCancelled,
}: AnalyzeButtonProps) {
  const [running, setRunning] = useState(false);
  const [status, setStatus] = useState<RunStatus | null>(null);
  const [checkingActive, setCheckingActive] = useState(false);
  const [cancelling, setCancelling] = useState(false);
  const busy = useRef(false);
  const abortRef = useRef<AbortController | null>(null);
  const callbacks = useRef({ onStart, onComplete, onError, onCancelled });

  useEffect(() => {
    callbacks.current = { onStart, onComplete, onError, onCancelled };
  });

  const follow = useCallback(async (runId: string, controller: AbortController) => {
    setRunning(true);
    try {
      const detail = await pollRun(runId, setStatus, 1800000, 2000, controller.signal);
      if (controller.signal.aborted) {
        callbacks.current.onCancelled?.();
        return;
      }
      if (detail.status === "FAILED") {
        callbacks.current.onError?.(detail.errorMessage ?? "Analysis failed.");
      } else {
        callbacks.current.onComplete(detail);
      }
    } catch (err) {
      if (controller.signal.aborted) {
        callbacks.current.onCancelled?.();
        return;
      }
      callbacks.current.onError?.(
        err instanceof Error ? err.message : "Analysis failed to start.",
      );
    } finally {
      if (abortRef.current === controller) {
        busy.current = false;
        abortRef.current = null;
        setRunning(false);
        setStatus(null);
      }
    }
  }, []);

  useEffect(() => {
    if (!autoResume || busy.current) return;
    let mounted = true;
    const controller = new AbortController();
    const resume = async () => {
      setCheckingActive(true);
      try {
        const active = await api.getActiveRun();
        if (mounted && isActive(active)) {
          busy.current = true;
          abortRef.current = controller;
          setStatus({
            status: active.status,
            stage: active.stage,
            errorMessage: active.errorMessage,
          });
          await follow(active.id, controller);
        }
      } catch {
        /* ignore: 401 redirects globally, offline shows on next action */
      } finally {
        if (mounted) setCheckingActive(false);
      }
    };
    void resume();
    return () => {
      mounted = false;
      busy.current = false;
      controller.abort();
    };
  }, [follow, autoResume]);

  const handleClick = async () => {
    if (busy.current) return;
    busy.current = true;
    callbacks.current.onStart?.();
    setRunning(true);
    setStatus({ status: "CREATED", stage: null, errorMessage: null });
    const controller = new AbortController();
    abortRef.current = controller;
    try {
      const started =
        kind === "holding"
          ? await api.startHoldingAnalysis(holdingId!)
          : kind === "watchlist"
            ? await api.startWatchlistAnalysis(watchlistItemId!)
            : await api.startPortfolioAnalysis();
      await follow(started.runId, controller);
    } catch (err) {
      if (controller.signal.aborted) {
        callbacks.current.onCancelled?.();
        return;
      }
      if (isAlreadyInProgress(err)) {
        const active = await api.getActiveRun().catch(() => null);
        if (isActive(active)) {
          await follow(active.id, controller);
          return;
        }
      }
      callbacks.current.onError?.(
        err instanceof Error ? err.message : "Analysis failed to start.",
      );
    } finally {
      busy.current = false;
      if (abortRef.current === controller) {
        abortRef.current = null;
        setRunning(false);
        setStatus(null);
      }
    }
  };

  const handleCancelRunning = async () => {
    abortRef.current?.abort();
    setCancelling(true);
    try {
      await api.cancelActiveRun();
    } catch {
      /* abort already stops polling; server cleanup is best-effort here */
    } finally {
      setCancelling(false);
    }
  };

  return (
    <div className={styles.wrap}>
      <Button onClick={() => void handleClick()} disabled={disabled || running || checkingActive}>
        {running ? <IconRefresh width={15} height={15} /> : null}
        {running ? "Analyzing…" : "Analyze"}
      </Button>
      {running && (
        <Button
          variant="secondary"
          size="sm"
          onClick={() => void handleCancelRunning()}
          loading={cancelling}
        >
          Cancel
        </Button>
      )}
      {running && status && (
        <span className={styles.progress} role="status">
          {stageLabel(status.stage)}
        </span>
      )}
    </div>
  );
}
