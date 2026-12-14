import { useCallback, useEffect, useRef, useState } from "react";
import { Link, useSearchParams } from "react-router-dom";
import {
  AlertCircle,
  AlertTriangle,
  Calendar,
  CheckCircle2,
  Download,
  Eye,
  FileText,
  FolderKanban,
  Image as ImageIcon,
  Share2,
  Trash2,
  UploadCloud,
  X,
} from "lucide-react";
import { filesApi, subjectsApi } from "../api/client";
import ConfirmDeleteModal from "../components/ConfirmDeleteModal";
import FilePreviewModal from "../components/FilePreviewModal";
import ShareModal from "../components/ShareModal";

const ACCEPTED_EXTENSIONS = ["jpg", "jpeg", "png", "pdf"];

function formatFileSize(bytes) {
  if (!bytes) return "0 B";
  if (bytes < 1024) return `${bytes} B`;
  if (bytes < 1024 * 1024) return `${(bytes / 1024).toFixed(1)} KB`;
  return `${(bytes / (1024 * 1024)).toFixed(1)} MB`;
}

function formatTime(iso) {
  if (!iso) return "";
  return new Date(iso).toLocaleTimeString(undefined, {
    hour: "2-digit",
    minute: "2-digit",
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

export default function UploadNotesPage() {
  const [searchParams, setSearchParams] = useSearchParams();
  const initialSubjectId = searchParams.get("subjectId") || "";
  const fileInputRef = useRef(null);

  const [subjects, setSubjects] = useState([]);
  const [selectedSubjectId, setSelectedSubjectId] = useState(initialSubjectId);
  const [loadingSubjects, setLoadingSubjects] = useState(true);

  const [queuedFiles, setQueuedFiles] = useState([]);
  const [dragActive, setDragActive] = useState(false);
  const [uploading, setUploading] = useState(false);
  const [batchReport, setBatchReport] = useState(null);
  const [pageError, setPageError] = useState("");
  const [toast, setToast] = useState("");

  const [subjectFilesData, setSubjectFilesData] = useState(null);
  const [loadingFiles, setLoadingFiles] = useState(false);
  const [previewFile, setPreviewFile] = useState(null);
  const [deletingFile, setDeletingFile] = useState(null);
  const [sharingFile, setSharingFile] = useState(null);

  const loadSubjects = useCallback(async () => {
    try {
      const list = await subjectsApi.list({ sort: "alphabetical" });
      setSubjects(list);
      if (list.length > 0) {
        const exists = list.some((s) => s.id === selectedSubjectId);
        if (!exists) {
          setSelectedSubjectId(list[0].id);
        }
      }
    } catch (err) {
      setPageError(err.message || "Unable to load subjects.");
    } finally {
      setLoadingSubjects(false);
    }
  }, [selectedSubjectId]);

  const loadSubjectFiles = useCallback(async (subjectId) => {
    if (!subjectId) {
      setSubjectFilesData(null);
      return;
    }
    setLoadingFiles(true);
    try {
      const data = await filesApi.listBySubject(subjectId);
      setSubjectFilesData(data);
    } catch (err) {
      setPageError(err.message || "Unable to load uploaded files for this subject.");
    } finally {
      setLoadingFiles(false);
    }
  }, []);

  useEffect(() => {
    loadSubjects();
  }, [loadSubjects]);

  useEffect(() => {
    if (selectedSubjectId) {
      loadSubjectFiles(selectedSubjectId);
    }
  }, [selectedSubjectId, loadSubjectFiles]);

  const handleSubjectChange = (newId) => {
    setSelectedSubjectId(newId);
    setBatchReport(null);
    setSearchParams(newId ? { subjectId: newId } : {}, { replace: true });
  };

  const addFilesToQueue = (fileList) => {
    const incoming = Array.from(fileList || []);
    if (incoming.length === 0) return;

    setQueuedFiles((prev) => {
      const existingKeys = new Set(prev.map((f) => `${f.name}-${f.size}-${f.lastModified}`));
      const uniqueNew = incoming.filter(
        (f) => !existingKeys.has(`${f.name}-${f.size}-${f.lastModified}`)
      );
      return [...prev, ...uniqueNew];
    });
  };

  const handleDrop = (e) => {
    e.preventDefault();
    e.stopPropagation();
    setDragActive(false);
    if (e.dataTransfer?.files?.length) {
      addFilesToQueue(e.dataTransfer.files);
    }
  };

  const removeQueuedFile = (index) => {
    setQueuedFiles((prev) => prev.filter((_, idx) => idx !== index));
  };

  const handleUpload = async () => {
    if (!selectedSubjectId || queuedFiles.length === 0) return;
    setPageError("");
    setToast("");
    setBatchReport(null);
    setUploading(true);

    try {
      const result = await filesApi.uploadToSubject(selectedSubjectId, queuedFiles);
      setBatchReport(result);
      if (result.succeeded_count > 0) {
        setQueuedFiles([]);
        await loadSubjectFiles(selectedSubjectId);
      }
    } catch (err) {
      setPageError(err.message || "File upload failed.");
    } finally {
      setUploading(false);
    }
  };

  const handleDownload = async (file) => {
    try {
      const blob = await filesApi.fetchContentBlob(file.id, { download: true });
      const url = URL.createObjectURL(blob);
      const link = document.createElement("a");
      link.href = url;
      link.download = file.original_filename;
      document.body.appendChild(link);
      link.click();
      link.remove();
      URL.revokeObjectURL(url);
    } catch (err) {
      setPageError(err.message || "Unable to download file.");
    }
  };

  const handleDeleteFile = async () => {
    if (!deletingFile) return;
    await filesApi.remove(deletingFile.id);
    setToast(`Deleted "${deletingFile.original_filename}".`);
    await loadSubjectFiles(selectedSubjectId);
  };

  return (
    <div className="space-y-6">
      <div>
        <h1 className="text-2xl font-semibold text-slate-900">Upload Notes</h1>
        <p className="text-sm text-slate-500 mt-1">
          Upload JPG, JPEG, PNG images or PDF documents into private storage
          organized by subject and date.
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

      {pageError && (
        <div
          role="alert"
          className="flex items-start gap-2.5 rounded-xl bg-rose-50 border border-rose-200 p-3.5 text-sm text-rose-800"
        >
          <AlertCircle className="w-4 h-4 mt-0.5 shrink-0" />
          <span>{pageError}</span>
        </div>
      )}

      {loadingSubjects ? (
        <div className="h-48 rounded-2xl bg-white border border-slate-200 animate-pulse" />
      ) : subjects.length === 0 ? (
        <div className="bg-white rounded-2xl border border-dashed border-slate-300 p-8 text-center space-y-3">
          <div className="mx-auto h-11 w-11 rounded-2xl bg-indigo-50 text-indigo-600 flex items-center justify-center">
            <FolderKanban className="w-5 h-5" />
          </div>
          <h2 className="text-base font-semibold text-slate-900">
            Create a subject before uploading notes
          </h2>
          <p className="text-sm text-slate-500 max-w-md mx-auto">
            Notes are always organized under a subject. Add your first subject
            on the My Subjects page, then return here to upload files.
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
          {/* Upload Card */}
          <section className="bg-white rounded-2xl border border-slate-200 shadow-xs p-6 space-y-5">
            <div className="max-w-md">
              <label
                htmlFor="upload-subject-select"
                className="block text-sm font-medium text-slate-700 mb-1.5"
              >
                Select subject
              </label>
              <select
                id="upload-subject-select"
                value={selectedSubjectId}
                onChange={(e) => handleSubjectChange(e.target.value)}
                className="w-full rounded-xl border border-slate-300 bg-white px-3.5 py-2.5 text-sm text-slate-900 focus:outline-none focus:ring-2 focus:ring-indigo-500 focus:border-indigo-500"
              >
                {subjects.map((subject) => (
                  <option key={subject.id} value={subject.id}>
                    {subject.name}
                    {subject.code ? ` (${subject.code})` : ""}
                  </option>
                ))}
              </select>
            </div>

            {/* Drag and Drop Area */}
            <div
              onDragOver={(e) => {
                e.preventDefault();
                setDragActive(true);
              }}
              onDragLeave={(e) => {
                e.preventDefault();
                setDragActive(false);
              }}
              onDrop={handleDrop}
              onClick={() => fileInputRef.current?.click()}
              role="button"
              tabIndex={0}
              onKeyDown={(e) => {
                if (e.key === "Enter" || e.key === " ") {
                  e.preventDefault();
                  fileInputRef.current?.click();
                }
              }}
              className={`rounded-2xl border-2 border-dashed p-8 text-center cursor-pointer transition-colors ${
                dragActive
                  ? "border-indigo-500 bg-indigo-50/70"
                  : "border-slate-300 bg-slate-50/60 hover:border-indigo-400 hover:bg-slate-50"
              }`}
            >
              <input
                ref={fileInputRef}
                type="file"
                multiple
                accept=".jpg,.jpeg,.png,.pdf,image/jpeg,image/png,application/pdf"
                onChange={(e) => {
                  addFilesToQueue(e.target.files);
                  e.target.value = "";
                }}
                className="hidden"
              />
              <div className="mx-auto h-12 w-12 rounded-2xl bg-indigo-50 text-indigo-600 flex items-center justify-center mb-3">
                <UploadCloud className="w-6 h-6" />
              </div>
              <p className="text-sm font-medium text-slate-800">
                Drag and drop files here, or click to browse
              </p>
              <p className="text-xs text-slate-500 mt-1">
                Supports multiple JPG, JPEG, PNG, and PDF files (original files
                are preserved without modification).
              </p>
            </div>

            {/* Staged Queue */}
            {queuedFiles.length > 0 && (
              <div className="space-y-3">
                <div className="flex items-center justify-between">
                  <h2 className="text-sm font-semibold text-slate-800">
                    Ready to upload ({queuedFiles.length})
                  </h2>
                  <button
                    type="button"
                    onClick={() => setQueuedFiles([])}
                    disabled={uploading}
                    className="text-xs font-medium text-slate-500 hover:text-slate-700 cursor-pointer"
                  >
                    Clear queue
                  </button>
                </div>

                <ul className="divide-y divide-slate-100 rounded-xl border border-slate-200 bg-slate-50/50">
                  {queuedFiles.map((file, index) => {
                    const ext = file.name.split(".").pop()?.toLowerCase() || "";
                    const isAllowed = ACCEPTED_EXTENSIONS.includes(ext);
                    return (
                      <li
                        key={`${file.name}-${file.size}-${index}`}
                        className="px-4 py-2.5 flex items-center justify-between gap-3 text-sm"
                      >
                        <div className="flex items-center gap-2.5 min-w-0">
                          {ext === "pdf" ? (
                            <FileText className="w-4 h-4 text-rose-500 shrink-0" />
                          ) : (
                            <ImageIcon className="w-4 h-4 text-indigo-500 shrink-0" />
                          )}
                          <span className="truncate font-medium text-slate-800">
                            {file.name}
                          </span>
                          <span className="text-xs text-slate-400 shrink-0">
                            {formatFileSize(file.size)}
                          </span>
                          {!isAllowed && (
                            <span className="text-xs font-medium text-amber-700 bg-amber-50 px-2 py-0.5 rounded-md shrink-0">
                              Unsupported ext
                            </span>
                          )}
                        </div>
                        <button
                          type="button"
                          onClick={() => removeQueuedFile(index)}
                          disabled={uploading}
                          className="p-1 rounded-lg text-slate-400 hover:text-slate-600 hover:bg-slate-200/60 cursor-pointer"
                          aria-label={`Remove ${file.name} from queue`}
                        >
                          <X className="w-4 h-4" />
                        </button>
                      </li>
                    );
                  })}
                </ul>

                <div className="flex justify-end">
                  <button
                    type="button"
                    onClick={handleUpload}
                    disabled={uploading}
                    className="inline-flex items-center gap-2 rounded-xl bg-indigo-600 text-white px-5 py-2.5 text-sm font-medium hover:bg-indigo-700 transition-colors disabled:opacity-60 cursor-pointer"
                  >
                    <UploadCloud className="w-4 h-4" />
                    <span>
                      {uploading
                        ? `Uploading ${queuedFiles.length} file${
                            queuedFiles.length === 1 ? "" : "s"
                          }...`
                        : `Upload ${queuedFiles.length} file${
                            queuedFiles.length === 1 ? "" : "s"
                          }`}
                    </span>
                  </button>
                </div>
              </div>
            )}

            {/* Batch Upload Per-File Results */}
            {batchReport && (
              <div className="rounded-xl border border-slate-200 bg-slate-50 p-4 space-y-3">
                <div className="flex flex-wrap items-center justify-between gap-2">
                  <p className="text-sm font-semibold text-slate-900">
                    Upload Summary: {batchReport.succeeded_count} of{" "}
                    {batchReport.total_submitted} uploaded
                  </p>
                  <div className="flex items-center gap-2 text-xs">
                    {batchReport.duplicate_count > 0 && (
                      <span className="px-2 py-0.5 rounded-full bg-amber-100 text-amber-800 font-medium">
                        {batchReport.duplicate_count} duplicate warning
                        {batchReport.duplicate_count === 1 ? "" : "s"}
                      </span>
                    )}
                    {batchReport.failed_count > 0 && (
                      <span className="px-2 py-0.5 rounded-full bg-rose-100 text-rose-800 font-medium">
                        {batchReport.failed_count} failed
                      </span>
                    )}
                  </div>
                </div>

                <ul className="space-y-2">
                  {batchReport.results.map((item, idx) => (
                    <li
                      key={`${item.filename}-${idx}`}
                      className={`rounded-xl border px-3.5 py-2.5 text-xs flex items-start gap-2.5 ${
                        item.status === "failed"
                          ? "bg-rose-50 border-rose-200 text-rose-800"
                          : item.duplicate_warning
                          ? "bg-amber-50 border-amber-200 text-amber-900"
                          : "bg-emerald-50 border-emerald-200 text-emerald-800"
                      }`}
                    >
                      {item.status === "failed" ? (
                        <AlertCircle className="w-4 h-4 shrink-0 mt-0.5" />
                      ) : item.duplicate_warning ? (
                        <AlertTriangle className="w-4 h-4 shrink-0 mt-0.5" />
                      ) : (
                        <CheckCircle2 className="w-4 h-4 shrink-0 mt-0.5" />
                      )}
                      <div className="min-w-0">
                        <p className="font-semibold truncate">{item.filename}</p>
                        {item.error && <p className="mt-0.5">{item.error}</p>}
                        {item.warning && <p className="mt-0.5">{item.warning}</p>}
                        {item.status === "uploaded" && !item.warning && (
                          <p className="mt-0.5">Uploaded safely to private storage.</p>
                        )}
                      </div>
                    </li>
                  ))}
                </ul>
              </div>
            )}
          </section>

          {/* Uploaded Notes for Selected Subject (Date-Wise) */}
          <section className="bg-white rounded-2xl border border-slate-200 shadow-xs p-6 space-y-4">
            <div className="flex items-center justify-between gap-4">
              <div>
                <h2 className="text-base font-semibold text-slate-900">
                  {subjectFilesData?.subject_name || "Subject"} — Uploaded Files (
                  {subjectFilesData?.total_files ?? 0})
                </h2>
                <p className="text-xs text-slate-500 mt-0.5">
                  Organized chronologically by upload date. Preview or remove any
                  incorrectly uploaded file.
                </p>
              </div>
              {selectedSubjectId && (
                <Link
                  to={`/subjects/${selectedSubjectId}`}
                  className="text-xs font-medium text-indigo-600 hover:text-indigo-700 shrink-0"
                >
                  Open subject &rarr;
                </Link>
              )}
            </div>

            {loadingFiles ? (
              <div className="h-28 rounded-xl bg-slate-100 animate-pulse" />
            ) : !subjectFilesData || subjectFilesData.groups.length === 0 ? (
              <div className="rounded-xl border border-dashed border-slate-200 p-8 text-center text-sm text-slate-500">
                No files uploaded for this subject yet.
              </div>
            ) : (
              <div className="space-y-5">
                {subjectFilesData.groups.map((group) => (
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
                              onClick={() => setPreviewFile(file)}
                              className="inline-flex items-center gap-1 rounded-lg border border-slate-200 px-2.5 py-1.5 text-xs font-medium text-slate-700 hover:bg-slate-50 cursor-pointer"
                            >
                              <Eye className="w-3.5 h-3.5" />
                              <span>Preview</span>
                            </button>
                            <button
                              type="button"
                              onClick={() => handleDownload(file)}
                              className="inline-flex items-center gap-1 rounded-lg border border-slate-200 px-2.5 py-1.5 text-xs font-medium text-slate-700 hover:bg-slate-50 cursor-pointer"
                              aria-label={`Download ${file.original_filename}`}
                            >
                              <Download className="w-3.5 h-3.5" />
                            </button>
                            <button
                              type="button"
                              onClick={() => setSharingFile(file)}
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
                          </div>
                        </li>
                      ))}
                    </ul>
                  </div>
                ))}
              </div>
            )}
          </section>
        </>
      )}

      <FilePreviewModal file={previewFile} onClose={() => setPreviewFile(null)} />

      <ConfirmDeleteModal
        isOpen={Boolean(deletingFile)}
        title={`Delete "${deletingFile?.original_filename}"?`}
        message="This will permanently remove this file from private storage and from this subject."
        confirmLabel="Delete file"
        onClose={() => setDeletingFile(null)}
        onConfirm={handleDeleteFile}
      />

      <ShareModal
        isOpen={Boolean(sharingFile)}
        resourceType="file"
        resourceId={sharingFile?.id}
        resourceName={sharingFile?.original_filename}
        onClose={() => setSharingFile(null)}
      />
    </div>
  );
}
