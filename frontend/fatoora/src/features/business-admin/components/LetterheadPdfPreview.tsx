import { ChevronLeft, ChevronRight, RefreshCcw, TriangleAlert } from "lucide-react";
import { useEffect, useRef, useState } from "react";
import type { PDFDocumentLoadingTask, RenderTask } from "pdfjs-dist";
import PrototypeButton from "../../../workspace/components/PrototypeButton";

type Props = { url: string; page?: number; title: string };

export default function LetterheadPdfPreview({ url, page, title }: Props) {
  const canvasRef = useRef<HTMLCanvasElement>(null);
  const [state, setState] = useState<"loading" | "ready" | "error">("loading");
  const [currentPage, setCurrentPage] = useState(1);
  const [pageCount, setPageCount] = useState(0);
  const selectedPage = page ?? currentPage;

  useEffect(() => {
    let active = true;
    let loading: PDFDocumentLoadingTask | undefined;
    let rendering: RenderTask | undefined;
    setState("loading");
    void (async () => {
      try {
        // Only render authenticated local blobs. PDF actions/scripts never run:
        // there is no viewer, scripting manager, annotation layer or navigation.
        if (!url.startsWith("blob:")) throw new Error("Private PDF source required");
        const pdfjs = await import("pdfjs-dist");
        if (!active) return;
        const assets = `/pdfjs/${pdfjs.version}/`;
        pdfjs.GlobalWorkerOptions.workerSrc = `${assets}pdf.worker.js`;
        loading = pdfjs.getDocument({ url, enableXfa: false,
          cMapUrl: `${assets}cmaps/`, cMapPacked: true,
          standardFontDataUrl: `${assets}standard_fonts/`, wasmUrl: `${assets}wasm/` });
        const document = await loading.promise;
        if (!active) return;
        setPageCount(document.numPages);
        const sheet = await document.getPage(selectedPage);
        const canvas = canvasRef.current;
        if (!active || !canvas) return;
        const natural = sheet.getViewport({ scale: 1 });
        const viewport = sheet.getViewport({ scale: 1100 / natural.width });
        if (!Number.isFinite(viewport.height) || viewport.height <= 0 || viewport.height > 5000) {
          throw new Error("PDF page dimensions exceed preview limits");
        }
        canvas.width = Math.ceil(viewport.width);
        canvas.height = Math.ceil(viewport.height);
        rendering = sheet.render({ canvas, viewport, annotationMode: pdfjs.AnnotationMode.DISABLE });
        await rendering.promise;
        if (active) setState("ready");
      } catch {
        if (active) setState("error");
      }
    })();
    return () => {
      active = false;
      rendering?.cancel();
      void loading?.destroy().catch(() => undefined);
    };
  }, [url, selectedPage]);

  return <div className="ui-v2-letterhead-pdf-preview" aria-label={title} aria-busy={state === "loading"}>
    {page === undefined && pageCount > 1 ? <div className="ui-v2-letterhead-pdf-preview__pages">
      <PrototypeButton iconOnly size="sm" aria-label="Previous PDF page" disabled={currentPage <= 1 || state === "loading"} onClick={() => setCurrentPage((value) => value - 1)}><ChevronLeft size={15} /></PrototypeButton>
      <span>Page {currentPage} of {pageCount}</span>
      <PrototypeButton iconOnly size="sm" aria-label="Next PDF page" disabled={currentPage >= pageCount || state === "loading"} onClick={() => setCurrentPage((value) => value + 1)}><ChevronRight size={15} /></PrototypeButton>
    </div> : null}
    <canvas ref={canvasRef} role="img" aria-label={title} hidden={state !== "ready"} />
    {state !== "ready" ? <div className="ui-v2-letterhead-pdf-preview__state" role={state === "error" ? "alert" : "status"}>
      {state === "loading" ? <RefreshCcw size={18} /> : <TriangleAlert size={18} />}
      <span>{state === "loading" ? "Loading PDF…" : "PDF preview could not load. Close and retry."}</span>
    </div> : null}
  </div>;
}
