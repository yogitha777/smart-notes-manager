import { useCallback, useEffect, useState } from "react";
import { Link } from "react-router-dom";
import {
  AlertCircle,
  ArrowUpDown,
  CheckCircle2,
  FileText,
  FolderKanban,
  Pencil,
  Plus,
  Search,
  Share2,
  Trash2,
  Upload,
} from "lucide-react";
import { subjectsApi } from "../api/client";
import ConfirmDeleteModal from "../components/ConfirmDeleteModal";
import ShareModal from "../components/ShareModal";
import SubjectFormModal from "../components/SubjectFormModal";

function formatShortDate(iso) {
  if (!iso) return "";
  return new Date(iso).toLocaleDateString(undefined, {
    month: "short",
    day: "numeric",
    year: "numeric",
  });
}

export default function SubjectsPage() {
  const [subjects, setSubjects] = useState([]);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState("");
  const [toast, setToast] = useState("");

  const [sort, setSort] = useState("recent");
  const [search, setSearch] = useState("");

  const [formOpen, setFormOpen] = useState(false);
  const [editingSubject, setEditingSubject] = useState(null);
  const [deletingSubject, setDeletingSubject] = useState(null);
  const [sharingSubject, setSharingSubject] = useState(null);

  const loadSubjects = useCallback(async () => {
    setError("");
    try {
      const data = await subjectsApi.list({ sort, search });
      setSubjects(data);
    } catch (err) {
      setError(err.message || "Unable to load your subjects.");
    } finally {
      setLoading(false);
    }
  }, [sort, search]);

  useEffect(() => {
    const timer = setTimeout(() => {
      loadSubjects();
    }, 150);
    return () => clearTimeout(timer);
  }, [loadSubjects]);

  const handleSaveSubject = async (payload) => {
    if (editingSubject) {
      await subjectsApi.update(editingSubject.id, payload);
      setToast(`Updated "${payload.name}".`);
    } else {
      await subjectsApi.create(payload);
      setToast(`Created subject "${payload.name}".`);
    }
    await loadSubjects();
  };

  const handleDeleteSubject = async () => {
    if (!deletingSubject) return;
    await subjectsApi.remove(deletingSubject.id);
    setToast(`Deleted "${deletingSubject.name}".`);
    await loadSubjects();
  };

  return (
    <div className="space-y-6">
      {/* Header */}
      <div className="flex flex-col sm:flex-row sm:items-center sm:justify-between gap-4">
        <div>
          <h1 className="text-2xl font-semibold text-slate-900">My Subjects</h1>
          <p className="text-sm text-slate-500 mt-1">
            Organize your courses, notes, and consolidated PDFs by subject.
          </p>
        </div>

        <button
          type="button"
          onClick={() => {
            setEditingSubject(null);
            setFormOpen(true);
          }}
          className="inline-flex items-center justify-center gap-2 rounded-xl bg-indigo-600 text-white px-4 py-2.5 text-sm font-medium hover:bg-indigo-700 transition-colors cursor-pointer shrink-0"
        >
          <Plus className="w-4 h-4" />
          <span>New Subject</span>
        </button>
      </div>

      {/* Notifications */}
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

      {/* Search and Sort Controls */}
      <div className="bg-white rounded-2xl border border-slate-200 p-4 flex flex-col sm:flex-row gap-3 sm:items-center sm:justify-between">
        <div className="relative flex-1 max-w-md">
          <Search className="w-4 h-4 text-slate-400 absolute left-3.5 top-1/2 -translate-y-1/2" />
          <input
            type="search"
            value={search}
            onChange={(e) => setSearch(e.target.value)}
            placeholder="Search subjects by name or description..."
            aria-label="Search subjects"
            className="w-full rounded-xl border border-slate-300 pl-10 pr-3.5 py-2 text-sm text-slate-900 placeholder:text-slate-400 focus:outline-none focus:ring-2 focus:ring-indigo-500 focus:border-indigo-500"
          />
        </div>

        <div className="flex items-center gap-2">
          <ArrowUpDown className="w-4 h-4 text-slate-400" />
          <span className="text-xs font-medium text-slate-500">Sort:</span>
          <div className="inline-flex rounded-xl border border-slate-200 bg-slate-50 p-1">
            <button
              type="button"
              onClick={() => setSort("recent")}
              className={`px-3 py-1 rounded-lg text-xs font-medium transition-colors cursor-pointer ${
                sort === "recent"
                  ? "bg-white text-indigo-700 shadow-xs"
                  : "text-slate-600 hover:text-slate-900"
              }`}
            >
              Recent Activity
            </button>
            <button
              type="button"
              onClick={() => setSort("alphabetical")}
              className={`px-3 py-1 rounded-lg text-xs font-medium transition-colors cursor-pointer ${
                sort === "alphabetical"
                  ? "bg-white text-indigo-700 shadow-xs"
                  : "text-slate-600 hover:text-slate-900"
              }`}
            >
              Alphabetical (A–Z)
            </button>
          </div>
        </div>
      </div>

      {/* Subject Grid */}
      {loading ? (
        <div className="grid sm:grid-cols-2 lg:grid-cols-3 gap-4">
          {[1, 2, 3].map((n) => (
            <div
              key={n}
              className="h-44 rounded-2xl bg-white border border-slate-200 p-5 animate-pulse space-y-3"
            >
              <div className="h-5 w-2/3 bg-slate-200 rounded" />
              <div className="h-4 w-full bg-slate-100 rounded" />
              <div className="h-4 w-1/2 bg-slate-100 rounded" />
            </div>
          ))}
        </div>
      ) : subjects.length === 0 ? (
        <div className="bg-white rounded-2xl border border-dashed border-slate-300 p-10 text-center space-y-3">
          <div className="mx-auto h-12 w-12 rounded-2xl bg-indigo-50 text-indigo-600 flex items-center justify-center">
            <FolderKanban className="w-6 h-6" />
          </div>
          <h2 className="text-base font-semibold text-slate-900">
            {search.trim() ? "No matching subjects found" : "No subjects yet"}
          </h2>
          <p className="text-sm text-slate-500 max-w-md mx-auto">
            {search.trim()
              ? "Try a different search term or clear your filter."
              : "Create your first academic subject to start organizing lecture notes, photos, and PDFs."}
          </p>
          {!search.trim() && (
            <div className="pt-1">
              <button
                type="button"
                onClick={() => {
                  setEditingSubject(null);
                  setFormOpen(true);
                }}
                className="inline-flex items-center gap-2 rounded-xl bg-indigo-600 text-white px-4 py-2 text-sm font-medium hover:bg-indigo-700 cursor-pointer"
              >
                <Plus className="w-4 h-4" />
                <span>Create First Subject</span>
              </button>
            </div>
          )}
        </div>
      ) : (
        <div className="grid sm:grid-cols-2 lg:grid-cols-3 gap-4">
          {subjects.map((subject) => (
            <article
              key={subject.id}
              className="bg-white rounded-2xl border border-slate-200 shadow-xs hover:border-indigo-200 transition-colors p-5 flex flex-col justify-between gap-4"
            >
              <div className="space-y-2">
                <div className="flex items-start justify-between gap-2">
                  <Link
                    to={`/subjects/${subject.id}`}
                    className="text-base font-semibold text-slate-900 hover:text-indigo-600 line-clamp-1"
                  >
                    {subject.name}
                  </Link>
                  {subject.code && (
                    <span className="text-xs font-medium text-indigo-700 bg-indigo-50 px-2 py-0.5 rounded-md shrink-0">
                      {subject.code}
                    </span>
                  )}
                </div>

                <p className="text-sm text-slate-500 line-clamp-2 min-h-[2.5rem]">
                  {subject.description || "No description provided."}
                </p>
              </div>

              <div className="space-y-3 pt-2 border-t border-slate-100">
                <div className="flex items-center justify-between text-xs text-slate-600">
                  <span className="inline-flex items-center gap-1.5">
                    <Upload className="w-3.5 h-3.5 text-slate-400" />
                    {subject.file_count}{" "}
                    {subject.file_count === 1 ? "file" : "files"}
                  </span>
                  <span className="inline-flex items-center gap-1.5">
                    <FileText className="w-3.5 h-3.5 text-slate-400" />
                    {subject.pdf_count}{" "}
                    {subject.pdf_count === 1 ? "PDF" : "PDFs"}
                  </span>
                  <span className="text-slate-400">
                    {formatShortDate(subject.updated_at)}
                  </span>
                </div>

                <div className="flex items-center justify-between gap-2">
                  <Link
                    to={`/subjects/${subject.id}`}
                    className="text-xs font-medium text-indigo-600 hover:text-indigo-700"
                  >
                    Open subject &rarr;
                  </Link>
                  <div className="flex items-center gap-1">
                    <button
                      type="button"
                      onClick={() => setSharingSubject(subject)}
                      className="p-1.5 rounded-lg text-slate-500 hover:text-indigo-600 hover:bg-indigo-50 cursor-pointer"
                      aria-label={`Share ${subject.name}`}
                      title="Share subject"
                    >
                      <Share2 className="w-4 h-4" />
                    </button>
                    <button
                      type="button"
                      onClick={() => {
                        setEditingSubject(subject);
                        setFormOpen(true);
                      }}
                      className="p-1.5 rounded-lg text-slate-500 hover:text-indigo-600 hover:bg-indigo-50 cursor-pointer"
                      aria-label={`Edit ${subject.name}`}
                      title="Edit subject"
                    >
                      <Pencil className="w-4 h-4" />
                    </button>
                    <button
                      type="button"
                      onClick={() => setDeletingSubject(subject)}
                      className="p-1.5 rounded-lg text-slate-500 hover:text-rose-600 hover:bg-rose-50 cursor-pointer"
                      aria-label={`Delete ${subject.name}`}
                      title="Delete subject"
                    >
                      <Trash2 className="w-4 h-4" />
                    </button>
                  </div>
                </div>
              </div>
            </article>
          ))}
        </div>
      )}

      <SubjectFormModal
        isOpen={formOpen}
        initialSubject={editingSubject}
        onClose={() => setFormOpen(false)}
        onSubmit={handleSaveSubject}
      />

      <ConfirmDeleteModal
        isOpen={Boolean(deletingSubject)}
        title={`Delete "${deletingSubject?.name}"?`}
        message="This will permanently delete this subject along with any associated note records and consolidated PDFs. This action cannot be undone."
        confirmLabel="Delete subject"
        onClose={() => setDeletingSubject(null)}
        onConfirm={handleDeleteSubject}
      />

      <ShareModal
        isOpen={Boolean(sharingSubject)}
        resourceType="subject"
        resourceId={sharingSubject?.id}
        resourceName={sharingSubject?.name}
        onClose={() => setSharingSubject(null)}
      />
    </div>
  );
}
