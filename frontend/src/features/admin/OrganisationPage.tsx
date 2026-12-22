import { zodResolver } from "@hookform/resolvers/zod";
import { useEffect, useState } from "react";
import { useForm } from "react-hook-form";
import { z } from "zod";

import { apiClient } from "../../api/client";
import { StatusBanner } from "../../components/StatusBanner";
import { formatApiError } from "../../lib/errors";
import { useAuth } from "../auth/AuthContext";

const orgSchema = z.object({
  name: z.string().min(2, "Organisation name is required."),
  gstin: z
    .string()
    .trim()
    .transform((v) => v.replace(/\s+/g, "").toUpperCase())
    .pipe(z.string().length(15, "GSTIN must be 15 characters.")),
});

type OrgForm = z.infer<typeof orgSchema>;

export function OrganisationPage() {
  const { organisation, refetch } = useAuth();
  const [banner, setBanner] = useState<{ tone: "success" | "error"; message: string } | null>(null);
  const {
    register,
    handleSubmit,
    reset,
    formState: { errors, isSubmitting, isDirty },
  } = useForm<OrgForm>({
    resolver: zodResolver(orgSchema),
    defaultValues: {
      name: organisation?.name ?? "",
      gstin: organisation?.gstin ?? "",
    },
  });

  useEffect(() => {
    if (organisation) {
      reset({ name: organisation.name, gstin: organisation.gstin });
    }
  }, [organisation, reset]);

  const onSubmit = async (values: OrgForm) => {
    setBanner(null);
    const { error } = await apiClient.PATCH("/organisation", { body: values });
    if (error) {
      setBanner({ tone: "error", message: formatApiError(error, "Unable to save organisation.") });
      return;
    }
    await refetch();
    setBanner({ tone: "success", message: "Organisation updated." });
  };

  return (
    <div className="mx-auto max-w-xl space-y-6">
      <div>
        <h1 className="text-2xl font-bold text-slate-900">Organisation</h1>
        <p className="text-sm text-slate-600">
          Update your organisation name and GSTIN used for invoice validation (V10).
        </p>
      </div>

      <form
        className="space-y-4 rounded-lg border border-slate-200 bg-white p-6"
        onSubmit={(e) => void handleSubmit(onSubmit)(e)}
        noValidate
      >
        {banner && <StatusBanner tone={banner.tone} message={banner.message} />}

        <div>
          <label htmlFor="org-name" className="block text-sm font-medium text-slate-700">
            Organisation name
          </label>
          <input
            id="org-name"
            type="text"
            {...register("name")}
            className="mt-1 block w-full rounded-md border border-slate-300 px-3 py-2 text-sm focus:border-slate-900 focus:outline-none"
          />
          {errors.name && <p className="mt-1 text-xs text-red-600">{errors.name.message}</p>}
        </div>

        <div>
          <label htmlFor="org-gstin" className="block text-sm font-medium text-slate-700">
            GSTIN
          </label>
          <input
            id="org-gstin"
            type="text"
            {...register("gstin")}
            className="mt-1 block w-full rounded-md border border-slate-300 px-3 py-2 font-mono text-sm uppercase focus:border-slate-900 focus:outline-none"
          />
          {errors.gstin && <p className="mt-1 text-xs text-red-600">{errors.gstin.message}</p>}
        </div>

        <button
          type="submit"
          disabled={isSubmitting || !isDirty}
          className="rounded-md bg-slate-900 px-4 py-2 text-sm font-medium text-white hover:bg-slate-800 disabled:opacity-50"
        >
          {isSubmitting ? "Saving..." : "Save changes"}
        </button>
      </form>
    </div>
  );
}
