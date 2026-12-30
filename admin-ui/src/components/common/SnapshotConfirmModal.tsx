"use client";

import { useEffect, useState, type FormEvent } from "react";

export interface SnapshotConfirmPayload {
  snapshotConfirmed: boolean;
  snapshotRef: string | null;
}

interface SnapshotConfirmModalProps {
  open: boolean;
  title: string;
  description: string;
  changeSummary?: readonly string[];
  initialSnapshotRef?: string;
  confirmLabel?: string;
  submitting?: boolean;
  error?: string | null;
  onCancel: () => void;
  onConfirm: (payload: SnapshotConfirmPayload) => void;
}

export function SnapshotConfirmModal({
  open,
  title,
  description,
  changeSummary = [],
  initialSnapshotRef = "",
  confirmLabel = "Confirm & Save",
  submitting = false,
  error = null,
  onCancel,
  onConfirm,
}: SnapshotConfirmModalProps) {
  const [checked, setChecked] = useState(false);
  const [snapshotRef, setSnapshotRef] = useState(initialSnapshotRef);

  useEffect(() => {
    if (open) {
      setChecked(false);
      setSnapshotRef(initialSnapshotRef);
    }
  }, [open, initialSnapshotRef]);

  if (!open) {
    return null;
  }

  function handleSubmit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    if (!checked || submitting) {
      return;
    }
    const trimmed = snapshotRef.trim();
    onConfirm({
      snapshotConfirmed: true,
      snapshotRef: trimmed.length > 0 ? trimmed : null,
    });
  }

  return (
    <div
      className="fixed inset-0 z-[60] flex items-center justify-center p-4"
      role="dialog"
      aria-modal="true"
      aria-labelledby="snapshot-confirm-title"
    >
      <div
        className="fixed inset-0 bg-slate-900/60"
        onClick={() => !submitting && onCancel()}
        aria-hidden="true"
      />
      <div className="relative z-10 w-full max-w-lg rounded-xl border border-amber-200 bg-white p-6 shadow-xl">
        <div className="flex items-start justify-between gap-3">
          <div>
            <p className="text-[11px] font-semibold uppercase tracking-wide text-amber-700">
              Snapshot Reminder · S1 / S4 (Planning/07 §2.1)
            </p>
            <h2
              id="snapshot-confirm-title"
              className="mt-0.5 text-lg font-semibold text-slate-900"
            >
              {title}
            </h2>
          </div>
          <button
            type="button"
            onClick={onCancel}
            disabled={submitting}
            className="rounded-md px-2 py-1 text-xs font-medium text-slate-500 hover:bg-slate-100"
          >
            Close
          </button>
        </div>

        <p className="mt-2 text-xs leading-relaxed text-slate-600">
          {description}
        </p>

        {changeSummary.length > 0 ? (
          <ul className="mt-3 space-y-1 rounded-lg border border-slate-200 bg-slate-50 px-3 py-2.5 text-xs text-slate-700">
            {changeSummary.map((item) => (
              <li key={item} className="font-mono text-[11px]">
                • {item}
              </li>
            ))}
          </ul>
        ) : null}

        <form onSubmit={handleSubmit} className="mt-4 space-y-4">
          {error ? (
            <div
              role="alert"
              className="rounded-lg border border-rose-200 bg-rose-50 px-3 py-2 text-xs text-rose-900"
            >
              {error}
            </div>
          ) : null}

          <label className="flex items-start gap-2.5 rounded-lg border border-amber-200 bg-amber-50 p-3 text-xs text-amber-950">
            <input
              type="checkbox"
              checked={checked}
              onChange={(e) => setChecked(e.target.checked)}
              className="mt-0.5 h-4 w-4 rounded border-amber-400 text-amber-700"
              required
            />
            <span>
              I confirm Pre-Change Snapshot <strong>S1</strong> (AP Cloud Portal)
              and/or <strong>S4</strong> (PostgreSQL dump) has been verified
              outside the repository before applying this sensitive change.
            </span>
          </label>

          <label className="block text-xs">
            <span className="font-medium text-slate-700">
              Snapshot Reference (optional, recorded in{" "}
              <code className="font-mono">audit_logs</code>)
            </span>
            <input
              value={snapshotRef}
              onChange={(e) => setSnapshotRef(e.target.value)}
              placeholder="swm-db-cp2-<YYYYMMDD>-<HHMM>Z-01"
              maxLength={128}
              className="mt-1 w-full rounded-lg border border-slate-300 px-2.5 py-2 font-mono text-xs text-slate-900"
            />
          </label>

          <div className="flex justify-end gap-2 border-t border-slate-100 pt-3">
            <button
              type="button"
              onClick={onCancel}
              disabled={submitting}
              className="rounded-lg border border-slate-300 bg-white px-3.5 py-2 text-xs font-medium text-slate-700 hover:bg-slate-50"
            >
              Cancel
            </button>
            <button
              type="submit"
              disabled={!checked || submitting}
              className="rounded-lg bg-amber-600 px-4 py-2 text-xs font-semibold text-white hover:bg-amber-700 disabled:cursor-not-allowed disabled:opacity-50"
            >
              {submitting ? "Applying..." : confirmLabel}
            </button>
          </div>
        </form>
      </div>
    </div>
  );
}
