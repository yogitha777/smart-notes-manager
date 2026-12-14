import { useCallback, useEffect, useState } from "react";
import { Link } from "react-router-dom";
import {
  AlertCircle,
  Calendar,
  CheckCircle2,
  Download,
  FileText,
  FolderKanban,
  Plus,
  Settings,
  UploadCloud,
} from "lucide-react";
import { dashboardApi, pdfsApi, subjectsApi } from "../api/client";
import SubjectFormModal from "../components/SubjectFormModal";
import { useAuth } from "../context/AuthContext";

function formatShortDate(iso) {
  if (!iso) return "";
  return new Date(iso).toLocaleDateString(undefined, {
    month: "short",
    day: "numeric",
  });
}

export default function DashboardPage() {
  const { user } = useAuth();
  const [summary, setSummary] = useState(null);
  const [recentPdfs, setRecentPdfs] = useState([]);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState("");
  const [toast, setToast] = useState("");
  const [createOpen, setCreateOpen] = useState(false);

  const loadDashboard = useCallback(async () => {
    setError("");
    try {
      const [data, pdfList] = await Promise.all([
        dashboardApi.getSummary(),
        pdfsApi.list(),
      ]);
      setSummary(data);
      setRecentPdfs(pdfList.slice(0, 4));
    } catch (err) {
      setError(err.message || "Unable to load dashboard summary.");
    } finally {
      setLoading(false);
    }
  }, []);

  const handleDownloadPdf = async (pdf) => {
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

  useEffect(() => {
    loadDashboard();
  }, [loadDashboard]);

  const handleCreateSubject = async (payload) => {
    await subjectsApi.create(payload);
    setToast(`Created subject "${payload.name}".`);
    await loadDashboard();
  };

  const displayName = summary?.user_full_name || user?.full_name || "Student";
  const semester = summary?.current_semester ?? user?.current_semester;

  return (
    <div className="space-y-6">
      {/* Welcome Banner & Quick Actions */}
      <section className="bg-white rounded-2xl border border-slate-200 shadow-xs p-6 flex flex-col lg:flex-row lg:items-center lg:justify-between gap-5">
        <div className="space-y-2">
          <div className="flex flex-wrap items-center gap-2.5">
            <h1 className="text-2xl font-semibold text-slate-900">
              Welcome back, {displayName}
            </h1>
            <Link
              to="/settings"
              className="inline-flex items-center gap-1.5 rounded-full bg-indigo-50 border border-indigo-100 px-3 py-1 text-xs font-medium text-indigo-700 hover:bg-indigo-100"
            >
              <Calendar className="w-3.5 h-3.5" />
              <span>{semester || "Set current semester"}</span>
            </Link>
          </div>
          <p className="text-sm text-slate-500">
            Track your academic subjects, uploaded notes, and consolidated study PDFs.
          </p>
        </div>

        <div className="flex flex-wrap items-center gap-2.5">
          <button
            type="button"
            onClick={() => setCreateOpen(true)}
            className="inline-flex items-center gap-2 rounded-xl bg-indigo-600 text-white px-4 py-2.5 text-sm font-medium hover:bg-indigo-700 transition-colors cursor-pointer"
          >
            <Plus className="w-4 h-4" />
            <span>Create Subject</span>
          </button>
          <Link
            to="/upload"
            className="inline-flex items-center gap-2 rounded-xl border border-slate-200 bg-white px-4 py-2.5 text-sm font-medium text-slate-700 hover:bg-slate-50"
          >
            <UploadCloud className="w-4 h-4" />
            <span>Upload Notes</span>
          </Link>
          <Link
            to="/settings"
            className="inline-flex items-center gap-1.5 rounded-xl border border-slate-200 bg-white p-2.5 text-slate-600 hover:bg-slate-50"
            aria-label="Settings"
            title="Account settings"
          >
            <Settings className="w-4 h-4" />
          </Link>
        </div>
      </section>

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

      {/* Metrics Cards */}
      <section className="grid sm:grid-cols-3 gap-4">
        <div className="bg-white rounded-2xl border border-slate-200 shadow-xs p-5 flex items-center justify-between">
          <div>
            <p className="text-xs font-medium text-slate-500 uppercase tracking-wider">
              Total Subjects
            </p>
            <p className="text-3xl font-semibold text-slate-900 mt-1.5">
              {loading ? "—" : summary?.total_subjects ?? 0}
            </p>
          </div>
          <div className="h-11 w-11 rounded-xl bg-indigo-50 text-indigo-600 flex items-center justify-center">
            <FolderKanban className="w-5 h-5" />
          </div>
        </div>

        <div className="bg-white rounded-2xl border border-slate-200 shadow-xs p-5 flex items-center justify-between">
          <div>
            <p className="text-xs font-medium text-slate-500 uppercase tracking-wider">
              Uploaded Files
            </p>
            <p className="text-3xl font-semibold text-slate-900 mt-1.5">
              {loading ? "—" : summary?.total_uploaded_files ?? 0}
            </p>
          </div>
          <div className="h-11 w-11 rounded-xl bg-sky-50 text-sky-600 flex items-center justify-center">
            <UploadCloud className="w-5 h-5" />
          </div>
        </div>

        <div className="bg-white rounded-2xl border border-slate-200 shadow-xs p-5 flex items-center justify-between">
          <div>
            <p className="text-xs font-medium text-slate-500 uppercase tracking-wider">
              Generated PDFs
            </p>
            <p className="text-3xl font-semibold text-slate-900 mt-1.5">
              {loading ? "—" : summary?.total_generated_pdfs ?? 0}
            </p>
          </div>
          <div className="h-11 w-11 rounded-xl bg-emerald-50 text-emerald-600 flex items-center justify-center">
            <FileText className="w-5 h-5" />
          </div>
        </div>
      </section>

      {/* Recently Updated Subjects */}
      <section className="space-y-3">
        <div className="flex items-center justify-between">
          <h2 className="text-lg font-semibold text-slate-900">
            Recently Updated Subjects
          </h2>
          <Link
            to="/subjects"
            className="text-sm font-medium text-indigo-600 hover:text-indigo-700"
          >
            View all subjects &rarr;
          </Link>
        </div>

        {loading ? (
          <div className="grid sm:grid-cols-2 lg:grid-cols-3 gap-4">
            {[1, 2, 3].map((n) => (
              <div
                key={n}
                className="h-32 rounded-2xl bg-white border border-slate-200 animate-pulse"
              />
            ))}
          </div>
        ) : (summary?.recent_subjects?.length || 0) === 0 ? (
          <div className="bg-white rounded-2xl border border-dashed border-slate-300 p-8 text-center space-y-3">
            <div className="mx-auto h-11 w-11 rounded-2xl bg-indigo-50 text-indigo-600 flex items-center justify-center">
              <FolderKanban className="w-5 h-5" />
            </div>
            <div className="space-y-1">
              <h3 className="text-base font-semibold text-slate-900">
                Welcome! Start by creating your first subject
              </h3>
              <p className="text-sm text-slate-500 max-w-md mx-auto">
                Add subjects like Artificial Intelligence, DBMS, or Mathematics to
                organize your lecture notes and consolidated PDFs.
              </p>
            </div>
            <button
              type="button"
              onClick={() => setCreateOpen(true)}
              className="inline-flex items-center gap-2 rounded-xl bg-indigo-600 text-white px-4 py-2 text-sm font-medium hover:bg-indigo-700 cursor-pointer"
            >
              <Plus className="w-4 h-4" />
              <span>Create Subject</span>
            </button>
          </div>
        ) : (
          <div className="grid sm:grid-cols-2 lg:grid-cols-3 gap-4">
            {summary.recent_subjects.map((subject) => (
              <Link
                key={subject.id}
                to={`/subjects/${subject.id}`}
                className="bg-white rounded-2xl border border-slate-200 shadow-xs hover:border-indigo-300 transition-colors p-5 flex flex-col justify-between gap-3"
              >
                <div className="space-y-1">
                  <div className="flex items-start justify-between gap-2">
                    <h3 className="text-base font-semibold text-slate-900 line-clamp-1">
                      {subject.name}
                    </h3>
                    {subject.code && (
                      <span className="text-xs font-medium text-indigo-700 bg-indigo-50 px-2 py-0.5 rounded-md shrink-0">
                        {subject.code}
                      </span>
                    )}
                  </div>
                  <p className="text-xs text-slate-500 line-clamp-2">
                    {subject.description || "No description provided."}
                  </p>
                </div>

                <div className="flex items-center justify-between text-xs text-slate-500 pt-2 border-t border-slate-100">
                  <span>
                    {subject.file_count}{" "}
                    {subject.file_count === 1 ? "file" : "files"} &middot;{" "}
                    {subject.pdf_count}{" "}
                    {subject.pdf_count === 1 ? "PDF" : "PDFs"}
                  </span>
                  <span className="text-slate-400">
                    Updated {formatShortDate(subject.updated_at)}
                  </span>
                </div>
              </Link>
            ))}
          </div>
        )}
      </section>

      {/* Recent Notes & PDF Generation Overview */}
      <section className="grid lg:grid-cols-2 gap-4">
        <div className="bg-white rounded-2xl border border-slate-200 shadow-xs p-5 space-y-3">
          <div className="flex items-center justify-between">
            <h2 className="text-base font-semibold text-slate-900">
              Recently Uploaded Notes
            </h2>
            <Link
              to="/upload"
              className="text-xs font-medium text-indigo-600 hover:text-indigo-700"
            >
              Upload notes &rarr;
            </Link>
          </div>

          {loading ? (
            <div className="h-24 bg-slate-100 rounded-xl animate-pulse" />
          ) : (summary?.recent_files?.length || 0) === 0 ? (
            <div className="rounded-xl bg-slate-50 border border-slate-100 p-5 text-center space-y-1.5">
              <p className="text-sm font-medium text-slate-700">
                No notes uploaded yet
              </p>
              <p className="text-xs text-slate-500">
                Upload JPG, JPEG, PNG images or PDF documents to organize them by
                subject and date.
              </p>
            </div>
          ) : (
            <ul className="divide-y divide-slate-100">
              {summary.recent_files.map((item) => (
                <li
                  key={item.id}
                  className="py-2.5 flex items-center justify-between gap-3 text-sm"
                >
                  <div className="min-w-0">
                    <p className="font-medium text-slate-900 truncate">
                      {item.original_filename}
                    </p>
                    <p className="text-xs text-slate-500">
                      {item.subject_name} &middot; {item.file_type.toUpperCase()}
                    </p>
                  </div>
                  <span className="text-xs text-slate-400 shrink-0">
                    {formatShortDate(item.uploaded_at)}
                  </span>
                </li>
              ))}
            </ul>
          )}
        </div>

        <div className="bg-white rounded-2xl border border-slate-200 shadow-xs p-5 flex flex-col justify-between gap-4">
          <div className="space-y-3">
            <div className="flex items-center justify-between">
              <div className="flex items-center gap-2">
                <FileText className="w-5 h-5 text-indigo-600" />
                <h2 className="text-base font-semibold text-slate-900">
                  Consolidated PDF Generation
                </h2>
              </div>
              <Link
                to="/pdfs"
                className="text-xs font-medium text-indigo-600 hover:text-indigo-700"
              >
                My PDFs &rarr;
              </Link>
            </div>

            {loading ? (
              <div className="h-24 bg-slate-100 rounded-xl animate-pulse" />
            ) : recentPdfs.length === 0 ? (
              <p className="text-sm text-slate-600 leading-relaxed">
                Each subject maintains one consolidated PDF combining your
                uploaded images and PDFs on demand without duplicate pages.
              </p>
            ) : (
              <ul className="divide-y divide-slate-100">
                {recentPdfs.map((pdf) => (
                  <li
                    key={pdf.id}
                    className="py-2 flex items-center justify-between gap-3 text-sm"
                  >
                    <div className="min-w-0">
                      <Link
                        to={`/subjects/${pdf.subject_id}`}
                        className="font-medium text-slate-900 hover:text-indigo-600 truncate block"
                      >
                        {pdf.filename}
                      </Link>
                      <p className="text-xs text-slate-500">
                        {pdf.subject_name} &middot; {pdf.page_count}{" "}
                        {pdf.page_count === 1 ? "page" : "pages"}
                      </p>
                    </div>
                    <button
                      type="button"
                      onClick={() => handleDownloadPdf(pdf)}
                      className="p-1.5 rounded-lg border border-slate-200 text-slate-600 hover:bg-slate-50 cursor-pointer shrink-0"
                      aria-label={`Download ${pdf.filename}`}
                    >
                      <Download className="w-3.5 h-3.5" />
                    </button>
                  </li>
                ))}
              </ul>
            )}
          </div>

          <div className="flex items-center justify-between pt-2 border-t border-slate-100">
            <span className="text-xs text-slate-500">
              {summary?.total_generated_pdfs ?? 0} consolidated{" "}
              {(summary?.total_generated_pdfs ?? 0) === 1 ? "PDF" : "PDFs"} ready
            </span>
            <Link
              to="/pdfs"
              className="text-xs font-medium text-indigo-600 hover:text-indigo-700"
            >
              Manage PDFs &rarr;
            </Link>
          </div>
        </div>
      </section>

      <SubjectFormModal
        isOpen={createOpen}
        onClose={() => setCreateOpen(false)}
        onSubmit={handleCreateSubject}
      />
    </div>
  );
}
