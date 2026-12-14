import { useCallback, useEffect, useState } from "react";
import { Link } from "react-router-dom";
import {
  AlertCircle,
  Download,
  ExternalLink,
  Eye,
  FileText,
  FolderKanban,
  Image as ImageIcon,
  Share2,
} from "lucide-react";
import { filesApi, pdfsApi, sharesApi } from "../api/client";
import FilePreviewModal from "../components/FilePreviewModal";

const TYPE_META = {
  subject: {
    label: "Subject",
    badgeClass: "bg-indigo-50 text-indigo-700 border-indigo-200",
  },
  pdf: {
    label: "Generated PDF",
    badgeClass: "bg-emerald-50 text-emerald-700 border-emerald-200",
  },
  file: {
    label: "Uploaded Note",
    badgeClass: "bg-sky-50 text-sky-700 border-sky-200",
  },
};

function formatDate(iso) {
  if (!iso) return "";
  return new Date(iso).toLocaleDateString(undefined, {
    month: "short",
    day: "numeric",
    year: "numeric",
  });
}

function formatFileSize(bytes) {
  if (!bytes) return "";
  if (bytes < 1024) return `${bytes} B`;
  if (bytes < 1024 * 1024) return `${(bytes / 1024).toFixed(1)} KB`;
  return `${(bytes / (1024 * 1024)).toFixed(1)} MB`;
}

