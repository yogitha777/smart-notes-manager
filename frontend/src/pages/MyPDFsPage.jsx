import { useCallback, useEffect, useState } from "react";
import { Link } from "react-router-dom";
import {
  AlertCircle,
  CheckCircle2,
  Download,
  Eye,
  FileText,
  FolderKanban,
  RefreshCw,
  Share2,
  UploadCloud,
} from "lucide-react";
import { pdfsApi, subjectsApi } from "../api/client";
import FilePreviewModal from "../components/FilePreviewModal";
import ShareModal from "../components/ShareModal";

function formatDateTime(iso) {
  if (!iso) return "Never";
  return new Date(iso).toLocaleString(undefined, {
    dateStyle: "medium",
    timeStyle: "short",
  });
}

function formatFileSize(bytes) {
  if (!bytes) return "0 B";
  if (bytes < 1024) return `${bytes} B`;
  if (bytes < 1024 * 1024) return `${(bytes / 1024).toFixed(1)} KB`;
  return `${(bytes / (1024 * 1024)).toFixed(1)} MB`;
}

export default function MyPDFsPage() {
  const [pdfs, setPdfs] = useState([]);
  const [subjects, setSubjects] = useState([]);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState("");
  const [toast, setToast] = useState("");
  const [busySubjectId, setBusySubjectId] = useState("");
  const [previewPdf, setPreviewPdf] = useState(null);
  const [sharingPdf, setSharingPdf] = useState(null);

  const loadData = useCallback(async () => {
    setError("");
    try {
      const [pdfList, subjectList] = await Promise.all([
        pdfsApi.list(),
        subjectsApi.list({ sort: "recent" }),
      ]);
      setPdfs(pdfList);
      setSubjects(subjectList);
    } catch (err) {
      setError(err.message || "Unable to load generated PDFs.");
    } finally {
      setLoading(false);
    }
  }, []);

  useEffect(() => {
    loadData();
  }, [loadData]);

  const handleGenerate = async (subjectId) => {
    setError("");
    setToast("");
    setBusySubjectId(subjectId);
    try {
      const result = await pdfsApi.generateForSubject(subjectId);
      const dupText =
        result.skipped_duplicates > 0
          ? ` (${result.skipped_duplicates} duplicate${
              result.skipped_duplicates === 1 ? "" : "s"
            } skipped)`
          : "";
      setToast(
        `Updated ${result.filename} (${result.page_count} page${
          result.page_count === 1 ? "" : "s"
        })${dupText}.`
      );
      await loadData();
    } catch (err) {
      setError(err.message || "PDF generation failed.");
    } finally {
      setBusySubjectId("");
    }
  };

  const handleDownload = async (pdf) => {
    try {
      const blob = await pdfsApi.fetchContentBlob(pdf.id, { download: true });
      const url = URL.createObjectURL(blob);
      const link = document.createElement("a");
      link.href = url;
      link.download = pdf.filename;
      document.body.appendChild(link);
      link.click();
      link.remove();
      URL.revokeObjectURL(url);
    } catch (err) {
      setError(err.message || "Unable to download PDF.");
    }
  };

  const pdfSubjectIds = new Set(
    pdfs.filter((p) => p.status === "ready").map((p) => p.subject_id)
  );
  const subjectsWithoutPdf = subjects.filter((s) => !pdfSubjectIds.has(s.id));

  return (
    <div className="space-y-6">
      <div>
        <h1 className="text-2xl font-semibold text-slate-900">My PDFs</h1>
        <p className="text-sm text-slate-500 mt-1">
          Generate, update, preview, and download consolidated subject-wise study
          PDFs.
        </p>
      </div>

      {toast && (
        <div className="flex items-center justify-between gap-3 rounded-xl bg-emerald-50 border border-emerald-200 px-4 py-3 text-sm text-emerald-800">
          <div className="flex items-center gap-2">
            <CheckCircle2 className="w-4 h-4 shrink-0" />
            <span>{toast}</span>
          </div>
          <button
            type="button"
            onClick={() => setToast("")}
            className="text-xs font-medium text-emerald-700 hover:underline"
          >
            Dismiss
          </button>
        </div>
      )}

      {error && (
        <div
          role="alert"
          className="flex items-start gap-2.5 rounded-xl bg-rose-50 border border-rose-200 p-3.5 text-sm text-rose-800"
        >
          <AlertCircle className="w-4 h-4 mt-0.5 shrink-0" />
          <span>{error}</span>
        </div>
      )}

      {loading ? (
        <div className="space-y-3">
          {[1, 2].map((n) => (
            <div
              key={n}
              className="h-28 rounded-2xl bg-white border border-slate-200 animate-pulse"
            />
          ))}
        </div>
      ) : subjects.length === 0 ? (
        <div className="bg-white rounded-2xl border border-dashed border-slate-300 p-10 text-center space-y-3">
          <div className="mx-auto h-11 w-11 rounded-2xl bg-indigo-50 text-indigo-600 flex items-center justify-center">
            <FolderKanban className="w-5 h-5" />
          </div>
          <h2 className="text-base font-semibold text-slate-900">
            No subjects created yet
          </h2>
          <p className="text-sm text-slate-500 max-w-md mx-auto">
            Create a subject and upload your notes first, then generate a
            consolidated PDF here.
          </p>
          <Link
            to="/subjects"
            className="inline-flex items-center gap-2 rounded-xl bg-indigo-600 text-white px-4 py-2 text-sm font-medium hover:bg-indigo-700"
          >
            Go to My Subjects
          </Link>
        </div>
      ) : (
        <>
          {/* Ready Consolidated PDFs */}
          <section className="space-y-3">
            <h2 className="text-base font-semibold text-slate-900">
              Consolidated PDFs ({pdfs.length})
            </h2>

            {pdfs.length === 0 ? (
              <div className="bg-white rounded-2xl border border-dashed border-slate-300 p-6 text-center text-sm text-slate-500">
                No consolidated PDFs generated yet. Use &ldquo;Generate / Update
                PDF&rdquo; below on any subject that has uploaded notes.
              </div>
            ) : (
              <div className="space-y-3">
                {pdfs.map((pdf) => {
                  const isBusy = busySubjectId === pdf.subject_id;
                  return (
                    <div
                      key={pdf.id}
                      className="bg-white rounded-2xl border border-slate-200 shadow-xs p-5 flex flex-col lg:flex-row lg:items-center lg:justify-between gap-4"
                    >
                      <div className="flex items-start gap-3 min-w-0">
                        <div className="h-10 w-10 rounded-xl bg-indigo-50 text-indigo-600 flex items-center justify-center shrink-0">
                          <FileText className="w-5 h-5" />
                        </div>
                        <div className="min-w-0 space-y-1">
                          <div className="flex items-center gap-2 flex-wrap">
                            <p className="text-base font-semibold text-slate-900 truncate">
                              {pdf.filename}
                            </p>
                            <span className="text-xs font-medium bg-emerald-50 text-emerald-700 px-2 py-0.5 rounded-full">
                              {pdf.status}
                            </span>
                          </div>
                          <p className="text-xs text-slate-600">
                            Subject:{" "}
                            <Link
                              to={`/subjects/${pdf.subject_id}`}
                              className="font-medium text-indigo-600 hover:underline"
                            >
                              {pdf.subject_name}
                            </Link>{" "}
                            &middot; {pdf.page_count}{" "}
                            {pdf.page_count === 1 ? "page" : "pages"} &middot;{" "}
                            {formatFileSize(pdf.file_size_bytes)} &middot;{" "}
                            {pdf.source_file_count} source{" "}
                            {pdf.source_file_count === 1 ? "file" : "files"}
                          </p>
                          <p className="text-xs text-slate-400">
                            Last generated: {formatDateTime(pdf.last_generated_at)}
                          </p>
                        </div>
                      </div>

                      <div className="flex flex-wrap items-center gap-2 shrink-0">
                        <button
                          type="button"
                          onClick={() => setPreviewPdf(pdf)}
                          className="inline-flex items-center gap-1.5 rounded-xl border border-slate-200 bg-white px-3 py-2 text-xs font-medium text-slate-700 hover:bg-slate-50 cursor-pointer"
                        >
                          <Eye className="w-4 h-4" />
                          <span>Preview</span>
                        </button>
                        <button
                          type="button"
                          onClick={() => handleDownload(pdf)}
                          className="inline-flex items-center gap-1.5 rounded-xl border border-slate-200 bg-white px-3 py-2 text-xs font-medium text-slate-700 hover:bg-slate-50 cursor-pointer"
                        >
                          <Download className="w-4 h-4" />
                          <span>Download</span>
                        </button>
                        <button
                          type="button"
                          onClick={() => setSharingPdf(pdf)}
                          className="inline-flex items-center gap-1.5 rounded-xl border border-slate-200 bg-white px-3 py-2 text-xs font-medium text-slate-700 hover:bg-slate-50 cursor-pointer"
                        >
                          <Share2 className="w-4 h-4" />
                          <span>Share</span>
                        </button>
                        <button
                          type="button"
                          onClick={() => handleGenerate(pdf.subject_id)}
                          disabled={isBusy}
                          className="inline-flex items-center gap-1.5 rounded-xl bg-indigo-600 text-white px-3.5 py-2 text-xs font-medium hover:bg-indigo-700 disabled:opacity-60 cursor-pointer"
                        >
                          <RefreshCw
                            className={`w-4 h-4 ${isBusy ? "animate-spin" : ""}`}
                          />
                          <span>
                            {isBusy ? "Updating..." : "Generate / Update PDF"}
                          </span>
                        </button>
                      </div>
                    </div>
                  );
                })}
              </div>
            )}
          </section>

          {/* Subjects without a PDF yet */}
          {subjectsWithoutPdf.length > 0 && (
            <section className="space-y-3">
              <h2 className="text-base font-semibold text-slate-900">
                Subjects Pending PDF Generation ({subjectsWithoutPdf.length})
              </h2>
              <div className="grid sm:grid-cols-2 gap-3">
                {subjectsWithoutPdf.map((subject) => {
                  const isBusy = busySubjectId === subject.id;
                  return (
                    <div
                      key={subject.id}
                      className="bg-white rounded-2xl border border-slate-200 p-4 flex items-center justify-between gap-3"
                    >
                      <div className="min-w-0">
                        <Link
                          to={`/subjects/${subject.id}`}
                          className="text-sm font-semibold text-slate-900 hover:text-indigo-600 truncate block"
                        >
                          {subject.name}
                        </Link>
                        <p className="text-xs text-slate-500 mt-0.5">
                          {subject.file_count}{" "}
                          {subject.file_count === 1 ? "note" : "notes"} uploaded
                        </p>
                      </div>

                      {subject.file_count === 0 ? (
                        <Link
                          to={`/upload?subjectId=${subject.id}`}
                          className="inline-flex items-center gap-1.5 rounded-xl border border-slate-200 px-3 py-2 text-xs font-medium text-slate-700 hover:bg-slate-50 shrink-0"
                        >
                          <UploadCloud className="w-3.5 h-3.5" />
                          <span>Upload notes</span>
                        </Link>
                      ) : (
                        <button
                          type="button"
                          onClick={() => handleGenerate(subject.id)}
                          disabled={isBusy}
                          className="inline-flex items-center gap-1.5 rounded-xl bg-indigo-600 text-white px-3 py-2 text-xs font-medium hover:bg-indigo-700 disabled:opacity-60 cursor-pointer shrink-0"
                        >
                          <RefreshCw
                            className={`w-3.5 h-3.5 ${isBusy ? "animate-spin" : ""}`}
                          />
                          <span>
                            {isBusy ? "Generating..." : "Generate / Update PDF"}
                          </span>
                        </button>
                      )}
                    </div>
                  );
                })}
              </div>
            </section>
          )}
        </>
      )}

      <FilePreviewModal
        file={previewPdf}
        fetchBlob={pdfsApi.fetchContentBlob}
        onClose={() => setPreviewPdf(null)}
      />

      <ShareModal
        isOpen={Boolean(sharingPdf)}
        resourceType="pdf"
        resourceId={sharingPdf?.id}
        resourceName={sharingPdf?.filename}
        onClose={() => setSharingPdf(null)}
      />
    </div>
  );
}
