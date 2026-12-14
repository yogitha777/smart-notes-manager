import { useState } from "react";
import { Link } from "react-router-dom";
import { AlertCircle, CheckCircle2, Mail } from "lucide-react";
import AuthLayout from "../components/AuthLayout";
import { authApi } from "../api/client";

export default function ForgotPasswordPage() {
  const [email, setEmail] = useState("");
  const [error, setError] = useState("");
  const [successMessage, setSuccessMessage] = useState("");
  const [devResetLink, setDevResetLink] = useState("");
  const [submitting, setSubmitting] = useState(false);

  const handleSubmit = async (e) => {
    e.preventDefault();
    setError("");
    setSuccessMessage("");
    setDevResetLink("");

    const trimmedEmail = email.trim();
    if (!trimmedEmail || !trimmedEmail.includes("@")) {
      setError("Please enter a valid email address.");
      return;
    }

    setSubmitting(true);
    try {
      const result = await authApi.forgotPassword(trimmedEmail);
      setSuccessMessage(result.message);
      if (result.dev_reset_link) {
        setDevResetLink(result.dev_reset_link);
      }
    } catch (err) {
      setError(err.message || "Unable to process password reset request.");
    } finally {
      setSubmitting(false);
    }
  };

  return (
    <AuthLayout
      title="Reset your password"
      subtitle="Enter your email to receive a single-use password reset link"
    >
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

        {successMessage && (
          <div className="space-y-3 rounded-xl bg-emerald-50 border border-emerald-200 p-3.5 text-sm text-emerald-800">
            <div className="flex items-start gap-2.5">
              <CheckCircle2 className="w-4 h-4 mt-0.5 shrink-0" />
              <span>{successMessage}</span>
            </div>
            {devResetLink && (
              <div className="rounded-lg bg-white border border-emerald-200 p-3 text-xs text-slate-700 space-y-1">
                <p className="font-semibold text-slate-900">
                  Local Development Reset Link (SMTP not configured):
                </p>
                <a
                  href={devResetLink}
                  className="text-indigo-600 hover:underline break-all block"
                >
                  {devResetLink}
                </a>
              </div>
            )}
          </div>
        )}

        <div>
          <label
            htmlFor="forgot-email"
            className="block text-sm font-medium text-slate-700 mb-1.5"
          >
            Email address
          </label>
          <div className="relative">
            <Mail className="w-4 h-4 text-slate-400 absolute left-3.5 top-1/2 -translate-y-1/2" />
            <input
              id="forgot-email"
              type="email"
              autoComplete="email"
              required
              value={email}
              onChange={(e) => setEmail(e.target.value)}
              placeholder="student@university.edu"
              className="w-full rounded-xl border border-slate-300 pl-10 pr-3.5 py-2.5 text-sm text-slate-900 placeholder:text-slate-400 focus:outline-none focus:ring-2 focus:ring-indigo-500 focus:border-indigo-500"
            />
          </div>
        </div>

        <button
          type="submit"
          disabled={submitting}
          className="w-full rounded-xl bg-indigo-600 text-white py-2.5 text-sm font-medium hover:bg-indigo-700 focus:outline-none focus:ring-2 focus:ring-indigo-500 focus:ring-offset-2 transition-colors disabled:opacity-60 cursor-pointer"
        >
          {submitting ? "Sending reset link..." : "Send reset link"}
        </button>
      </form>

      <p className="mt-6 text-center text-sm text-slate-600">
        Remembered your password?{" "}
        <Link
          to="/login"
          className="font-medium text-indigo-600 hover:text-indigo-700"
        >
          Back to sign in
        </Link>
      </p>
    </AuthLayout>
  );
}
