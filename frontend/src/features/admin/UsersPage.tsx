import { zodResolver } from "@hookform/resolvers/zod";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { useState } from "react";
import { useForm } from "react-hook-form";
import { z } from "zod";

import { apiClient } from "../../api/client";
import type { Role, User } from "../../api/schema";
import { ConfirmDialog } from "../../components/ConfirmDialog";
import { StatusBanner } from "../../components/StatusBanner";
import { formatApiError } from "../../lib/errors";

const inviteSchema = z.object({
  email: z.string().email("Enter a valid email address."),
  role: z.enum(["admin", "reviewer", "viewer"]),
});

type InviteForm = z.infer<typeof inviteSchema>;

interface PendingChange {
  user: User;
  role?: Role;
  active?: boolean;
  label: string;
}

export function UsersPage() {
  const queryClient = useQueryClient();
  const [banner, setBanner] = useState<{ tone: "success" | "error"; message: string } | null>(null);
  const [pending, setPending] = useState<PendingChange | null>(null);

  const usersQuery = useQuery({
    queryKey: ["admin", "users"],
    queryFn: async () => {
      const { data, error } = await apiClient.GET("/users", { params: { query: { limit: 100 } } });
      if (error || !data) {
        throw new Error(formatApiError(error, "Unable to load users."));
      }
      return data;
    },
  });

  const inviteForm = useForm<InviteForm>({
    resolver: zodResolver(inviteSchema),
    defaultValues: { role: "reviewer" },
  });

  const inviteMutation = useMutation({
    mutationFn: async (values: InviteForm) => {
      const { data, error } = await apiClient.POST("/users/invites", { body: values });
      if (error || !data) {
        throw new Error(formatApiError(error, "Unable to send invite."));
      }
      return data;
    },
    onSuccess: () => {
      setBanner({ tone: "success", message: "Invitation sent (expires in 72 hours)." });
      inviteForm.reset({ email: "", role: "reviewer" });
    },
    onError: (err: Error) => setBanner({ tone: "error", message: err.message }),
  });

  const updateMutation = useMutation({
    mutationFn: async (change: PendingChange) => {
      const { data, error } = await apiClient.PATCH("/users/{user_id}", {
        params: { path: { user_id: change.user.id } },
        body: {
          ...(change.role !== undefined ? { role: change.role } : {}),
          ...(change.active !== undefined ? { active: change.active } : {}),
        },
      });
      if (error || !data) {
        throw new Error(formatApiError(error, "Unable to update user."));
      }
      return data;
    },
    onSuccess: () => {
      setBanner({ tone: "success", message: "User updated." });
      setPending(null);
      void queryClient.invalidateQueries({ queryKey: ["admin", "users"] });
    },
    onError: (err: Error) => {
      setPending(null);
      setBanner({ tone: "error", message: err.message });
    },
  });

  return (
    <div className="mx-auto max-w-4xl space-y-6">
      <div>
        <h1 className="text-2xl font-bold text-slate-900">Users</h1>
        <p className="text-sm text-slate-600">Invite teammates and manage organisation roles.</p>
      </div>

      {banner && <StatusBanner tone={banner.tone} message={banner.message} />}

      <section className="rounded-lg border border-slate-200 bg-white p-5">
        <h2 className="text-sm font-semibold text-slate-900">Invite user</h2>
        <form
          className="mt-3 flex flex-wrap items-end gap-3"
          onSubmit={(e) => void inviteForm.handleSubmit((v) => inviteMutation.mutate(v))(e)}
          noValidate
        >
          <div className="flex-1 min-w-52">
            <label htmlFor="invite-email" className="block text-xs font-medium text-slate-700">
              Email
            </label>
            <input
              id="invite-email"
              type="email"
              {...inviteForm.register("email")}
              className="mt-1 block w-full rounded-md border border-slate-300 px-3 py-1.5 text-sm focus:border-slate-900 focus:outline-none"
            />
            {inviteForm.formState.errors.email && (
              <p className="mt-1 text-xs text-red-600">
                {inviteForm.formState.errors.email.message}
              </p>
            )}
          </div>
          <div>
            <label htmlFor="invite-role" className="block text-xs font-medium text-slate-700">
              Role
            </label>
            <select
              id="invite-role"
              {...inviteForm.register("role")}
              className="mt-1 block rounded-md border border-slate-300 px-3 py-1.5 text-sm focus:border-slate-900 focus:outline-none"
            >
              <option value="reviewer">Reviewer</option>
              <option value="viewer">Viewer</option>
              <option value="admin">Admin</option>
            </select>
          </div>
          <button
            type="submit"
            disabled={inviteMutation.isPending}
            className="rounded-md bg-slate-900 px-4 py-1.5 text-sm font-medium text-white hover:bg-slate-800 disabled:opacity-50"
          >
            {inviteMutation.isPending ? "Sending..." : "Send invite"}
          </button>
        </form>
      </section>

      <section className="rounded-lg border border-slate-200 bg-white">
        {usersQuery.isLoading ? (
          <div className="p-6 text-sm text-slate-500">Loading users...</div>
        ) : usersQuery.isError ? (
          <div className="p-6">
            <StatusBanner tone="error" message={usersQuery.error.message} />
          </div>
        ) : usersQuery.data && usersQuery.data.items.length === 0 ? (
          <div className="p-6 text-sm text-slate-500">No users found.</div>
        ) : (
          <div className="overflow-x-auto">
            <table className="w-full text-left text-sm">
              <thead className="border-b border-slate-200 bg-slate-50 text-xs uppercase text-slate-500">
                <tr>
                  <th className="px-4 py-3">Name</th>
                  <th className="px-4 py-3">Email</th>
                  <th className="px-4 py-3">Role</th>
                  <th className="px-4 py-3">Status</th>
                  <th className="px-4 py-3 text-right">Actions</th>
                </tr>
              </thead>
              <tbody className="divide-y divide-slate-100">
                {usersQuery.data?.items.map((u) => (
                  <tr key={u.id}>
                    <td className="px-4 py-3 font-medium text-slate-900">{u.name}</td>
                    <td className="px-4 py-3 text-slate-600">{u.email}</td>
                    <td className="px-4 py-3">
                      <select
                        aria-label={`Role for ${u.name}`}
                        value={u.role}
                        onChange={(e) => {
                          const nextRole = e.target.value as Role;
                          setPending({
                            user: u,
                            role: nextRole,
                            label: `Change ${u.name}'s role from ${u.role} to ${nextRole}?`,
                          });
                        }}
                        className="rounded-md border border-slate-300 px-2 py-1 text-xs"
                      >
                        <option value="admin">Admin</option>
                        <option value="reviewer">Reviewer</option>
                        <option value="viewer">Viewer</option>
                      </select>
                    </td>
                    <td className="px-4 py-3">
                      <span
                        className={`inline-block rounded-full px-2 py-0.5 text-xs font-medium ${
                          u.active
                            ? "bg-emerald-50 text-emerald-700"
                            : "bg-slate-100 text-slate-600"
                        }`}
                      >
                        {u.active ? "Active" : "Inactive"}
                      </span>
                    </td>
                    <td className="px-4 py-3 text-right">
                      <button
                        type="button"
                        onClick={() =>
                          setPending({
                            user: u,
                            active: !u.active,
                            label: `${u.active ? "Deactivate" : "Reactivate"} ${u.name}?`,
                          })
                        }
                        className="text-xs font-medium text-slate-700 hover:text-slate-900 hover:underline"
                      >
                        {u.active ? "Deactivate" : "Reactivate"}
                      </button>
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        )}
      </section>

      <ConfirmDialog
        open={pending !== null}
        title="Confirm change"
        description={pending?.label ?? ""}
        confirmLabel="Confirm"
        busy={updateMutation.isPending}
        onCancel={() => setPending(null)}
        onConfirm={() => {
          if (pending) updateMutation.mutate(pending);
        }}
      />
    </div>
  );
}
