"use client";

import { useState } from "react";
import { RunbookDrawer } from "@/components/nms/RunbookDrawer";
import { CapabilityStateBadge } from "@/components/nms/StatusBadges";
import {
  TIER2_CONTROL_OPS,
  type CapabilityMatrixView,
  type CapabilityState,
  type Tier2ControlOp,
} from "@/components/nms/nms-types";

const TIER2_LABELS: Record<Tier2ControlOp, string> = {
  discover: "Discover",
  provision: "Provision",
  readback: "Readback",
  disconnect_session: "Disconnect Session",
  apply_policy: "Apply Policy",
};

interface CapabilityMatrixPanelProps {
  matrix: CapabilityMatrixView;
  apIdentifier?: string;
}

export function CapabilityMatrixPanel({
  matrix,
  apIdentifier,
}: CapabilityMatrixPanelProps) {
  const [runbookOpen, setRunbookOpen] = useState(false);

  const tier1Entries = Object.entries(matrix.tier1).sort(([a], [b]) =>
    a.localeCompare(b),
  );
  const tier2Entries = Object.entries(matrix.tier2).sort(([a], [b]) =>
    a.localeCompare(b),
  );

  return (
    <section
      aria-labelledby="capability-matrix-heading"
      className="rounded-xl border border-slate-200 bg-white p-5 shadow-sm"
    >
      <div className="flex flex-col gap-3 border-b border-slate-200 pb-4 sm:flex-row sm:items-start sm:justify-between">
        <div>
          <h2
            id="capability-matrix-heading"
            className="text-base font-semibold text-slate-900"
          >
            Capability Matrix (INV-3 · Capability Truth)
          </h2>
          <p className="mt-1 text-xs text-slate-600">
            Adapter:{" "}
            <span className="font-mono font-medium text-slate-900">
              {matrix.vendor_code}
            </span>{" "}
            · Version:{" "}
            <span className="font-mono font-medium text-slate-900">
              {matrix.adapter_version}
            </span>{" "}
            · Grant methods:{" "}
            <span className="font-mono text-slate-800">
              {matrix.grant_methods.length > 0
                ? matrix.grant_methods.join(", ")
                : "N/A"}
            </span>
          </p>
        </div>
        {matrix.manual_runbook_required ? (
          <button
            type="button"
            onClick={() => setRunbookOpen(true)}
            className="shrink-0 rounded-lg border border-amber-300 bg-amber-50 px-3 py-1.5 text-xs font-semibold text-amber-950 transition hover:bg-amber-100 focus-visible:outline focus-visible:outline-2 focus-visible:outline-amber-700"
          >
            Open Manual Runbook (§3.1)
          </button>
        ) : null}
      </div>

      {matrix.manual_runbook_required ? (
        <div className="mt-4 rounded-lg border border-amber-200 bg-amber-50 px-3.5 py-2.5 text-xs text-amber-950">
          <p className="font-semibold">Manual Runbook Required</p>
          <p className="mt-0.5 text-amber-900">
            One or more Tier 2 active controls are disabled directly from{" "}
            <code className="rounded bg-amber-100 px-1 py-0.5 font-mono text-[11px]">
              capability_profile_json
            </code>
            . Follow{" "}
            <code className="rounded bg-amber-100 px-1 py-0.5 font-mono text-[11px]">
              {matrix.runbook_ref}
            </code>{" "}
            for Cloud Portal &amp; rollback procedures.
          </p>
        </div>
      ) : null}

      <div className="mt-5 grid gap-5 lg:grid-cols-2">
        <div>
          <h3 className="text-xs font-semibold uppercase tracking-wide text-slate-600">
            Tier 1 — Core Portal &amp; AAA
          </h3>
          <dl className="mt-2.5 divide-y divide-slate-100 rounded-lg border border-slate-200">
            {tier1Entries.map(([capKey, state]) => (
              <div
                key={capKey}
                className="flex items-center justify-between gap-3 px-3 py-2 text-xs"
              >
                <dt className="font-mono text-slate-700">{capKey}</dt>
                <dd>
                  <CapabilityStateBadge state={state} />
                </dd>
              </div>
            ))}
          </dl>
        </div>

        <div>
          <h3 className="text-xs font-semibold uppercase tracking-wide text-slate-600">
            Tier 2 — Active Control &amp; Telemetry
          </h3>
          <dl className="mt-2.5 divide-y divide-slate-100 rounded-lg border border-slate-200">
            {tier2Entries.map(([capKey, state]) => (
              <div
                key={capKey}
                className="flex items-center justify-between gap-3 px-3 py-2 text-xs"
              >
                <dt className="font-mono text-slate-700">{capKey}</dt>
                <dd>
                  <CapabilityStateBadge state={state} />
                </dd>
              </div>
            ))}
          </dl>
        </div>
      </div>

      <div className="mt-5 border-t border-slate-200 pt-4">
        <div className="flex flex-wrap items-center justify-between gap-2">
          <h3 className="text-xs font-semibold uppercase tracking-wide text-slate-600">
            Tier 2 Control Actions (Capability-Gated)
          </h3>
          <span className="text-[11px] text-slate-500">
            Zero vendor branching — gated strictly by{" "}
            <code className="font-mono">tier2_actions_enabled</code>
          </span>
        </div>
        <div className="mt-2.5 flex flex-wrap gap-2">
          {TIER2_CONTROL_OPS.map((op) => {
            const enabled = matrix.tier2_actions_enabled[op] === true;
            const state: CapabilityState = matrix.tier2[op] ?? "UNKNOWN";
            return (
              <button
                key={op}
                type="button"
                disabled={!enabled}
                aria-disabled={!enabled}
                title={
                  enabled
                    ? `${TIER2_LABELS[op]} is SUPPORTED`
                    : `${TIER2_LABELS[op]} is locked (${state}) — use Manual Runbook`
                }
                className={`rounded-lg border px-3 py-1.5 text-xs font-medium ${
                  enabled
                    ? "border-slate-300 bg-white text-slate-800 hover:bg-slate-50"
                    : "cursor-not-allowed border-slate-200 bg-slate-100 text-slate-400"
                }`}
              >
                {TIER2_LABELS[op]}
                {!enabled ? ` (Locked: ${state})` : ""}
              </button>
            );
          })}
        </div>
      </div>

      {matrix.notes ? (
        <p className="mt-4 rounded-lg bg-slate-50 px-3 py-2 text-xs text-slate-600">
          {matrix.notes}
        </p>
      ) : null}

      <RunbookDrawer
        open={runbookOpen}
        onClose={() => setRunbookOpen(false)}
        runbookRef={matrix.runbook_ref}
        apIdentifier={apIdentifier}
      />
    </section>
  );
}
