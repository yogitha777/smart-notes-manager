import { useEffect, useState } from "react";
import { AlertCircle, X } from "lucide-react";

export default function SubjectFormModal({
  isOpen,
  initialSubject = null,
  onClose,
  onSubmit,
}) {
  const isEditing = Boolean(initialSubject);

  const [name, setName] = useState("");
  const [code, setCode] = useState("");
  const [description, setDescription] = useState("");
  const [error, setError] = useState("");
  const [submitting, setSubmitting] = useState(false);

  useEffect(() => {
    if (isOpen) {
      setName(initialSubject?.name || "");
      setCode(initialSubject?.code || "");
      setDescription(initialSubject?.description || "");
      setError("");
      setSubmitting(false);
    }
  }, [isOpen, initialSubject]);

  if (!isOpen) return null;

  const handleSubmit = async (e) => {
    e.preventDefault();
    setError("");

    const trimmedName = name.trim();
    if (!trimmedName) {
      setError("Subject name is required.");
      return;
    }

    setSubmitting(true);
    try {
      await onSubmit({
        name: trimmedName,
        code: code.trim() || null,
        description: description.trim() || null,
      });
      onClose();
    } catch (err) {
      setError(err.message || "Unable to save subject.");
    } finally {
      setSubmitting(false);
    }
  };

  return (
    <div
      className="fixed inset-0 z-50 flex items-center justify-center p-4 bg-slate-900/45"
      role="dialog"
      aria-modal="true"
      aria-labelledby="subject-modal-title"
    >
      <div className="w-full max-w-md bg-white rounded-2xl border border-slate-200 shadow-lg p-6 space-y-5">
        <div className="flex items-center justify-between">
          <h2
            id="subject-modal-title"
            className="text-lg font-semibold text-slate-900"
          >
            {isEditing ? "Edit Subject" : "Create New Subject"}
          </h2>
          <button
            type="button"
            onClick={onClose}
            className="p-1.5 rounded-lg text-slate-400 hover:text-slate-600 hover:bg-slate-100"
            aria-label="Close modal"
          >
            <X className="w-5 h-5" />
          </button>
        </div>

        <form onSubmit={handleSubmit} className="space-y-4" noValidate>
          {error && (
            <div
              role="alert"
              className="flex items-start gap-2.5 rounded-xl bg-rose-50 border border-rose-200 p-3 text-sm text-rose-800"
            >
              <AlertCircle className="w-4 h-4 mt-0.5 shrink-0" />
              <span>{error}</span>
            </div>
          )}

          <div>
            <label
              htmlFor="subject-name"
              className="block text-sm font-medium text-slate-700 mb-1.5"
            >
              Subject name <span className="text-rose-500">*</span>
            </label>
            <input
              id="subject-name"
              type="text"
              required
              maxLength={120}
              value={name}
              onChange={(e) => setName(e.target.value)}
              placeholder="e.g., Artificial Intelligence"
              className="w-full rounded-xl border border-slate-300 px-3.5 py-2.5 text-sm text-slate-900 placeholder:text-slate-400 focus:outline-none focus:ring-2 focus:ring-indigo-500 focus:border-indigo-500"
              autoFocus
            />
          </div>

          <div>
            <label
              htmlFor="subject-code"
              className="block text-sm font-medium text-slate-700 mb-1.5"
            >
              Course code <span className="text-slate-400 font-normal">(optional)</span>
            </label>
            <input
              id="subject-code"
              type="text"
              maxLength={40}
              value={code}
              onChange={(e) => setCode(e.target.value)}
              placeholder="e.g., CS-501"
              className="w-full rounded-xl border border-slate-300 px-3.5 py-2.5 text-sm text-slate-900 placeholder:text-slate-400 focus:outline-none focus:ring-2 focus:ring-indigo-500 focus:border-indigo-500"
            />
          </div>

          <div>
            <label
              htmlFor="subject-description"
              className="block text-sm font-medium text-slate-700 mb-1.5"
            >
              Description <span className="text-slate-400 font-normal">(optional)</span>
            </label>
            <textarea
              id="subject-description"
              rows={3}
              maxLength={1000}
              value={description}
              onChange={(e) => setDescription(e.target.value)}
              placeholder="Syllabus notes, instructor name, or exam focus..."
              className="w-full rounded-xl border border-slate-300 px-3.5 py-2.5 text-sm text-slate-900 placeholder:text-slate-400 focus:outline-none focus:ring-2 focus:ring-indigo-500 focus:border-indigo-500 resize-none"
            />
          </div>

          <div className="flex items-center justify-end gap-2.5 pt-2">
            <button
              type="button"
              onClick={onClose}
              disabled={submitting}
              className="rounded-xl border border-slate-200 px-4 py-2 text-sm font-medium text-slate-700 hover:bg-slate-50 cursor-pointer"
            >
              Cancel
            </button>
            <button
              type="submit"
              disabled={submitting}
              className="rounded-xl bg-indigo-600 text-white px-4 py-2 text-sm font-medium hover:bg-indigo-700 transition-colors disabled:opacity-60 cursor-pointer"
            >
              {submitting
                ? isEditing
                  ? "Saving..."
                  : "Creating..."
                : isEditing
                ? "Save changes"
                : "Create subject"}
            </button>
          </div>
        </form>
      </div>
    </div>
  );
}
