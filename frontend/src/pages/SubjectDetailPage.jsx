import { useCallback, useEffect, useState } from "react";
import { Link, useNavigate, useParams } from "react-router-dom";
import {
  AlertCircle,
  ArrowLeft,
  Calendar,
  CheckCircle2,
  Download,
  Eye,
  FileText,
  Image as ImageIcon,
  Pencil,
  RefreshCw,
  Share2,
  Trash2,
  UploadCloud,
} from "lucide-react";
import { filesApi, pdfsApi, subjectsApi } from "../api/client";
import ConfirmDeleteModal from "../components/ConfirmDeleteModal";
import FilePreviewModal from "../components/FilePreviewModal";
import ShareModal from "../components/ShareModal";
import SubjectFormModal from "../components/SubjectFormModal";

function formatDateTime(iso) {
  if (!iso) return "—";
  return new Date(iso).toLocaleString(undefined, {
    dateStyle: "medium",
    timeStyle: "short",
  });
}

function formatGroupDate(dateStr) {
  const [y, m, d] = dateStr.split("-").map(Number);
  return new Date(Date.UTC(y, m - 1, d)).toLocaleDateString(undefined, {
    weekday: "short",
    month: "short",
    day: "numeric",
    year: "numeric",
    timeZone: "UTC",
  });
}

function formatTime(iso) {
  if (!iso) return "";
  return new Date(iso).toLocaleTimeString(undefined, {
    hour: "2-digit",
    minute: "2-digit",
  });
}

function formatFileSize(bytes) {
  if (!bytes) return "0 B";
  if (bytes < 1024) return `${bytes} B`;
  if (bytes < 1024 * 1024) return `${(bytes / 1024).toFixed(1)} KB`;
  return `${(bytes / (1024 * 1024)).toFixed(1)} MB`;
}

