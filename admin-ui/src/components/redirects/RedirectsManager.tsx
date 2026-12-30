"use client";

import { useCallback, useEffect, useState, type FormEvent } from "react";
import { useAuth } from "@/components/auth/AuthProvider";
import {
  SnapshotConfirmModal,
  type SnapshotConfirmPayload,
} from "@/components/common/SnapshotConfirmModal";
import {
  fetchAccessPoint,
  formatErrorMessage,
  formatUtcTimestamp,
  isConflictError,
  updateAccessPoint,
} from "@/components/nms/nms-api";
import {
  ConflictAlertBanner,
  PermissionDeniedPanel,
} from "@/components/nms/StatusBadges";
import {
  fetchCampaignRevisions,
  fetchCampaigns,
  fetchDualAllowlists,
  publishRedirectRevision,
  updateRedirectAllowlist,
} from "@/components/redirects/redirects-api";
import type {
  ApGrantAllowlistSummary,
  CampaignRevisionView,
  CampaignSummaryView,
  DualAllowlistView,
} from "@/components/redirects/redirects-types";
import { hasPermission } from "@/lib/navigation";

function parseHostLines(raw: string): string[] {
  return raw
    .split(/[\n,]+/)
    .map((item) => item.trim().toLowerCase())
    .filter((item) => item.length > 0);
}

type PendingAction =
  | {
      kind: "redirect_revision";
      campaign: CampaignSummaryView;
      url: string;
      summary: string[];
    }
  | {
      kind: "redirect_allowlist";
      hosts: string[];
      summary: string[];
    }
  | {
      kind: "ap_grant_hosts";
      ap: ApGrantAllowlistSummary;
      hosts: string[];
      summary: string[];
    }
  | {
      kind: "ap_ssid_map";
      ap: ApGrantAllowlistSummary;
      ssidMap: Record<string, string>;
      summary: string[];
    };

