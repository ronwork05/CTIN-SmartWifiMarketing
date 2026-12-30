"use client";

import { useEffect } from "react";

interface RunbookDrawerProps {
  open: boolean;
  onClose: () => void;
  runbookRef: string;
  apIdentifier?: string;
}

const RECOVERY_STEPS: readonly { title: string; detail: string }[] = [
  {
    title: "1. Restore Cloud Portal settings from Snapshot S1",
    detail:
      "Open the vendor Cloud Portal and restore each field manually from the S1 screenshot/table: SSIDs, External Guest Portal binding, RADIUS Server/Ports, Allowed Domains, and VLAN mode.",
  },
  {
    title: "2. Restore host ACL / UFW firewall rules from Snapshot S2",
    detail:
      "Restore saved UFW and DOCKER-USER rules on the Lab VM and verify with `ufw status numbered` so guest traffic stays isolated from management ports.",
  },
  {
    title: "3. Verify manually (readback API is UNSUPPORTED)",
    detail:
      "Compare live Cloud Portal settings line by line against Snapshot S1. Never assume automation readback succeeded when capability state is UNSUPPORTED or UNKNOWN.",
  },
  {
    title: "4. Fail-Closed when uncertain",
    detail:
      "If any setting cannot be confirmed cleanly, disable the Guest SSID instead of leaving a half-configured or permissive portal active.",
  },
];

const FAIL_CLOSED_CHECKS: readonly { step: string; expectation: string }[] = [
  {
    step: "1. Guest device before Portal flow",
    expectation: "No Internet access (pre-auth stays blocked).",
  },
  {
    step: "2. Decline Terms on Portal (TC-CP1-04)",
    expectation: "No Internet access, no Grant action issued.",
  },
  {
    step: "3. Stop FreeRADIUS and retry (TC-CP1-09)",
    expectation: "No Internet access; restart FreeRADIUS after check.",
  },
  {
    step: "4. Guest VLAN isolation probe (TC-CP1-08)",
    expectation: "All internal targets and admin ports are blocked.",
  },
  {
    step: "5. End-to-end smoke test (TC-CP1-01)",
    expectation: "Succeeds only after explicit consent and Data Plane Start.",
  },
];

export function RunbookDrawer({
  open,
  onClose,
  runbookRef,
  apIdentifier,
}: RunbookDrawerProps) {
  useEffect(() => {
    if (!open) return;
    function onKeyDown(event: KeyboardEvent) {
      if (event.key === "Escape") {
        onClose();
      }
    }
    window.addEventListener("keydown", onKeyDown);
    return () => window.removeEventListener("keydown", onKeyDown);
  }, [open, onClose]);

  if (!open) {
    return null;
  }

  return (
    <div
      className="fixed inset-0 z-50 flex justify-end"
      role="dialog"
      aria-modal="true"
      aria-labelledby="runbook-drawer-title"
    >
      <div
        className="fixed inset-0 bg-slate-900/50"
        onClick={onClose}
        aria-hidden="true"
      />
      <aside className="relative z-10 flex h-full w-full max-w-lg flex-col bg-white shadow-xl">
        <div className="flex items-start justify-between border-b border-slate-200 px-6 py-4">
          <div>
            <p className="text-[11px] font-semibold uppercase tracking-wide text-amber-700">
              Manual Operations Runbook · INV-3
            </p>
            <h2
              id="runbook-drawer-title"
              className="mt-0.5 text-lg font-semibold text-slate-900"
            >
              AP / Network Rollback &amp; Recovery
            </h2>
            {apIdentifier ? (
              <p className="mt-0.5 font-mono text-xs text-slate-500">
                Device: {apIdentifier}
              </p>
            ) : null}
          </div>
          <button
            type="button"
            onClick={onClose}
            className="rounded-md border border-slate-300 px-2.5 py-1 text-xs font-medium text-slate-700 hover:bg-slate-50 focus-visible:outline focus-visible:outline-2 focus-visible:outline-slate-900"
            aria-label="Close runbook drawer"
          >
            Close
          </button>
        </div>

        <div className="flex-1 space-y-6 overflow-y-auto px-6 py-5 text-sm text-slate-700">
          <div className="rounded-lg border border-slate-200 bg-slate-50 p-3">
            <p className="text-xs font-semibold uppercase tracking-wide text-slate-600">
              Canonical Reference
            </p>
            <p className="mt-1 break-all font-mono text-xs text-slate-900">
              {runbookRef}
            </p>
            <p className="mt-1.5 text-xs text-slate-600">
              Tier 2 active device controls are locked because the adapter capability matrix marks
              them <span className="font-semibold text-rose-700">UNSUPPORTED</span> or{" "}
              <span className="font-semibold text-amber-700">UNKNOWN</span>. Never simulate
              Tier 2 automation in the UI.
            </p>
          </div>

          <section aria-labelledby="runbook-steps-heading">
            <h3
              id="runbook-steps-heading"
              className="text-sm font-semibold text-slate-900"
            >
              Manual Recovery Steps (S1 &amp; S2 — §3.1)
            </h3>
            <ol className="mt-3 space-y-3">
              {RECOVERY_STEPS.map((item) => (
                <li
                  key={item.title}
                  className="rounded-lg border border-slate-200 bg-white p-3"
                >
                  <p className="font-semibold text-slate-900">{item.title}</p>
                  <p className="mt-1 text-xs leading-relaxed text-slate-600">
                    {item.detail}
                  </p>
                </li>
              ))}
            </ol>
          </section>

          <section aria-labelledby="runbook-verify-heading">
            <h3
              id="runbook-verify-heading"
              className="text-sm font-semibold text-slate-900"
            >
              Mandatory 5-Step Fail-Closed Check (§3.4)
            </h3>
            <p className="mt-1 text-xs text-slate-600">
              Re-enable the Guest SSID only after all 5 checks pass. Target RTO: &lt; 15 minutes.
            </p>
            <ul className="mt-3 divide-y divide-slate-200 rounded-lg border border-slate-200 bg-white">
              {FAIL_CLOSED_CHECKS.map((check) => (
                <li key={check.step} className="px-3 py-2.5">
                  <p className="text-xs font-semibold text-slate-900">
                    {check.step}
                  </p>
                  <p className="mt-0.5 text-xs text-slate-600">
                    {check.expectation}
                  </p>
                </li>
              ))}
            </ul>
          </section>

          <div className="rounded-lg border border-rose-200 bg-rose-50 p-3 text-xs text-rose-900">
            <p className="font-semibold">Prohibited Actions</p>
            <p className="mt-1">
              Fail-Open / Bypass mode, expanding Walled Garden to admin hosts, or disabling
              RADIUS authentication are strictly forbidden without written PO authorization.
            </p>
          </div>
        </div>
      </aside>
    </div>
  );
}
