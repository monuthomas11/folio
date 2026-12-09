"use client";

import { useState, type FormEvent } from "react";
import type { Holding, HoldingsInput } from "@/lib/types";
import { Button } from "@/components/ui/button";
import { formatPrice, formatQuantity } from "@/lib/format";
import styles from "./holding-inline-edit.module.css";

type EditMode = "details" | "buy" | "sell";

interface HoldingInlineEditProps {
  holding: Holding;
  onSave: (id: string, input: HoldingsInput) => Promise<void>;
  onBuy: (id: string, input: { quantity: number; price: number }) => Promise<void>;
  onSell: (id: string, input: { quantity: number; exitPrice: number }) => Promise<void>;
  onCancel: () => void;
}

const BROKERS = ["Zerodha", "Groww", "Fyers"] as const;

const MODES: { value: EditMode; label: string }[] = [
  { value: "details", label: "Details" },
  { value: "buy", label: "Add shares" },
  { value: "sell", label: "Sell shares" },
];

function toInput(h: Holding): HoldingsInput {
  return {
    symbol: h.symbol,
    quantity: h.quantity,
    avgBuyPrice: h.avgBuyPrice,
    stopLoss: h.stopLoss,
    targetPrice: h.targetPrice,
    broker: h.broker,
    sector: h.sector,
  };
}