export function RedirectsManager() {
  const { session } = useAuth();
  const canManage = hasPermission(session, "campaign.manage");
  const canManageNms = hasPermission(session, "nms.manage");

  const [campaigns, setCampaigns] = useState<CampaignSummaryView[]>([]);
  const [allowlists, setAllowlists] = useState<DualAllowlistView | null>(null);
  const [revisionsByCampaign, setRevisionsByCampaign] = useState<
    Record<string, CampaignRevisionView[]>
  >({});
  const [expandedCampaignId, setExpandedCampaignId] = useState<string | null>(
    null,
  );
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);
  const [notice, setNotice] = useState<string | null>(null);

  // Redirect draft URLs per campaign
  const [redirectDrafts, setRedirectDrafts] = useState<Record<string, string>>(
    {},
  );
  const [campaignConflict, setCampaignConflict] = useState<{
    campaignId: string;
    message: string;
    correlationId?: string;
  } | null>(null);

  // Tenant redirect allowlist draft
  const [redirectHostsText, setRedirectHostsText] = useState("");

  // Per-AP grant host & SSID binding drafts
  const [grantDrafts, setGrantDrafts] = useState<Record<string, string>>({});
  const [ssidDrafts, setSsidDrafts] = useState<Record<string, string>>({});
  const [apConflict, setApConflict] = useState<{
    apId: string;
    message: string;
    correlationId?: string;
  } | null>(null);

  // Snapshot confirmation modal state
  const [pendingAction, setPendingAction] = useState<PendingAction | null>(
    null,
  );
  const [submitting, setSubmitting] = useState(false);
  const [modalError, setModalError] = useState<string | null>(null);

  const loadData = useCallback(async () => {
    if (!canManage) {
      setLoading(false);
      return;
    }
    setLoading(true);
    setError(null);
    try {
      const [campRows, dual] = await Promise.all([
        fetchCampaigns(),
        fetchDualAllowlists(),
      ]);
      setCampaigns(campRows);
      setAllowlists(dual);
      setRedirectHostsText(dual.redirect_allowlist.allowed_redirect_hosts.join("\n"));

      const nextRedirectDrafts: Record<string, string> = {};
      for (const camp of campRows) {
        nextRedirectDrafts[camp.campaign_id] = camp.redirect_after_connect ?? "";
      }
      setRedirectDrafts(nextRedirectDrafts);

      const nextGrantDrafts: Record<string, string> = {};
      const nextSsidDrafts: Record<string, string> = {};
      for (const ap of dual.grant_allowlists) {
        nextGrantDrafts[ap.ap_id] = ap.allowed_grant_hosts_json.join("\n");
        nextSsidDrafts[ap.ap_id] = Object.entries(ap.ssid_map)
          .map(([k, v]) => `${k}=${v}`)
          .join("\n");
      }
      setGrantDrafts(nextGrantDrafts);
      setSsidDrafts(nextSsidDrafts);
    } catch (err) {
      setError(
        formatErrorMessage(err, "Failed to load redirect & allowlist configuration."),
      );
    } finally {
      setLoading(false);
    }
  }, [canManage]);

  useEffect(() => {
    void loadData();
  }, [loadData]);

  async function toggleRevisions(campaignId: string) {
    if (expandedCampaignId === campaignId) {
      setExpandedCampaignId(null);
      return;
    }
    setExpandedCampaignId(campaignId);
    try {
      const revs = await fetchCampaignRevisions(campaignId);
      setRevisionsByCampaign((prev) => ({ ...prev, [campaignId]: revs }));
    } catch (err) {
      setError(formatErrorMessage(err, "Failed to load revision history."));
    }
  }

  function handleQueueRedirectUpdate(
    event: FormEvent<HTMLFormElement>,
    campaign: CampaignSummaryView,
  ) {
    event.preventDefault();
    setError(null);
    setNotice(null);
    setCampaignConflict(null);
    setModalError(null);

    const url = (redirectDrafts[campaign.campaign_id] ?? "").trim();
    if (!url.toLowerCase().startsWith("https://")) {
      setError("redirect_after_connect must start with https:// (INV-2).");
      return;
    }
    setPendingAction({
      kind: "redirect_revision",
      campaign,
      url,
      summary: [
        `Campaign: ${campaign.name} (row_version v${campaign.row_version})`,
        `Publish immutable revision_no + 1`,
        `redirect_after_connect: ${campaign.redirect_after_connect ?? "N/A"} -> ${url}`,
      ],
    });
  }

  function handleQueueRedirectAllowlist(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    setError(null);
    setNotice(null);
    setModalError(null);

    const hosts = parseHostLines(redirectHostsText);
    if (hosts.length === 0) {
      setError("Provide at least one bare lowercase HTTPS FQDN.");
      return;
    }
    setPendingAction({
      kind: "redirect_allowlist",
      hosts,
      summary: [
        "Scope: Tenant allowed_redirect_hosts (Landing hosts ONLY)",
        `Hosts: ${hosts.join(", ")}`,
      ],
    });
  }

  function handleQueueGrantHosts(
    event: FormEvent<HTMLFormElement>,
    ap: ApGrantAllowlistSummary,
  ) {
    event.preventDefault();
    setError(null);
    setNotice(null);
    setApConflict(null);
    setModalError(null);

    const hosts = parseHostLines(grantDrafts[ap.ap_id] ?? "");
    if (hosts.length === 0) {
      setError("Provide at least one bare lowercase HTTPS Auth Grant FQDN.");
      return;
    }
    setPendingAction({
      kind: "ap_grant_hosts",
      ap,
      hosts,
      summary: [
        `AP: ${ap.ap_identifier} (row_version v${ap.row_version})`,
        "Scope: allowed_grant_hosts_json (Auth Grant hosts ONLY)",
        `Hosts: ${hosts.join(", ")}`,
      ],
    });
  }

  function handleQueueSsidMap(
    event: FormEvent<HTMLFormElement>,
    ap: ApGrantAllowlistSummary,
  ) {
    event.preventDefault();
    setError(null);
    setNotice(null);
    setApConflict(null);
    setModalError(null);

    const rawLines = (ssidDrafts[ap.ap_id] ?? "")
      .split("\n")
      .map((l) => l.trim())
      .filter((l) => l.length > 0);
    const nextMap: Record<string, string> = {};
    for (const line of rawLines) {
      const idx = line.indexOf("=");
      if (idx <= 0 || idx === line.length - 1) {
        setError(`Invalid SSID binding line "${line}". Use SSID=campaign_or_profile.`);
        return;
      }
      const ssid = line.slice(0, idx).trim();
      const target = line.slice(idx + 1).trim();
      if (!ssid || !target) {
        setError(`Invalid SSID binding line "${line}".`);
        return;
      }
      if (Object.prototype.hasOwnProperty.call(nextMap, ssid)) {
        setError(`Duplicate SSID key "${ssid}" in binding list.`);
        return;
      }
      nextMap[ssid] = target;
    }
    setPendingAction({
      kind: "ap_ssid_map",
      ap,
      ssidMap: nextMap,
      summary: [
        `AP: ${ap.ap_identifier} (row_version v${ap.row_version})`,
        `ssid_map entries: ${Object.keys(nextMap).length}`,
      ],
    });
  }

  async function executeConfirmedAction(payload: SnapshotConfirmPayload) {
    if (!pendingAction || !payload.snapshotConfirmed) {
      return;
    }
    setSubmitting(true);
    setModalError(null);
    try {
      if (pendingAction.kind === "redirect_revision") {
        const result = await publishRedirectRevision(
          pendingAction.campaign.campaign_id,
          {
            row_version: pendingAction.campaign.row_version,
            redirect_after_connect: pendingAction.url,
            snapshot_confirmed: true,
            snapshot_ref: payload.snapshotRef,
          },
        );
        setNotice(
          `Published immutable revision v${result.revision.revision_no} for "${result.campaign.name}" (row_version v${result.campaign.row_version}).`,
        );
        const revs = await fetchCampaignRevisions(
          pendingAction.campaign.campaign_id,
        );
        setRevisionsByCampaign((prev) => ({
          ...prev,
          [pendingAction.campaign.campaign_id]: revs,
        }));
      } else if (pendingAction.kind === "redirect_allowlist") {
        await updateRedirectAllowlist({
          allowed_redirect_hosts: pendingAction.hosts,
          snapshot_confirmed: true,
          snapshot_ref: payload.snapshotRef,
        });
        setNotice("Updated tenant post-connect redirect allowlist.");
      } else if (pendingAction.kind === "ap_grant_hosts") {
        await updateAccessPoint(pendingAction.ap.ap_id, {
          row_version: pendingAction.ap.row_version,
          allowed_grant_hosts_json: pendingAction.hosts,
          snapshot_ref: payload.snapshotRef,
        });
        setNotice(
          `Updated Auth Grant allowlist for ${pendingAction.ap.ap_identifier}.`,
        );
      } else if (pendingAction.kind === "ap_ssid_map") {
        await updateAccessPoint(pendingAction.ap.ap_id, {
          row_version: pendingAction.ap.row_version,
          ssid_map: pendingAction.ssidMap,
          snapshot_ref: payload.snapshotRef,
        });
        setNotice(
          `Updated SSID bindings for ${pendingAction.ap.ap_identifier}.`,
        );
      }
      setPendingAction(null);
      await loadData();
    } catch (err) {
      if (isConflictError(err)) {
        if (pendingAction.kind === "redirect_revision") {
          setCampaignConflict({
            campaignId: pendingAction.campaign.campaign_id,
            message: err.message,
            correlationId: err.correlationId,
          });
          setPendingAction(null);
        } else if (
          pendingAction.kind === "ap_grant_hosts" ||
          pendingAction.kind === "ap_ssid_map"
        ) {
          setApConflict({
            apId: pendingAction.ap.ap_id,
            message: err.message,
            correlationId: err.correlationId,
          });
          setPendingAction(null);
        } else {
          setModalError(err.message);
        }
      } else {
        setModalError(formatErrorMessage(err, "Failed to apply change."));
      }
    } finally {
      setSubmitting(false);
    }
  }

  async function reloadApRow(apId: string) {
    try {
      const fresh = await fetchAccessPoint(apId);
      setGrantDrafts((prev) => ({
        ...prev,
        [apId]: fresh.allowed_grant_hosts_json.join("\n"),
      }));
      setSsidDrafts((prev) => ({
        ...prev,
        [apId]: Object.entries(fresh.ssid_map)
          .map(([k, v]) => `${k}=${v}`)
          .join("\n"),
      }));
      setApConflict(null);
      await loadData();
    } catch (err) {
      setError(formatErrorMessage(err, "Failed to reload latest AP version."));
    }
  }

  if (!canManage) {
    return (
      <PermissionDeniedPanel
        requiredPermission="campaign.manage"
        resourceLabel="Redirects & Allowlists"
      />
    );
  }

  return (
    <div className="mx-auto max-w-6xl space-y-6">
      <div className="flex flex-col gap-3 sm:flex-row sm:items-end sm:justify-between">
        <div>
          <h1 className="text-2xl font-semibold tracking-tight text-slate-900">
            Redirects &amp; Dual HTTPS Allowlists
          </h1>
          <p className="mt-1 text-sm text-slate-600">
            Publish immutable <code className="font-mono text-xs">campaign_revision</code>{" "}
            updates for <code className="font-mono text-xs">redirect_after_connect</code>{" "}
            and strictly separate Auth Grant hosts from Landing hosts (CP2-0 · INV-2).
          </p>
        </div>
        <button
          type="button"
          onClick={() => void loadData()}
          disabled={loading}
          className="rounded-lg border border-slate-300 bg-white px-3 py-2 text-xs font-medium text-slate-700 hover:bg-slate-50 disabled:opacity-60"
        >
          {loading ? "Refreshing..." : "Refresh"}
        </button>
      </div>

      {notice ? (
        <div
          role="status"
          className="rounded-lg border border-emerald-200 bg-emerald-50 px-4 py-3 text-xs text-emerald-900"
        >
          {notice}
        </div>
      ) : null}

      {error ? (
        <div
          role="alert"
          className="rounded-lg border border-rose-200 bg-rose-50 px-4 py-3 text-xs text-rose-900"
        >
          {error}
        </div>
      ) : null}

      {/* Card 1: Remote Post-Connect Redirect (Immutable Revision) */}
      <section
        aria-labelledby="redirects-heading"
        className="rounded-xl border border-slate-200 bg-white p-5 shadow-sm"
      >
        <div className="border-b border-slate-200 pb-3">
          <h2
            id="redirects-heading"
            className="text-base font-semibold text-slate-900"
          >
            1. Remote Post-Connect Redirect (Immutable Revisions)
          </h2>
          <p className="mt-0.5 text-xs text-slate-600">
            Each update clones the active <code className="font-mono">portal_flow_config</code>,
            replaces only <code className="font-mono">redirect_after_connect</code>, increments{" "}
            <code className="font-mono">revision_no</code>, and leaves previous revisions
            immutable. No banner/form/schedule editor is included in CP2-0.
          </p>
        </div>

        <div className="mt-4 space-y-4">
          {campaigns.length === 0 ? (
            <p className="text-xs text-slate-500">
              {loading ? "Loading campaigns..." : "No campaigns found for this tenant."}
            </p>
          ) : (
            campaigns.map((camp) => {
              const isExpanded = expandedCampaignId === camp.campaign_id;
              const revs = revisionsByCampaign[camp.campaign_id] ?? [];
              return (
                <div
                  key={camp.campaign_id}
                  className="rounded-lg border border-slate-200 bg-slate-50/70 p-4"
                >
                  <div className="flex flex-wrap items-start justify-between gap-2">
                    <div>
                      <div className="flex flex-wrap items-center gap-2">
                        <h3 className="text-sm font-semibold text-slate-900">
                          {camp.name}
                        </h3>
                        {camp.is_default ? (
                          <span className="rounded bg-slate-200 px-1.5 py-0.5 text-[10px] font-semibold uppercase text-slate-700">
                            Default
                          </span>
                        ) : null}
                        <span className="rounded border border-emerald-200 bg-emerald-50 px-1.5 py-0.5 font-mono text-[10px] font-semibold text-emerald-800">
                          {camp.status}
                        </span>
                        <span className="rounded border border-slate-200 bg-white px-1.5 py-0.5 font-mono text-[10px] text-slate-700">
                          rev {camp.active_revision_no ?? "N/A"} · v{camp.row_version}
                        </span>
                      </div>
                      <p className="mt-1 font-mono text-[11px] text-slate-500">
                        flow_type: {camp.flow_type ?? "N/A"} · updated:{" "}
                        {formatUtcTimestamp(camp.updated_at)}
                      </p>
                    </div>
                    <button
                      type="button"
                      onClick={() => void toggleRevisions(camp.campaign_id)}
                      className="rounded-md border border-slate-300 bg-white px-2.5 py-1 text-[11px] font-medium text-slate-700 hover:bg-slate-50"
                    >
                      {isExpanded ? "Hide History" : "Revision History"}
                    </button>
                  </div>

                  {campaignConflict?.campaignId === camp.campaign_id ? (
                    <div className="mt-3">
                      <ConflictAlertBanner
                        message={campaignConflict.message}
                        correlationId={campaignConflict.correlationId}
                        onReload={() => {
                          setCampaignConflict(null);
                          void loadData();
                        }}
                      />
                    </div>
                  ) : null}

                  <form
                    onSubmit={(e) => handleQueueRedirectUpdate(e, camp)}
                    className="mt-3 flex flex-col gap-2 sm:flex-row sm:items-end"
                  >
                    <label className="flex-1 text-xs">
                      <span className="font-medium text-slate-700">
                        redirect_after_connect (https:// landing allowlist only)
                      </span>
                      <input
                        type="url"
                        required
                        value={redirectDrafts[camp.campaign_id] ?? ""}
                        onChange={(e) =>
                          setRedirectDrafts((prev) => ({
                            ...prev,
                            [camp.campaign_id]: e.target.value,
                          }))
                        }
                        placeholder="https://example.com/demo-landing"
                        className="mt-1 w-full rounded-lg border border-slate-300 bg-white px-3 py-2 font-mono text-xs text-slate-900"
                      />
                    </label>
                    <button
                      type="submit"
                      className="shrink-0 rounded-lg bg-slate-900 px-3.5 py-2 text-xs font-semibold text-white hover:bg-slate-800"
                    >
                      Publish Revision
                    </button>
                  </form>

                  {isExpanded ? (
                    <div className="mt-3 overflow-x-auto rounded-lg border border-slate-200 bg-white">
                      <table className="min-w-full divide-y divide-slate-200 text-left text-[11px]">
                        <thead className="bg-slate-50 font-semibold uppercase tracking-wide text-slate-600">
                          <tr>
                            <th className="px-3 py-2">Rev</th>
                            <th className="px-3 py-2">Status</th>
                            <th className="px-3 py-2">redirect_after_connect</th>
                            <th className="px-3 py-2">Activated (UTC)</th>
                          </tr>
                        </thead>
                        <tbody className="divide-y divide-slate-100">
                          {revs.map((rev) => (
                            <tr key={rev.revision_id}>
                              <td className="px-3 py-2 font-mono font-semibold text-slate-900">
                                v{rev.revision_no}
                                {rev.revision_id === camp.active_revision_id ? (
                                  <span className="ml-1.5 rounded bg-emerald-100 px-1 py-0.5 text-[9px] uppercase text-emerald-800">
                                    Active
                                  </span>
                                ) : null}
                              </td>
                              <td className="px-3 py-2 font-mono text-slate-600">
                                {rev.status}
                              </td>
                              <td className="px-3 py-2 font-mono text-slate-800">
                                {rev.redirect_after_connect ?? "N/A"}
                              </td>
                              <td className="px-3 py-2 font-mono text-slate-500">
                                {formatUtcTimestamp(rev.activated_at)}
                              </td>
                            </tr>
                          ))}
                        </tbody>
                      </table>
                    </div>
                  ) : null}
                </div>
              );
            })
          )}
        </div>
      </section>

      {/* Card 2: Dual HTTPS Allowlists (Strictly Disjoint) */}
      <div className="grid gap-5 lg:grid-cols-2">
        <section
          aria-labelledby="redirect-allowlist-heading"
          className="rounded-xl border border-slate-200 bg-white p-5 shadow-sm"
        >
          <div className="border-b border-slate-200 pb-3">
            <span className="inline-flex rounded bg-sky-50 px-2 py-0.5 text-[10px] font-semibold uppercase tracking-wide text-sky-800">
              Allowlist A · Landing Hosts Only
            </span>
            <h2
              id="redirect-allowlist-heading"
              className="mt-1.5 text-base font-semibold text-slate-900"
            >
              allowed_redirect_hosts
            </h2>
            <p className="mt-0.5 text-xs text-slate-600">
              Source:{" "}
              <code className="font-mono">
                {allowlists?.redirect_allowlist.source ?? "N/A"}
              </code>{" "}
              · Auth Grant domains are strictly forbidden here.
            </p>
          </div>
          <form onSubmit={handleQueueRedirectAllowlist} className="mt-4 space-y-3">
            <label className="block text-xs">
              <span className="font-medium text-slate-700">
                Bare lowercase HTTPS FQDNs (one per line)
              </span>
              <textarea
                rows={4}
                value={redirectHostsText}
                onChange={(e) => setRedirectHostsText(e.target.value)}
                placeholder="example.com"
                className="mt-1 w-full rounded-lg border border-slate-300 px-3 py-2 font-mono text-xs text-slate-900"
              />
            </label>
            <button
              type="submit"
              className="rounded-lg bg-slate-900 px-3.5 py-2 text-xs font-semibold text-white hover:bg-slate-800"
            >
              Save Landing Allowlist
            </button>
          </form>
        </section>

        <section
          aria-labelledby="grant-allowlist-heading"
          className="rounded-xl border border-slate-200 bg-white p-5 shadow-sm"
        >
          <div className="border-b border-slate-200 pb-3">
            <span className="inline-flex rounded bg-amber-50 px-2 py-0.5 text-[10px] font-semibold uppercase tracking-wide text-amber-800">
              Allowlist B · Auth Grant Hosts Only
            </span>
            <h2
              id="grant-allowlist-heading"
              className="mt-1.5 text-base font-semibold text-slate-900"
            >
              allowed_grant_hosts_json (Per AP)
            </h2>
            <p className="mt-0.5 text-xs text-slate-600">
              Marketing/landing domains are strictly rejected by the server (INV-2).
            </p>
          </div>

          <div className="mt-4 space-y-4">
            {(allowlists?.grant_allowlists ?? []).length === 0 ? (
              <p className="text-xs text-slate-500">
                {loading ? "Loading AP allowlists..." : "No active APs in scope."}
              </p>
            ) : (
              (allowlists?.grant_allowlists ?? []).map((ap) => (
                <div
                  key={ap.ap_id}
                  className="rounded-lg border border-slate-200 bg-slate-50 p-3"
                >
                  <div className="flex items-center justify-between text-xs">
                    <span className="font-mono font-semibold text-slate-900">
                      {ap.ap_identifier}
                    </span>
                    <span className="font-mono text-[11px] text-slate-500">
                      v{ap.row_version}
                    </span>
                  </div>
                  {apConflict?.apId === ap.ap_id ? (
                    <div className="mt-2">
                      <ConflictAlertBanner
                        message={apConflict.message}
                        correlationId={apConflict.correlationId}
                        onReload={() => void reloadApRow(ap.ap_id)}
                      />
                    </div>
                  ) : null}
                  <form
                    onSubmit={(e) => handleQueueGrantHosts(e, ap)}
                    className="mt-2 space-y-2"
                  >
                    <textarea
                      rows={2}
                      disabled={!canManageNms}
                      value={grantDrafts[ap.ap_id] ?? ""}
                      onChange={(e) =>
                        setGrantDrafts((prev) => ({
                          ...prev,
                          [ap.ap_id]: e.target.value,
                        }))
                      }
                      className="w-full rounded-lg border border-slate-300 bg-white px-2.5 py-1.5 font-mono text-xs text-slate-900 disabled:bg-slate-100"
                    />
                    {canManageNms ? (
                      <button
                        type="submit"
                        className="rounded-md border border-slate-300 bg-white px-2.5 py-1 text-[11px] font-medium text-slate-800 hover:bg-slate-100"
                      >
                        Update Grant Hosts
                      </button>
                    ) : (
                      <span className="text-[11px] text-slate-500">
                        Requires nms.manage to edit AP grant hosts
                      </span>
                    )}
                  </form>
                </div>
              ))
            )}
          </div>
        </section>
      </div>

      {/* Card 3: SSID <-> Campaign Binding */}
      <section
        aria-labelledby="ssid-binding-heading"
        className="rounded-xl border border-slate-200 bg-white p-5 shadow-sm"
      >
        <div className="border-b border-slate-200 pb-3">
          <h2
            id="ssid-binding-heading"
            className="text-base font-semibold text-slate-900"
          >
            3. SSID &harr; Campaign Binding (Existing APs)
          </h2>
          <p className="mt-0.5 text-xs text-slate-600">
            One <code className="font-mono">SSID=binding</code> entry per line.
            Duplicate SSID keys are rejected before submission.
          </p>
        </div>

        <div className="mt-4 grid gap-4 md:grid-cols-2">
          {(allowlists?.grant_allowlists ?? []).map((ap) => (
            <form
              key={`ssid-${ap.ap_id}`}
              onSubmit={(e) => handleQueueSsidMap(e, ap)}
              className="rounded-lg border border-slate-200 bg-slate-50 p-3 space-y-2"
            >
              <div className="flex items-center justify-between text-xs">
                <span className="font-mono font-semibold text-slate-900">
                  {ap.ap_identifier}
                </span>
                <span className="font-mono text-[11px] text-slate-500">
                  v{ap.row_version}
                </span>
              </div>
              <textarea
                rows={3}
                disabled={!canManageNms}
                value={ssidDrafts[ap.ap_id] ?? ""}
                onChange={(e) =>
                  setSsidDrafts((prev) => ({
                    ...prev,
                    [ap.ap_id]: e.target.value,
                  }))
                }
                placeholder="#CTIN-Lab-DemoBasic=basic"
                className="w-full rounded-lg border border-slate-300 bg-white px-2.5 py-1.5 font-mono text-xs text-slate-900 disabled:bg-slate-100"
              />
              {canManageNms ? (
                <button
                  type="submit"
                  className="rounded-md border border-slate-300 bg-white px-2.5 py-1 text-[11px] font-medium text-slate-800 hover:bg-slate-100"
                >
                  Save SSID Map
                </button>
              ) : null}
            </form>
          ))}
        </div>
      </section>

      <SnapshotConfirmModal
        open={pendingAction !== null}
        title="Confirm Sensitive Redirect / Allowlist Change"
        description="Verify Pre-Change Snapshot S1 (AP Cloud Portal) and/or S4 (PostgreSQL) before committing this security-sensitive configuration update."
        changeSummary={pendingAction?.summary ?? []}
        submitting={submitting}
        error={modalError}
        onCancel={() => {
          setPendingAction(null);
          setModalError(null);
        }}
        onConfirm={(p) => void executeConfirmedAction(p)}
      />
    </div>
  );
}
