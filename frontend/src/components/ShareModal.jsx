import { useCallback, useEffect, useState } from "react";
import {
  AlertCircle,
  CheckCircle2,
  Search,
  Share2,
  Trash2,
  UserCheck,
  X,
} from "lucide-react";
import { sharesApi, usersApi } from "../api/client";

const RESOURCE_LABELS = {
  subject: "Complete Subject (includes notes & PDF)",
  pdf: "Generated Consolidated PDF",
  file: "Uploaded Note File",
};

export default function ShareModal({
  isOpen,
  resourceType,
  resourceId,
  resourceName,
  onClose,
}) {
  const [query, setQuery] = useState("");
  const [candidates, setCandidates] = useState([]);
  const [searching, setSearching] = useState(false);

  const [selectedRecipient, setSelectedRecipient] = useState(null);
  const [sharing, setSharing] = useState(false);

  const [activeShares, setActiveShares] = useState([]);
  const [loadingShares, setLoadingShares] = useState(false);
  const [revokingId, setRevokingId] = useState("");

  const [error, setError] = useState("");
  const [success, setSuccess] = useState("");

  const loadActiveShares = useCallback(async () => {
    if (!isOpen || !resourceType || !resourceId) return;
    setLoadingShares(true);
    try {
      const list = await sharesApi.listSent({ resourceType, resourceId });
      setActiveShares(list);
    } catch (err) {
      setError(err.message || "Unable to load sharing permissions.");
    } finally {
      setLoadingShares(false);
    }
  }, [isOpen, resourceType, resourceId]);

  useEffect(() => {
    if (isOpen) {
      setQuery("");
      setCandidates([]);
      setSelectedRecipient(null);
      setError("");
      setSuccess("");
      loadActiveShares();
    }
  }, [isOpen, loadActiveShares]);

  useEffect(() => {
    if (!isOpen) return;
    const trimmed = query.trim();
    if (trimmed.length < 3) {
      setCandidates([]);
      return;
    }

    let active = true;
    const timer = setTimeout(async () => {
      setSearching(true);
      try {
        const results = await usersApi.searchByEmail(trimmed);
        if (active) setCandidates(results);
      } catch {
        if (active) setCandidates([]);
      } finally {
        if (active) setSearching(false);
      }
    }, 200);

    return () => {
      active = false;
      clearTimeout(timer);
    };
  }, [isOpen, query]);

  if (!isOpen) return null;

  const handleConfirmShare = async () => {
    const targetEmail = selectedRecipient?.email || query.trim();
    if (!targetEmail) {
      setError("Please search for and select a registered user email.");
      return;
    }

    setError("");
    setSuccess("");
    setSharing(true);
    try {
      const created = await sharesApi.create({
        recipient_email: targetEmail,
        resource_type: resourceType,
        resource_id: resourceId,
      });
      setSuccess(
        `Shared "${resourceName}" with ${created.recipient_name} (${created.recipient_email}).`
      );
      setSelectedRecipient(null);
      setQuery("");
      setCandidates([]);
      await loadActiveShares();
    } catch (err) {
      setError(err.message || "Unable to share resource.");
    } finally {
      setSharing(false);
    }
  };

  const handleRevoke = async (share) => {
    setError("");
    setSuccess("");
    setRevokingId(share.id);
    try {
      await sharesApi.revoke(share.id);
      setSuccess(
        `Revoked access for ${share.recipient_name} (${share.recipient_email}).`
      );
      await loadActiveShares();
    } catch (err) {
      setError(err.message || "Unable to revoke sharing permission.");
    } finally {
      setRevokingId("");
    }
  };

  const canUseDirectEmail =
    !selectedRecipient &&
    query.trim().includes("@") &&
    query.trim().length >= 5;

  return (
    <div
      className="fixed inset-0 z-50 flex items-center justify-center p-4 bg-slate-900/50"
      role="dialog"
      aria-modal="true"
      aria-labelledby="share-modal-title"
    >
      <div className="w-full max-w-lg bg-white rounded-2xl border border-slate-200 shadow-xl p-6 space-y-5 max-h-[90vh] overflow-y-auto">
        <div className="flex items-start justify-between gap-3">
          <div className="flex items-center gap-2.5 min-w-0">
            <div className="h-9 w-9 rounded-xl bg-indigo-50 text-indigo-600 flex items-center justify-center shrink-0">
              <Share2 className="w-4 h-4" />
            </div>
            <div className="min-w-0">
              <h2
                id="share-modal-title"
                className="text-base font-semibold text-slate-900 truncate"
              >
                Share &ldquo;{resourceName}&rdquo;
              </h2>
              <p className="text-xs text-slate-500">
                {RESOURCE_LABELS[resourceType] || resourceType}
              </p>
            </div>
          </div>
          <button
            type="button"
            onClick={onClose}
            className="p-1.5 rounded-lg text-slate-400 hover:text-slate-600 hover:bg-slate-100 cursor-pointer"
            aria-label="Close share modal"
          >
            <X className="w-5 h-5" />
          </button>
        </div>

        {error && (
          <div
            role="alert"
            className="flex items-start gap-2 rounded-xl bg-rose-50 border border-rose-200 p-3 text-xs text-rose-800"
          >
            <AlertCircle className="w-4 h-4 mt-0.5 shrink-0" />
            <span>{error}</span>
          </div>
        )}

        {success && (
          <div className="flex items-start gap-2 rounded-xl bg-emerald-50 border border-emerald-200 p-3 text-xs text-emerald-800">
            <CheckCircle2 className="w-4 h-4 mt-0.5 shrink-0" />
            <span>{success}</span>
          </div>
        )}

        {/* Step 1: Search user OR Step 2: Confirm recipient */}
        {!selectedRecipient ? (
          <div className="space-y-3">
            <div>
              <label
                htmlFor="share-user-search"
                className="block text-sm font-medium text-slate-700 mb-1.5"
              >
                Find registered user by email
              </label>
              <div className="relative">
                <Search className="w-4 h-4 text-slate-400 absolute left-3.5 top-1/2 -translate-y-1/2" />
                <input
                  id="share-user-search"
                  type="email"
                  value={query}
                  onChange={(e) => setQuery(e.target.value)}
                  placeholder="Type at least 3 characters of their email..."
                  className="w-full rounded-xl border border-slate-300 pl-10 pr-3.5 py-2.5 text-sm text-slate-900 placeholder:text-slate-400 focus:outline-none focus:ring-2 focus:ring-indigo-500 focus:border-indigo-500"
                />
              </div>
            </div>

            {searching && (
              <p className="text-xs text-slate-500">Searching registered users...</p>
            )}

            {!searching && query.trim().length >= 3 && candidates.length > 0 && (
              <ul className="divide-y divide-slate-100 rounded-xl border border-slate-200 bg-slate-50 max-h-44 overflow-y-auto">
                {candidates.map((candidate) => (
                  <li key={candidate.id}>
                    <button
                      type="button"
                      onClick={() => {
                        setSelectedRecipient(candidate);
                        setError("");
                      }}
                      className="w-full px-3.5 py-2.5 text-left hover:bg-indigo-50 flex items-center justify-between gap-2 cursor-pointer"
                    >
                      <div className="min-w-0">
                        <p className="text-sm font-medium text-slate-900 truncate">
                          {candidate.full_name}
                        </p>
                        <p className="text-xs text-slate-500 truncate">
                          {candidate.email}
                        </p>
                      </div>
                      <span className="text-xs font-medium text-indigo-600 shrink-0">
                        Select
                      </span>
                    </button>
                  </li>
                ))}
              </ul>
            )}

            {!searching && query.trim().length >= 3 && candidates.length === 0 && (
              <div className="rounded-xl bg-slate-50 border border-slate-200 p-3 text-xs text-slate-600 flex items-center justify-between gap-2">
                <span>No matching user found in search results.</span>
                {canUseDirectEmail && (
                  <button
                    type="button"
                    onClick={() =>
                      setSelectedRecipient({
                        full_name: query.trim(),
                        email: query.trim(),
                      })
                    }
                    className="font-medium text-indigo-600 hover:underline shrink-0 cursor-pointer"
                  >
                    Try email anyway
                  </button>
                )}
              </div>
            )}
          </div>
        ) : (
          <div className="rounded-xl bg-indigo-50 border border-indigo-200 p-4 space-y-3">
            <div className="flex items-start gap-2.5">
              <UserCheck className="w-4 h-4 text-indigo-600 mt-0.5 shrink-0" />
              <div className="text-xs text-indigo-900 space-y-1">
                <p className="font-semibold text-sm">Confirm Sharing</p>
                <p>
                  Grant read-only access to{" "}
                  <span className="font-semibold">{resourceName}</span> for{" "}
                  <span className="font-semibold">
                    {selectedRecipient.full_name}
                  </span>{" "}
                  ({selectedRecipient.email})?
                </p>
              </div>
            </div>
            <div className="flex items-center justify-end gap-2">
              <button
                type="button"
                onClick={() => setSelectedRecipient(null)}
                disabled={sharing}
                className="rounded-lg border border-indigo-200 bg-white px-3 py-1.5 text-xs font-medium text-slate-700 hover:bg-slate-50 cursor-pointer"
              >
                Change
              </button>
              <button
                type="button"
                onClick={handleConfirmShare}
                disabled={sharing}
                className="rounded-lg bg-indigo-600 text-white px-3.5 py-1.5 text-xs font-medium hover:bg-indigo-700 disabled:opacity-60 cursor-pointer"
              >
                {sharing ? "Sharing..." : "Confirm & Share"}
              </button>
            </div>
          </div>
        )}

        {/* Active Shares Management */}
        <div className="space-y-2.5 pt-2 border-t border-slate-100">
          <h3 className="text-xs font-semibold uppercase tracking-wider text-slate-500">
            Active Access ({activeShares.length})
          </h3>

          {loadingShares ? (
            <div className="h-14 rounded-xl bg-slate-100 animate-pulse" />
          ) : activeShares.length === 0 ? (
            <p className="text-xs text-slate-500">
              Private — only you currently have access to this resource.
            </p>
          ) : (
            <ul className="divide-y divide-slate-100 rounded-xl border border-slate-200">
              {activeShares.map((share) => (
                <li
                  key={share.id}
                  className="px-3.5 py-2.5 flex items-center justify-between gap-3"
                >
                  <div className="min-w-0">
                    <p className="text-sm font-medium text-slate-900 truncate">
                      {share.recipient_name}
                    </p>
                    <p className="text-xs text-slate-500 truncate">
                      {share.recipient_email}
                    </p>
                  </div>
                  <button
                    type="button"
                    onClick={() => handleRevoke(share)}
                    disabled={revokingId === share.id}
                    className="inline-flex items-center gap-1 rounded-lg border border-rose-200 bg-rose-50 px-2.5 py-1.5 text-xs font-medium text-rose-700 hover:bg-rose-100 disabled:opacity-60 cursor-pointer shrink-0"
                  >
                    <Trash2 className="w-3.5 h-3.5" />
                    <span>
                      {revokingId === share.id ? "Revoking..." : "Revoke"}
                    </span>
                  </button>
                </li>
              ))}
            </ul>
          )}
        </div>
      </div>
    </div>
  );
}
