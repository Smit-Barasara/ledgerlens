import { useMemo, type ReactNode } from "react";
import { useQuery, useQueryClient } from "@tanstack/react-query";

import { apiClient } from "../../api/client";
import { AuthContext, type AuthContextValue } from "./AuthContext";

export function AuthProvider({ children }: { children: ReactNode }) {
  const queryClient = useQueryClient();

  const query = useQuery({
    queryKey: ["auth", "me"],
    queryFn: async () => {
      const { data, response } = await apiClient.GET("/auth/me");
      if (response.status === 401) return null;
      if (!data) throw new Error("Failed to load session.");
      return data;
    },
    retry: false,
    staleTime: 60_000,
  });

  const value = useMemo<AuthContextValue>(
    () => ({
      user: query.data?.user ?? null,
      organisation: query.data?.organisation ?? null,
      isLoading: query.isLoading,
      refetch: async () => {
        await queryClient.invalidateQueries({ queryKey: ["auth", "me"] });
      },
      logout: async () => {
        await apiClient.POST("/auth/logout");
        queryClient.setQueryData(["auth", "me"], null);
        queryClient.removeQueries({ predicate: (q) => q.queryKey[0] !== "auth" });
      },
    }),
    [query.data, query.isLoading, queryClient],
  );

  return <AuthContext.Provider value={value}>{children}</AuthContext.Provider>;
}