export default function SharedWithMePage() {
  const [items, setItems] = useState([]);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState("");
  const [filter, setFilter] = useState("all");
  const [previewTarget, setPreviewTarget] = useState(null);

  const loadShares = useCallback(async () => {
    setError("");
    try {
      const data = await sharesApi.listReceived();
      setItems(data);
    } catch (err) {
      setError(err.message || "Unable to load shared resources.");
    } finally {
      setLoading(false);
    }
  }, []);

  useEffect(() => {
    loadShares();
  }, [loadShares]);

  const handleDownload = async (item) => {
    setError("");
    const fetchFn =
      item.resource_type === "pdf"
        ? pdfsApi.fetchContentBlob
        : filesApi.fetchContentBlob;
    try {
      const blob = await fetchFn(item.resource_id, { download: true });
      const url = URL.createObjectURL(blob);
      const link = document.createElement("a");
      link.href = url;
      link.download = item.resource_name;
      document.body.appendChild(link);
      link.click();
      link.remove();
      URL.revokeObjectURL(url);
    } catch (err) {
      setError(
        err.message || "Access may have been revoked or the resource is unavailable."
      );
      loadShares();
    }
  };

  const filteredItems =
    filter === "all"
      ? items
      : items.filter((item) => item.resource_type === filter);

  const counts = {
    all: items.length,
    subject: items.filter((i) => i.resource_type === "subject").length,
    pdf: items.filter((i) => i.resource_type === "pdf").length,
    file: items.filter((i) => i.resource_type === "file").length,
  };

  return (
    <div className="space-y-6">
      <div>
        <h1 className="text-2xl font-semibold text-slate-900">
          Shared With Me
        </h1>
        <p className="text-sm text-slate-500 mt-1">
          Subjects, consolidated PDFs, and individual notes shared with your
          account (read-only).
        </p>
      </div>

      {error && (
        <div
          role="alert"
          className="flex items-start gap-2.5 rounded-xl bg-rose-50 border border-rose-200 p-3.5 text-sm text-rose-800"
        >
          <AlertCircle className="w-4 h-4 mt-0.5 shrink-0" />
          <span>{error}</span>
        </div>
      )}

      {/* Filter Tabs */}
      <div className="inline-flex flex-wrap rounded-xl border border-slate-200 bg-white p-1 gap-1">
        {[
          { key: "all", label: `All (${counts.all})` },
          { key: "subject", label: `Subjects (${counts.subject})` },
          { key: "pdf", label: `Generated PDFs (${counts.pdf})` },
          { key: "file", label: `Uploaded Files (${counts.file})` },
        ].map((tab) => (
          <button
            key={tab.key}
            type="button"
            onClick={() => setFilter(tab.key)}
            className={`px-3 py-1.5 rounded-lg text-xs font-medium transition-colors cursor-pointer ${
              filter === tab.key
                ? "bg-indigo-50 text-indigo-700"
                : "text-slate-600 hover:text-slate-900"
            }`}
          >
            {tab.label}
          </button>
        ))}
      </div>

      {loading ? (
        <div className="space-y-3">
          {[1, 2].map((n) => (
            <div
              key={n}
              className="h-24 rounded-2xl bg-white border border-slate-200 animate-pulse"
            />
          ))}
        </div>
      ) : filteredItems.length === 0 ? (
        <div className="bg-white rounded-2xl border border-dashed border-slate-300 p-10 text-center space-y-2">
          <div className="mx-auto h-11 w-11 rounded-2xl bg-slate-100 text-slate-500 flex items-center justify-center">
            <Share2 className="w-5 h-5" />
          </div>
          <h2 className="text-base font-semibold text-slate-900">
            {filter === "all"
              ? "Nothing shared with you yet"
              : "No shared items in this category"}
          </h2>
          <p className="text-sm text-slate-500 max-w-md mx-auto">
            When another registered user shares a subject, consolidated PDF, or
            uploaded note with your email, it will appear here.
          </p>
        </div>
      ) : (
        <div className="space-y-3">
          {filteredItems.map((item) => {
            const meta = TYPE_META[item.resource_type] || TYPE_META.file;
            const Icon =
              item.resource_type === "subject"
                ? FolderKanban
                : item.resource_type === "pdf" || item.file_type === "pdf"
                ? FileText
                : ImageIcon;

            return (
              <div
                key={item.share_id}
                className="bg-white rounded-2xl border border-slate-200 shadow-xs p-5 flex flex-col sm:flex-row sm:items-center sm:justify-between gap-4"
              >
                <div className="flex items-start gap-3 min-w-0">
                  <div className="h-10 w-10 rounded-xl bg-slate-50 border border-slate-100 text-indigo-600 flex items-center justify-center shrink-0">
                    <Icon className="w-5 h-5" />
                  </div>
                  <div className="min-w-0 space-y-1">
                    <div className="flex items-center gap-2 flex-wrap">
                      <p className="text-base font-semibold text-slate-900 truncate">
                        {item.resource_name}
                      </p>
                      <span
                        className={`text-[11px] font-medium border px-2 py-0.5 rounded-full ${meta.badgeClass}`}
                      >
                        {meta.label}
                      </span>
                    </div>

                    <p className="text-xs text-slate-600">
                      Shared by{" "}
                      <span className="font-medium text-slate-800">
                        {item.owner_name}
                      </span>{" "}
                      ({item.owner_email}) &middot; Subject:{" "}
                      <span className="font-medium">{item.subject_name}</span>
                    </p>

                    <p className="text-xs text-slate-400">
                      Shared on {formatDate(item.shared_at)}
                      {item.resource_type === "subject" &&
                        item.file_count !== null && (
                          <>
                            {" "}
                            &middot; {item.file_count}{" "}
                            {item.file_count === 1 ? "file" : "files"}
                            {item.has_ready_pdf ? " · Consolidated PDF ready" : ""}
                          </>
                        )}
                      {item.resource_type === "pdf" &&
                        item.page_count !== null && (
                          <>
                            {" "}
                            &middot; {item.page_count}{" "}
                            {item.page_count === 1 ? "page" : "pages"}
                          </>
                        )}
                      {item.file_size_bytes ? (
                        <> &middot; {formatFileSize(item.file_size_bytes)}</>
                      ) : null}
                    </p>
                  </div>
                </div>

                <div className="flex items-center gap-2 shrink-0">
                  {item.resource_type === "subject" ? (
                    <Link
                      to={`/subjects/${item.subject_id}`}
                      className="inline-flex items-center gap-1.5 rounded-xl bg-indigo-600 text-white px-3.5 py-2 text-xs font-medium hover:bg-indigo-700"
                    >
                      <ExternalLink className="w-3.5 h-3.5" />
                      <span>Open Subject</span>
                    </Link>
                  ) : (
                    <>
                      <button
                        type="button"
                        onClick={() => setPreviewTarget(item)}
                        className="inline-flex items-center gap-1.5 rounded-xl border border-slate-200 bg-white px-3 py-2 text-xs font-medium text-slate-700 hover:bg-slate-50 cursor-pointer"
                      >
                        <Eye className="w-3.5 h-3.5" />
                        <span>Preview</span>
                      </button>
                      <button
                        type="button"
                        onClick={() => handleDownload(item)}
                        className="inline-flex items-center gap-1.5 rounded-xl bg-slate-900 text-white px-3 py-2 text-xs font-medium hover:bg-slate-800 cursor-pointer"
                      >
                        <Download className="w-3.5 h-3.5" />
                        <span>Download</span>
                      </button>
                    </>
                  )}
                </div>
              </div>
            );
          })}
        </div>
      )}

      <FilePreviewModal
        file={
          previewTarget
            ? {
                id: previewTarget.resource_id,
                original_filename: previewTarget.resource_name,
                file_type:
                  previewTarget.resource_type === "pdf"
                    ? "pdf"
                    : previewTarget.file_type || "pdf",
              }
            : null
        }
        fetchBlob={
          previewTarget?.resource_type === "pdf"
            ? pdfsApi.fetchContentBlob
            : filesApi.fetchContentBlob
        }
        onClose={() => setPreviewTarget(null)}
      />
    </div>
  );
}
