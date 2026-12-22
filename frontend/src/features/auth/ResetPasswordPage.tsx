import { zodResolver } from "@hookform/resolvers/zod";
import { useState } from "react";
import { useForm } from "react-hook-form";
import { Link, useParams } from "react-router-dom";
import { z } from "zod";

import { apiClient } from "../../api/client";
import { StatusBanner } from "../../components/StatusBanner";
import { formatApiError } from "../../lib/errors";

const requestSchema = z.object({
  email: z.string().email("Enter a valid email address."),
});

const confirmSchema = z.object({
  password: z.string().min(12, "Password must be at least 12 characters."),
});

export function ResetPasswordPage() {
  const { token } = useParams();
  const isRequestMode = !token || token === "request";
  const [status, setStatus] = useState<{ tone: "success" | "error"; message: string } | null>(null);

  const reqForm = useForm<z.infer<typeof requestSchema>>({
    resolver: zodResolver(requestSchema),
  });
  const confirmForm = useForm<z.infer<typeof confirmSchema>>({
    resolver: zodResolver(confirmSchema),
  });

  const handleRequest = async (values: z.infer<typeof requestSchema>) => {
    setStatus(null);
    await apiClient.POST("/auth/password-reset", { body: values });
    setStatus({
      tone: "success",
      message: "If an account exists for that email, a reset link has been sent.",
    });
  };

  const handleConfirm = async (values: z.infer<typeof confirmSchema>) => {
    if (!token) return;
    setStatus(null);
    const { error } = await apiClient.POST("/auth/password-reset/confirm", {
      body: { token, password: values.password },
    });
    if (error) {
      setStatus({ tone: "error", message: formatApiError(error, "Unable to reset password.") });
      return;
    }
    setStatus({ tone: "success", message: "Password updated. You can now sign in." });
  };

  return (
    <div className="flex min-h-screen items-center justify-center bg-slate-50 px-4">
      <div className="w-full max-w-md rounded-lg border border-slate-200 bg-white p-8 shadow-sm">
        <h1 className="text-2xl font-bold text-slate-900">
          {isRequestMode ? "Reset password" : "Choose a new password"}
        </h1>

        <div className="mt-6 space-y-4">
          {status && <StatusBanner tone={status.tone} message={status.message} />}

          {isRequestMode ? (
            <form
              className="space-y-4"
              onSubmit={(e) => void reqForm.handleSubmit(handleRequest)(e)}
              noValidate
            >
              <div>
                <label htmlFor="email" className="block text-sm font-medium text-slate-700">
                  Account email
                </label>
                <input
                  id="email"
                  type="email"
                  {...reqForm.register("email")}
                  className="mt-1 block w-full rounded-md border border-slate-300 px-3 py-2 text-sm focus:border-slate-900 focus:outline-none"
                />
                {reqForm.formState.errors.email && (
                  <p className="mt-1 text-xs text-red-600">
                    {reqForm.formState.errors.email.message}
                  </p>
                )}
              </div>
              <button
                type="submit"
                disabled={reqForm.formState.isSubmitting}
                className="w-full rounded-md bg-slate-900 px-4 py-2 text-sm font-medium text-white hover:bg-slate-800 disabled:opacity-50"
              >
                Send reset link
              </button>
            </form>
          ) : (
            <form
              className="space-y-4"
              onSubmit={(e) => void confirmForm.handleSubmit(handleConfirm)(e)}
              noValidate
            >
              <div>
                <label htmlFor="password" className="block text-sm font-medium text-slate-700">
                  New password (12+ characters)
                </label>
                <input
                  id="password"
                  type="password"
                  autoComplete="new-password"
                  {...confirmForm.register("password")}
                  className="mt-1 block w-full rounded-md border border-slate-300 px-3 py-2 text-sm focus:border-slate-900 focus:outline-none"
                />
                {confirmForm.formState.errors.password && (
                  <p className="mt-1 text-xs text-red-600">
                    {confirmForm.formState.errors.password.message}
                  </p>
                )}
              </div>
              <button
                type="submit"
                disabled={confirmForm.formState.isSubmitting}
                className="w-full rounded-md bg-slate-900 px-4 py-2 text-sm font-medium text-white hover:bg-slate-800 disabled:opacity-50"
              >
                Update password
              </button>
            </form>
          )}
        </div>

        <p className="mt-6 text-center text-sm text-slate-600">
          <Link to="/login" className="hover:underline">
            Back to sign in
          </Link>
        </p>
      </div>
    </div>
  );
}
