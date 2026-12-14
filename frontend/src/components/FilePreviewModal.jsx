import { useEffect, useState } from "react";
import { AlertCircle, Download, X } from "lucide-react";
import { filesApi } from "../api/client";

export default function FilePreviewModal({
  file,
  onClose,
  fetchBlob = filesApi.fetchContentBlob,
}) {
  const [objectUrl, setObjectUrl] = useState("");
  const [loading, setLoading] = useState(false);
  const [error, setError] = useState("");
  const [downloading, setDownloading] = useState(false);

  const displayName = file?.original_filename || file?.filename || "document";
  const fileType = (file?.file_type || "pdf").toLowerCase();

  useEffect(() => {
    if (!file) {
      setObjectUrl("");
      setError("");
      return;
    }

    let active = true;
    let createdUrl = "";

    setLoading(true);
    setError("");
    setObjectUrl("");

    fetchBlob(file.id, { download: false })
      .then((blob) => {
        if (!active) return;
        createdUrl = URL.createObjectURL(blob);
        setObjectUrl(createdUrl);
      })
      .catch((err) => {
        if (active) setError(err.message || "Unable to load file preview.");
      })
      .finally(() => {
        if (active) setLoading(false);
      });

    return () => {
      active = false;
      if (createdUrl) {
        URL.revokeObjectURL(createdUrl);
      }
    };
  }, [file, fetchBlob]);

  if (!file) return null;

  const handleDownload = async () => {
    setDownloading(true);
    try {
      const blob = await fetchBlob(file.id, { download: true });
      const url = URL.createObjectURL(blob);
      const link = document.createElement("a");
      link.href = url;
      link.download = displayName;
      document.body.appendChild(link);
      link.click();
      link.remove();
      URL.revokeObjectURL(url);
    } catch (err) {
      setError(err.message || "Unable to download file.");
    } finally {
      setDownloading(false);
    }
  };

  const isPdf = fileType === "pdf";

  return (
    <div
      className="fixed inset-0 z-50 flex items-center justify-center p-4 bg-slate-900/60"
      role="dialog"
      aria-modal="true"
      aria-labelledby="preview-modal-title"
    >
      <div className="w-full max-w-4xl bg-white rounded-2xl border border-slate-200 shadow-xl flex flex-col max-h-[90vh]">
        <div className="px-5 py-4 border-b border-slate-200 flex items-center justify-between gap-4">
          <div className="min-w-0">
            <h2
              id="preview-modal-title"
              className="text-base font-semibold text-slate-900 truncate"
            >
              {displayName}
            </h2>
            <p className="text-xs text-slate-500">
              {fileType.toUpperCase()} &middot; Private Storage Preview
            </p>
          </div>
          <div className="flex items-center gap-2 shrink-0">
            <button
              type="button"
              onClick={handleDownload}
              disabled={downloading}
              className="inline-flex items-center gap-1.5 rounded-xl border border-slate-200 bg-white px-3 py-1.5 text-xs font-medium text-slate-700 hover:bg-slate-50 cursor-pointer disabled:opacity-60"
            >
              <Download className="w-4 h-4" />
              <span>{downloading ? "Downloading..." : "Download"}</span>
            </button>
            <button
              type="button"
              onClick={onClose}
              className="p-1.5 rounded-lg text-slate-400 hover:text-slate-600 hover:bg-slate-100 cursor-pointer"
              aria-label="Close preview"
            >
              <X className="w-5 h-5" />
            </button>
          </div>
        </div>

        <div className="flex-1 overflow-auto p-4 bg-slate-100 flex items-center justify-center min-h-[360px]">
          {loading ? (
            <div className="flex flex-col items-center gap-2">
              <div className="h-8 w-8 rounded-full border-2 border-indigo-600 border-t-transparent animate-spin" />
              <p className="text-sm text-slate-500">Loading private preview...</p>
            </div>
          ) : error ? (
            <div className="flex items-start gap-2.5 rounded-xl bg-rose-50 border border-rose-200 p-4 text-sm text-rose-800 max-w-md">
              <AlertCircle className="w-4 h-4 mt-0.5 shrink-0" />
              <span>{error}</span>
            </div>
          ) : objectUrl ? (
            isPdf ? (
              <iframe
                src={objectUrl}
                title={displayName}
                className="w-full h-[70vh] rounded-xl border border-slate-200 bg-white"
              />
            ) : (
              <img
                src={objectUrl}
                alt={displayName}
                className="max-h-[70vh] max-w-full rounded-xl shadow-sm object-contain bg-white"
              />
            )
          ) : null}
        </div>
      </div>
    </div>
  );
}