export function HoldingInlineEdit({
  holding,
  onSave,
  onBuy,
  onSell,
  onCancel,
}: HoldingInlineEditProps) {
  const [mode, setMode] = useState<EditMode>("details");
  const [form, setForm] = useState<HoldingsInput>(() => toInput(holding));
  const [buyQuantity, setBuyQuantity] = useState("");
  const [buyPrice, setBuyPrice] = useState(
    holding.currentLtp != null ? String(holding.currentLtp) : "",
  );
  const [sellQuantity, setSellQuantity] = useState("");
  const [sellPrice, setSellPrice] = useState(
    holding.currentLtp != null ? String(holding.currentLtp) : "",
  );
  const [saving, setSaving] = useState(false);
  const [error, setError] = useState<string | null>(null);

  const setField = <K extends keyof HoldingsInput>(key: K, value: HoldingsInput[K]) => {
    setForm((prev) => ({ ...prev, [key]: value }));
  };

  const selectMode = (next: EditMode) => {
    if (saving) return;
    setMode(next);
    setError(null);
  };

  const buyQty = Number(buyQuantity);
  const buyRate = Number(buyPrice);
  const buyValid =
    Number.isFinite(buyQty) && buyQty > 0 && Number.isFinite(buyRate) && buyRate > 0;
  const projectedQuantity = buyValid ? holding.quantity + buyQty : null;
  const projectedAvgPrice =
    buyValid && projectedQuantity
      ? (holding.quantity * holding.avgBuyPrice + buyQty * buyRate) / projectedQuantity
      : null;

  const sellQty = Number(sellQuantity);
  const sellRate = Number(sellPrice);
  const sellValid =
    Number.isFinite(sellQty) && sellQty > 0 && sellQty <= holding.quantity;
  const remainingQuantity = sellValid ? holding.quantity - sellQty : null;

  const readError = (err: unknown, fallback: string) =>
    err instanceof Error && err.message ? err.message : fallback;

  const handleSave = async (e: FormEvent) => {
    e.preventDefault();
    setError(null);
    if (!form.symbol.trim()) {
      setError("Symbol is required.");
      return;
    }
    if (form.quantity <= 0 || form.avgBuyPrice <= 0) {
      setError("Quantity and average buy price must be greater than zero.");
      return;
    }
    setSaving(true);
    try {
      await onSave(holding.id, form);
    } catch (err) {
      setError(readError(err, "Couldn't save the holding. Please try again."));
    } finally {
      setSaving(false);
    }
  };

  const handleBuy = async (e: FormEvent) => {
    e.preventDefault();
    setError(null);
    if (!buyValid) {
      setError("Enter a quantity and price greater than zero.");
      return;
    }
    setSaving(true);
    try {
      await onBuy(holding.id, { quantity: buyQty, price: buyRate });
    } catch (err) {
      setError(readError(err, "Couldn't record the purchase. Please try again."));
    } finally {
      setSaving(false);
    }
  };

  const handleSell = async (e: FormEvent) => {
    e.preventDefault();
    setError(null);
    if (!Number.isFinite(sellQty) || sellQty <= 0) {
      setError("Enter a quantity greater than zero.");
      return;
    }
    if (sellQty > holding.quantity) {
      setError(`Enter no more than ${formatQuantity(holding.quantity)} shares.`);
      return;
    }
    if (!Number.isFinite(sellRate) || sellRate <= 0) {
      setError("Enter the price at which you sold these shares.");
      return;
    }
    setSaving(true);
    try {
      await onSell(holding.id, { quantity: sellQty, exitPrice: sellRate });
    } catch (err) {
      setError(readError(err, "Couldn't record the sale. Please try again."));
    } finally {
      setSaving(false);
    }
  };

  return (
    <div className={styles.form}>
      <div className={styles.header}>
        <span className={styles.title}>{holding.symbol}</span>
        <span className={styles.hint}>
          {mode === "details"
            ? "Your records stay as entered — prices refresh on demand."
            : mode === "buy"
              ? "New shares are blended into your average buy price."
              : "Sold shares are matched oldest-first and logged in realized P/L."}
        </span>
      </div>

      <div className={styles.tabs} role="tablist" aria-label="Holding actions">
        {MODES.map((option) => {
          const active = option.value === mode;
          return (
            <button
              key={option.value}
              type="button"
              role="tab"
              aria-selected={active}
              className={active ? styles.tabActive : styles.tab}
              onClick={() => selectMode(option.value)}
              disabled={saving}
            >
              {option.label}
            </button>
          );
        })}
      </div>

      {mode === "details" && (
        <form className={styles.panel} onSubmit={handleSave}>
          <div className={styles.grid}>
            <label className={styles.field}>
              <span className={styles.label}>Symbol</span>
              <input
                className={styles.input}
                type="text"
                autoCapitalize="characters"
                value={form.symbol}
                onChange={(e) => setField("symbol", e.target.value.toUpperCase())}
                autoFocus
                required
              />
            </label>

            <label className={styles.field}>
              <span className={styles.label}>Quantity</span>
              <input
                className={styles.input}
                type="number"
                inputMode="decimal"
                min={0}
                step="any"
                value={form.quantity || ""}
                onChange={(e) => setField("quantity", Number(e.target.value))}
                required
              />
            </label>

            <label className={styles.field}>
              <span className={styles.label}>Avg buy price (₹)</span>
              <input
                className={styles.input}
                type="number"
                inputMode="decimal"
                min={0}
                step="any"
                value={form.avgBuyPrice || ""}
                onChange={(e) => setField("avgBuyPrice", Number(e.target.value))}
                required
              />
            </label>

            <label className={styles.field}>
              <span className={styles.label}>Stop-loss (₹)</span>
              <input
                className={styles.input}
                type="number"
                inputMode="decimal"
                min={0}
                step="any"
                placeholder="Optional"
                value={form.stopLoss ?? ""}
                onChange={(e) =>
                  setField("stopLoss", e.target.value === "" ? null : Number(e.target.value))
                }
              />
            </label>

            <label className={styles.field}>
              <span className={styles.label}>Target (₹)</span>
              <input
                className={styles.input}
                type="number"
                inputMode="decimal"
                min={0}
                step="any"
                placeholder="Optional"
                value={form.targetPrice ?? ""}
                onChange={(e) =>
                  setField("targetPrice", e.target.value === "" ? null : Number(e.target.value))
                }
              />
            </label>

            <label className={styles.field}>
              <span className={styles.label}>Broker</span>
              <select
                className={styles.input}
                value={form.broker ?? ""}
                onChange={(e) => setField("broker", e.target.value || null)}
              >
                <option value="">Select broker</option>
                {BROKERS.map((broker) => (
                  <option key={broker} value={broker}>
                    {broker}
                  </option>
                ))}
                {form.broker && !BROKERS.includes(form.broker as (typeof BROKERS)[number]) && (
                  <option value={form.broker}>{form.broker}</option>
                )}
              </select>
            </label>

            <label className={styles.field}>
              <span className={styles.label}>Sector</span>
              <input
                className={styles.input}
                type="text"
                placeholder="IT, Banking, Pharma…"
                value={form.sector ?? ""}
                onChange={(e) => setField("sector", e.target.value || null)}
              />
            </label>
          </div>

          {error && (
            <p className={styles.error} role="alert">
              {error}
            </p>
          )}

          <div className={styles.actions}>
            <Button type="button" variant="ghost" size="sm" onClick={onCancel} disabled={saving}>
              Cancel
            </Button>
            <Button type="submit" size="sm" loading={saving}>
              {saving ? "Saving" : "Save changes"}
            </Button>
          </div>
        </form>
      )}

      {mode === "buy" && (
        <form className={styles.panel} onSubmit={handleBuy}>
          <p className={styles.position}>
            Open position
            <strong>
              {formatQuantity(holding.quantity)} shares at {formatPrice(holding.avgBuyPrice)}
            </strong>
          </p>

          <div className={styles.adjustGrid}>
            <label className={styles.field}>
              <span className={styles.label}>Shares to add</span>
              <input
                className={styles.input}
                type="number"
                inputMode="decimal"
                min={0}
                step="any"
                placeholder="e.g. 5"
                value={buyQuantity}
                onChange={(e) => setBuyQuantity(e.target.value)}
                autoFocus
              />
            </label>

            <label className={styles.field}>
              <span className={styles.label}>Buy price (₹)</span>
              <input
                className={styles.input}
                type="number"
                inputMode="decimal"
                min={0}
                step="any"
                placeholder="Latest traded price"
                value={buyPrice}
                onChange={(e) => setBuyPrice(e.target.value)}
              />
            </label>
          </div>

          {projectedQuantity != null && projectedAvgPrice != null && (
            <div className={styles.preview}>
              <div>
                <span className={styles.previewLabel}>New quantity</span>
                <span className={styles.previewValue}>{formatQuantity(projectedQuantity)}</span>
              </div>
              <div>
                <span className={styles.previewLabel}>New average</span>
                <span className={styles.previewValue}>{formatPrice(projectedAvgPrice)}</span>
              </div>
              <div>
                <span className={styles.previewLabel}>Added cost</span>
                <span className={styles.previewValue}>{formatPrice(buyQty * buyRate)}</span>
              </div>
            </div>
          )}

          {error && (
            <p className={styles.error} role="alert">
              {error}
            </p>
          )}

          <div className={styles.actions}>
            <Button type="button" variant="ghost" size="sm" onClick={onCancel} disabled={saving}>
              Cancel
            </Button>
            <Button type="submit" size="sm" loading={saving}>
              {saving ? "Adding" : "Add shares"}
            </Button>
          </div>
        </form>
      )}

      {mode === "sell" && (
        <form className={styles.panel} onSubmit={handleSell}>
          <p className={styles.position}>
            Open position
            <strong>
              {formatQuantity(holding.quantity)} shares at {formatPrice(holding.avgBuyPrice)}
            </strong>
          </p>

          <div className={styles.adjustGrid}>
            <label className={styles.field}>
              <span className={styles.label}>Shares to sell</span>
              <input
                className={styles.input}
                type="number"
                inputMode="decimal"
                min={0}
                max={holding.quantity}
                step="any"
                placeholder={`Up to ${formatQuantity(holding.quantity)}`}
                value={sellQuantity}
                onChange={(e) => setSellQuantity(e.target.value)}
                autoFocus
              />
            </label>

            <label className={styles.field}>
              <span className={styles.label}>Sell price (₹)</span>
              <input
                className={styles.input}
                type="number"
                inputMode="decimal"
                min={0}
                step="any"
                placeholder="Latest traded price"
                value={sellPrice}
                onChange={(e) => setSellPrice(e.target.value)}
              />
            </label>
          </div>

          <p className={styles.note}>
            {remainingQuantity != null
              ? `${formatQuantity(remainingQuantity)} shares will remain open. `
              : ""}
            Cost basis is matched oldest-first (FIFO); your average cost updates from the shares
            that remain, and the sale appears in your realized P/L.
          </p>

          {error && (
            <p className={styles.error} role="alert">
              {error}
            </p>
          )}

          <div className={styles.actions}>
            <Button type="button" variant="ghost" size="sm" onClick={onCancel} disabled={saving}>
              Cancel
            </Button>
            <Button type="submit" variant="secondary" size="sm" loading={saving}>
              {saving ? "Selling" : "Sell shares"}
            </Button>
          </div>
        </form>
      )}
    </div>
  );
}