interface StatusBannerProps {
  tone: "error" | "success" | "info";
  message: string;
}

const STYLES: Record<StatusBannerProps["tone"], string> = {
  error: "border-red-200 bg-red-50 text-red-800",
  success: "border-emerald-200 bg-emerald-50 text-emerald-800",
  info: "border-slate-200 bg-slate-100 text-slate-800",
};

export function StatusBanner({ tone, message }: StatusBannerProps) {
  return (
    <div
      role={tone === "error" ? "alert" : "status"}
      className={`rounded-md border px-3 py-2 text-sm ${STYLES[tone]}`}
    >
      {message}
    </div>
  );
}
