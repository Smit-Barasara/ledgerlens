import { useEffect, useRef, useState } from "react";
import { GlobalWorkerOptions, getDocument } from "pdfjs-dist";
import pdfWorkerUrl from "pdfjs-dist/build/pdf.worker.min.mjs?url";

GlobalWorkerOptions.workerSrc = pdfWorkerUrl;

interface PdfPreviewProps {
  url: string;
  zoom: number;
  rotation: number;
  onPageCountChange?: (count: number) => void;
}

export function PdfPreview({ url, zoom, rotation, onPageCountChange }: PdfPreviewProps) {
  const canvasRef = useRef<HTMLCanvasElement | null>(null);
  const [pageNumber, setPageNumber] = useState(1);
  const [pageCount, setPageCount] = useState(1);
  const [error, setError] = useState("");

  useEffect(() => {
    setPageNumber(1);
    setError("");
  }, [url]);

  useEffect(() => {
    let cancelled = false;
    const loadingTask = getDocument({ url });

    void loadingTask.promise
      .then(async (document) => {
        if (cancelled) return;
        setPageCount(document.numPages);
        onPageCountChange?.(document.numPages);
        const safePageNumber = Math.min(pageNumber, document.numPages);
        if (safePageNumber !== pageNumber) setPageNumber(safePageNumber);
        const page = await document.getPage(safePageNumber);
        if (cancelled || !canvasRef.current) return;

        const baseViewport = page.getViewport({ scale: zoom, rotation });
        const canvas = canvasRef.current;
        const context = canvas.getContext("2d");
        if (!context) throw new Error("Canvas rendering is unavailable.");
        canvas.width = Math.ceil(baseViewport.width);
        canvas.height = Math.ceil(baseViewport.height);

        await page.render({ canvasContext: context, canvas, viewport: baseViewport }).promise;
      })
      .catch((cause: unknown) => {
        if (!cancelled) {
          setError(cause instanceof Error ? cause.message : "Unable to render PDF.");
        }
      });

    return () => {
      cancelled = true;
      void loadingTask.destroy();
    };
  }, [url, zoom, rotation, pageNumber, onPageCountChange]);

  if (error) {
    return <span className="text-sm text-red-700">{error}</span>;
  }

  return (
    <div className="flex flex-col items-center gap-2">
      <canvas ref={canvasRef} className="max-w-full rounded bg-white shadow" />
      {pageCount > 1 && (
        <div className="flex items-center gap-2 text-xs">
          <button
            type="button"
            disabled={pageNumber <= 1}
            onClick={() => setPageNumber((page) => Math.max(1, page - 1))}
            className="rounded border px-2 py-0.5 disabled:opacity-40"
          >
            Previous
          </button>
          <span>
            Page {pageNumber} of {pageCount}
          </span>
          <button
            type="button"
            disabled={pageNumber >= pageCount}
            onClick={() => setPageNumber((page) => Math.min(pageCount, page + 1))}
            className="rounded border px-2 py-0.5 disabled:opacity-40"
          >
            Next
          </button>
        </div>
      )}
    </div>
  );
}
