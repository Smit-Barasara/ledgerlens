import type { ProblemDetails } from "../api/schema";

export function formatApiError(error: unknown, fallback = "Something went wrong."): string {
  if (error && typeof error === "object") {
    const maybeProblem = error as Partial<ProblemDetails>;
    if (typeof maybeProblem.detail === "string" && maybeProblem.detail.length > 0) {
      return maybeProblem.detail;
    }
  }
  return fallback;
}