export default function SubjectDetailPage() {
  const { subjectId } = useParams();
  const navigate = useNavigate();

  const [subject, setSubject] = useState(null);
  const [filesData, setFilesData] = useState(null);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState("");
  const [toast, setToast] = useState("");

  const [generatingPdf, setGeneratingPdf] = useState(false);
  const [pdfError, setPdfError] = useState("");

  const [editOpen, setEditOpen] = useState(false);
  const [deleteOpen, setDeleteOpen] = useState(false);
  const [previewTarget, setPreviewTarget] = useState(null); // { item, mode: 'file'|'pdf' }
  const [deletingFile, setDeletingFile] = useState(null);
  const [shareTarget, setShareTarget] = useState(null); // { type, id, name }

  const loadSubject = useCallback(async () => {
    setError("");
    setLoading(true);
    try {
      const [detail, groupedFiles] = await Promise.all([
        subjectsApi.get(subjectId),
        filesApi.listBySubject(subjectId),
      ]);
      setSubject(detail);
      setFilesData(groupedFiles);
    } catch (err) {
      setError(err.message || "Unable to load subject details.");
    } finally {
      setLoading(false);
    }
  }, [subjectId]);

  useEffect(() => {
    loadSubject();
  }, [loadSubject]);

  const handleUpdate = async (payload) => {
    await subjectsApi.update(subjectId, payload);
    setToast("Subject details updated.");
    await loadSubject();
  };

  const handleDeleteSubject = async () => {
    await subjectsApi.remove(subjectId);
    navigate("/subjects", { replace: true });
  };

  const handleDeleteFile = async () => {
    if (!deletingFile) return;
    await filesApi.remove(deletingFile.id);
    setToast(`Deleted "${deletingFile.original_filename}".`);
    await loadSubject();
  };

  const handleGeneratePdf = async () => {
    setPdfError("");
    setToast("");
    setGeneratingPdf(true);
    try {
      const generated = await pdfsApi.generateForSubject(subjectId);
      const dupNote =
        generated.skipped_duplicates > 0
          ? ` (${generated.skipped_duplicates} duplicate file${
              generated.skipped_duplicates === 1 ? "" : "s"
            } skipped)`
          : "";
      setToast(
        `Generated ${generated.filename} (${generated.page_count} page${
          generated.page_count === 1 ? "" : "s"
        })${dupNote}.`
      );
      await loadSubject();
    } catch (err) {
      setPdfError(err.message || "Unable to generate consolidated PDF.");
    } finally {
      setGeneratingPdf(false);
    }
  };

  const handleDownloadBlob = async (fetchFn, id, filename) => {
    try {
      const blob = await fetchFn(id, { download: true });
      const url = URL.createObjectURL(blob);
      const link = document.createElement("a");
      link.href = url;
      link.download = filename;
      document.body.appendChild(link);
      link.click();
      link.remove();
      URL.revokeObjectURL(url);
    } catch (err) {
      setPdfError(err.message || "Unable to download file.");
    }
  };

  if (loading) {
    return (
      <div className="space-y-4">
        <div className="h-6 w-36 bg-slate-200 rounded animate-pulse" />
        <div className="h-36 bg-white rounded-2xl border border-slate-200 animate-pulse" />
      </div>
    );
  }

  if (error || !subject) {
    return (
      <div className="bg-white rounded-2xl border border-slate-200 p-8 max-w-xl space-y-4">
        <div className="flex items-start gap-2.5 text-rose-700">
          <AlertCircle className="w-5 h-5 mt-0.5 shrink-0" />
          <div>
            <h1 className="text-lg font-semibold text-slate-900">
              Subject unavailable
            </h1>
            <p className="text-sm text-slate-600 mt-1">
              {error || "This subject could not be found."}
            </p>
          </div>
        </div>
        <Link
          to="/subjects"
          className="inline-flex items-center gap-2 text-sm font-medium text-indigo-600 hover:text-indigo-700"
        >
          <ArrowLeft className="w-4 h-4" />
          <span>Back to My Subjects</span>
        </Link>
      </div>
    );
  }

  const dateGroups = filesData?.groups || [];
  const pdf = subject.generated_pdf;
  const hasReadyPdf = pdf && pdf.status === "ready";
  const isOwner = subject.is_owner !== false;

  return (
    <div className="space-y-6">
      <Link
        to={isOwner ? "/subjects" : "/shared"}
        className="inline-flex items-center gap-1.5 text-sm font-medium text-slate-600 hover:text-indigo-600"
      >
        <ArrowLeft className="w-4 h-4" />
        <span>{isOwner ? "Back to My Subjects" : "Back to Shared With Me"}</span>
      </Link>

      {!isOwner && (
        <div className="rounded-xl bg-indigo-50 border border-indigo-200 px-4 py-3 text-sm text-indigo-900 flex items-center gap-2.5">
          <Share2 className="w-4 h-4 text-indigo-600 shrink-0" />
          <span>
            Shared by <span className="font-semibold">{subject.owner_name}</span>{" "}
            ({subject.owner_email}) &mdash; Read-only access.
          </span>
        </div>
      )}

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

      {/* Subject Overview Card */}
      <section className="bg-white rounded-2xl border border-slate-200 shadow-xs p-6 space-y-4">
        <div className="flex flex-col sm:flex-row sm:items-start sm:justify-between gap-4">
          <div className="space-y-1.5">
            <div className="flex items-center gap-2.5 flex-wrap">
              <h1 className="text-2xl font-semibold text-slate-900">
                {subject.name}
              </h1>
              {subject.code && (
                <span className="text-xs font-medium text-indigo-700 bg-indigo-50 px-2.5 py-1 rounded-lg">
                  {subject.code}
                </span>
              )}
            </div>
            <p className="text-sm text-slate-600">
              {subject.description || "No description added for this subject."}
            </p>
            <div className="flex flex-wrap items-center gap-4 pt-1 text-xs text-slate-400">
              <span className="inline-flex items-center gap-1">
                <Calendar className="w-3.5 h-3.5" />
                Created {formatDateTime(subject.created_at)}
              </span>
              <span>Updated {formatDateTime(subject.updated_at)}</span>
            </div>
          </div>

          {isOwner && (
            <div className="flex items-center gap-2 shrink-0">
              <button
                type="button"
                onClick={() =>
                  setShareTarget({
                    type: "subject",
                    id: subject.id,
                    name: subject.name,
                  })
                }
                className="inline-flex items-center gap-1.5 rounded-xl border border-slate-200 bg-white px-3.5 py-2 text-sm font-medium text-slate-700 hover:bg-slate-50 cursor-pointer"
              >
                <Share2 className="w-4 h-4" />
                <span>Share</span>
              </button>
              <button
                type="button"
                onClick={() => setEditOpen(true)}
                className="inline-flex items-center gap-1.5 rounded-xl border border-slate-200 bg-white px-3.5 py-2 text-sm font-medium text-slate-700 hover:bg-slate-50 cursor-pointer"
              >
                <Pencil className="w-4 h-4" />
                <span>Edit</span>
              </button>
              <button
                type="button"
                onClick={() => setDeleteOpen(true)}
                className="inline-flex items-center gap-1.5 rounded-xl border border-rose-200 bg-rose-50 px-3.5 py-2 text-sm font-medium text-rose-700 hover:bg-rose-100 cursor-pointer"
              >
                <Trash2 className="w-4 h-4" />
                <span>Delete</span>
              </button>
            </div>
          )}
        </div>

        <div className="grid sm:grid-cols-3 gap-4 pt-4 border-t border-slate-100">
          <div className="rounded-xl bg-slate-50 border border-slate-100 p-4">
            <p className="text-xs font-medium text-slate-500">Uploaded Notes</p>
            <p className="text-2xl font-semibold text-slate-900 mt-1">
              {subject.file_count}
            </p>
          </div>
          <div className="rounded-xl bg-slate-50 border border-slate-100 p-4">
            <p className="text-xs font-medium text-slate-500">
              Consolidated PDFs
            </p>
            <p className="text-2xl font-semibold text-slate-900 mt-1">
              {subject.pdf_count}
            </p>
          </div>
          {isOwner ? (
            <div className="rounded-xl bg-slate-50 border border-slate-100 p-4 flex items-center justify-between gap-3">
              <div>
                <p className="text-xs font-medium text-slate-500">Quick Action</p>
                <p className="text-sm font-medium text-slate-800 mt-1">
                  Add lecture notes
                </p>
              </div>
              <Link
                to={`/upload?subjectId=${subject.id}`}
                className="inline-flex items-center gap-1.5 rounded-xl bg-indigo-600 text-white px-3.5 py-2 text-xs font-medium hover:bg-indigo-700 shrink-0"
              >
                <UploadCloud className="w-4 h-4" />
                <span>Upload</span>
              </Link>
            </div>
          ) : (
            <div className="rounded-xl bg-slate-50 border border-slate-100 p-4">
              <p className="text-xs font-medium text-slate-500">Access Level</p>
              <p className="text-sm font-medium text-slate-800 mt-1">
                Read-only shared subject
              </p>
            </div>
          )}
        </div>
      </section>

      {/* Consolidated PDF Section */}
      <section className="bg-white rounded-2xl border border-slate-200 shadow-xs p-6 space-y-4">
        <div className="flex flex-col sm:flex-row sm:items-center sm:justify-between gap-3">
          <div className="flex items-center gap-2.5">
            <div className="h-9 w-9 rounded-xl bg-indigo-50 text-indigo-600 flex items-center justify-center shrink-0">
              <FileText className="w-5 h-5" />
            </div>
            <div>
              <div className="flex items-center gap-2">
                <h2 className="text-base font-semibold text-slate-900">
                  Consolidated Subject PDF
                </h2>
                <span
                  className={`text-xs font-medium px-2.5 py-0.5 rounded-full ${
                    hasReadyPdf
                      ? "bg-emerald-50 text-emerald-700"
                      : "bg-slate-100 text-slate-600"
                  }`}
                >
                  {hasReadyPdf ? "Ready" : "Not Generated"}
                </span>
              </div>
              <p className="text-xs text-slate-500 mt-0.5">
                Manually rebuilds one consolidated PDF from your current notes in
                chronological order (duplicates skipped automatically).
              </p>
            </div>
          </div>

          {isOwner && (
            <button
              type="button"
              onClick={handleGeneratePdf}
              disabled={generatingPdf || subject.file_count === 0}
              className="inline-flex items-center justify-center gap-2 rounded-xl bg-indigo-600 text-white px-4 py-2.5 text-sm font-medium hover:bg-indigo-700 transition-colors disabled:opacity-50 cursor-pointer shrink-0"
            >
              <RefreshCw
                className={`w-4 h-4 ${generatingPdf ? "animate-spin" : ""}`}
              />
              <span>
                {generatingPdf ? "Generating PDF..." : "Generate / Update PDF"}
              </span>
            </button>
          )}
        </div>

        {pdfError && (
          <div
            role="alert"
            className="flex items-start gap-2.5 rounded-xl bg-rose-50 border border-rose-200 p-3 text-sm text-rose-800"
          >
            <AlertCircle className="w-4 h-4 mt-0.5 shrink-0" />
            <span>{pdfError}</span>
          </div>
        )}

        {hasReadyPdf ? (
          <div className="rounded-xl bg-slate-50 border border-slate-200 p-4 flex flex-col sm:flex-row sm:items-center sm:justify-between gap-4">
            <div className="space-y-1">
              <p className="text-sm font-semibold text-slate-900">
                {pdf.filename}
              </p>
              <p className="text-xs text-slate-600">
                {pdf.page_count} {pdf.page_count === 1 ? "page" : "pages"} &middot;{" "}
                {formatFileSize(pdf.file_size_bytes)} &middot;{" "}
                {pdf.source_file_count}{" "}
                {pdf.source_file_count === 1 ? "source file" : "source files"}
              </p>
              <p className="text-xs text-slate-400">
                Last generated: {formatDateTime(pdf.last_generated_at)}
              </p>
            </div>

            <div className="flex flex-wrap items-center gap-2 shrink-0">
              <button
                type="button"
                onClick={() => setPreviewTarget({ item: pdf, mode: "pdf" })}
                className="inline-flex items-center gap-1.5 rounded-xl border border-slate-200 bg-white px-3.5 py-2 text-xs font-medium text-slate-700 hover:bg-slate-100 cursor-pointer"
              >
                <Eye className="w-4 h-4" />
                <span>Preview PDF</span>
              </button>
              <button
                type="button"
                onClick={() =>
                  handleDownloadBlob(
                    pdfsApi.fetchContentBlob,
                    pdf.id,
                    pdf.filename
                  )
                }
                className="inline-flex items-center gap-1.5 rounded-xl bg-slate-900 text-white px-3.5 py-2 text-xs font-medium hover:bg-slate-800 cursor-pointer"
              >
                <Download className="w-4 h-4" />
                <span>Download PDF</span>
              </button>
              {isOwner && (
                <button
                  type="button"
                  onClick={() =>
                    setShareTarget({
                      type: "pdf",
                      id: pdf.id,
                      name: pdf.filename,
                    })
                  }
                  className="inline-flex items-center gap-1.5 rounded-xl border border-slate-200 bg-white px-3.5 py-2 text-xs font-medium text-slate-700 hover:bg-slate-100 cursor-pointer"
                >
                  <Share2 className="w-4 h-4" />
                  <span>Share PDF</span>
                </button>
              )}
            </div>
          </div>
        ) : (
          <div className="rounded-xl bg-slate-50 border border-slate-100 p-4 text-xs text-slate-500">
            {subject.file_count === 0
              ? "Upload at least one JPG, JPEG, PNG, or PDF note below to enable PDF generation."
              : 'Click "Generate / Update PDF" above to build your consolidated study PDF.'}
          </div>
        )}
      </section>

      {/* Associated Notes List (Date-wise) */}
      <section className="bg-white rounded-2xl border border-slate-200 shadow-xs p-6 space-y-4">
        <div className="flex items-center justify-between gap-4">
          <h2 className="text-base font-semibold text-slate-900">
            Subject Notes ({filesData?.total_files ?? subject.file_count})
          </h2>
          {isOwner && (
            <Link
              to={`/upload?subjectId=${subject.id}`}
              className="text-xs font-medium text-indigo-600 hover:text-indigo-700"
            >
              + Upload more files
            </Link>
          )}
        </div>

        {dateGroups.length === 0 ? (
          <div className="rounded-xl border border-dashed border-slate-200 p-8 text-center space-y-3">
            <p className="text-sm font-medium text-slate-700">
              No files uploaded for {subject.name} yet
            </p>
            {isOwner && (
              <>
                <p className="text-xs text-slate-500">
                  Upload JPG, JPEG, PNG images or PDF documents to organize them here
                  by date.
                </p>
                <Link
                  to={`/upload?subjectId=${subject.id}`}
                  className="inline-flex items-center gap-1.5 rounded-xl bg-indigo-600 text-white px-4 py-2 text-xs font-medium hover:bg-indigo-700"
                >
                  <UploadCloud className="w-4 h-4" />
                  <span>Upload Notes</span>
                </Link>
              </>
            )}
          </div>
        ) : (
          <div className="space-y-5">
            {dateGroups.map((group) => (
              <div key={group.date} className="space-y-2">
                <div className="flex items-center gap-2 text-xs font-semibold text-slate-500 uppercase tracking-wider">
                  <Calendar className="w-3.5 h-3.5" />
                  <span>{formatGroupDate(group.date)}</span>
                </div>
                <ul className="divide-y divide-slate-100 rounded-xl border border-slate-200">
                  {group.files.map((file) => (
                    <li
                      key={file.id}
                      className="px-4 py-3 flex flex-col sm:flex-row sm:items-center sm:justify-between gap-3"
                    >
                      <div className="flex items-center gap-3 min-w-0">
                        {file.file_type === "pdf" ? (
                          <FileText className="w-5 h-5 text-rose-500 shrink-0" />
                        ) : (
                          <ImageIcon className="w-5 h-5 text-indigo-500 shrink-0" />
                        )}
                        <div className="min-w-0">
                          <div className="flex items-center gap-2 flex-wrap">
                            <p className="text-sm font-medium text-slate-900 truncate">
                              {file.original_filename}
                            </p>
                            {file.is_duplicate && (
                              <span className="text-[11px] font-medium bg-amber-50 text-amber-800 border border-amber-200 px-2 py-0.5 rounded-full">
                                Duplicate content
                              </span>
                            )}
                          </div>
                          <p className="text-xs text-slate-500">
                            {file.file_type.toUpperCase()} &middot;{" "}
                            {formatFileSize(file.file_size_bytes)} &middot;{" "}
                            {formatTime(file.uploaded_at)}
                          </p>
                        </div>
                      </div>

                      <div className="flex items-center gap-1.5 shrink-0">
                        <button
                          type="button"
                          onClick={() =>
                            setPreviewTarget({ item: file, mode: "file" })
                          }
                          className="inline-flex items-center gap-1 rounded-lg border border-slate-200 px-2.5 py-1.5 text-xs font-medium text-slate-700 hover:bg-slate-50 cursor-pointer"
                        >
                          <Eye className="w-3.5 h-3.5" />
                          <span>Preview</span>
                        </button>
                        <button
                          type="button"
                          onClick={() =>
                            handleDownloadBlob(
                              filesApi.fetchContentBlob,
                              file.id,
                              file.original_filename
                            )
                          }
                          className="inline-flex items-center gap-1 rounded-lg border border-slate-200 px-2.5 py-1.5 text-xs font-medium text-slate-700 hover:bg-slate-50 cursor-pointer"
                          aria-label={`Download ${file.original_filename}`}
                        >
                          <Download className="w-3.5 h-3.5" />
                        </button>
                        {isOwner && (
                          <>
                            <button
                              type="button"
                              onClick={() =>
                                setShareTarget({
                                  type: "file",
                                  id: file.id,
                                  name: file.original_filename,
                                })
                              }
                              className="inline-flex items-center gap-1 rounded-lg border border-slate-200 px-2.5 py-1.5 text-xs font-medium text-slate-700 hover:bg-slate-50 cursor-pointer"
                              aria-label={`Share ${file.original_filename}`}
                              title="Share file"
                            >
                              <Share2 className="w-3.5 h-3.5" />
                            </button>
                            <button
                              type="button"
                              onClick={() => setDeletingFile(file)}
                              className="inline-flex items-center gap-1 rounded-lg border border-rose-200 bg-rose-50 px-2.5 py-1.5 text-xs font-medium text-rose-700 hover:bg-rose-100 cursor-pointer"
                              aria-label={`Delete ${file.original_filename}`}
                            >
                              <Trash2 className="w-3.5 h-3.5" />
                            </button>
                          </>
                        )}
                      </div>
                    </li>
                  ))}
                </ul>
              </div>
            ))}
          </div>
        )}
      </section>

      <FilePreviewModal
        file={previewTarget?.item || null}
        fetchBlob={
          previewTarget?.mode === "pdf"
            ? pdfsApi.fetchContentBlob
            : filesApi.fetchContentBlob
        }
        onClose={() => setPreviewTarget(null)}
      />

      <SubjectFormModal
        isOpen={editOpen}
        initialSubject={subject}
        onClose={() => setEditOpen(false)}
        onSubmit={handleUpdate}
      />

      <ConfirmDeleteModal
        isOpen={deleteOpen}
        title={`Delete "${subject.name}"?`}
        message="This will permanently delete this subject and all its stored note files and generated PDF from private storage. This action cannot be undone."
        confirmLabel="Delete subject"
        onClose={() => setDeleteOpen(false)}
        onConfirm={handleDeleteSubject}
      />

      <ConfirmDeleteModal
        isOpen={Boolean(deletingFile)}
        title={`Delete "${deletingFile?.original_filename}"?`}
        message="This will permanently remove this file from private storage and from this subject."
        confirmLabel="Delete file"
        onClose={() => setDeletingFile(null)}
        onConfirm={handleDeleteFile}
      />

      <ShareModal
        isOpen={Boolean(shareTarget)}
        resourceType={shareTarget?.type}
        resourceId={shareTarget?.id}
        resourceName={shareTarget?.name}
        onClose={() => setShareTarget(null)}
      />
    </div>
  );
}
