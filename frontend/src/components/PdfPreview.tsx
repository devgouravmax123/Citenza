import { useEffect, useRef, useState } from 'react';
import { AnnotationMode, getDocument, GlobalWorkerOptions, type PDFDocumentProxy, type RenderTask } from 'pdfjs-dist';
import workerUrl from 'pdfjs-dist/build/pdf.worker.min.mjs?url';
import { downloadCollectionDocumentBlob, downloadGuestSource } from '../api/client';
import { pdfBoxInPoints } from '../pdfGeometry';
import { Icon } from './Icon';
import { SourcePassage } from './SourcePassage';
import type { SourceLocator } from '../types/query';

GlobalWorkerOptions.workerSrc = workerUrl;

type PdfPreviewProps = {
  workspaceId?: string | null;
  collectionId: string;
  documentId: string;
  token: string;
  title: string;
  page: number;
  locator?: SourceLocator | null;
  checksum?: string | null;
  excerpt?: string;
  highlightDescription?: string;
  onClose: () => void;
};

const maxPreviewBytes = 30 * 1024 * 1024;

export default function PdfPreview({ workspaceId, collectionId, documentId, token, title, page,
  locator, checksum, excerpt, highlightDescription = 'Highlighted region from the indexed source.', onClose }: PdfPreviewProps) {
  const dialogRef = useRef<HTMLDialogElement>(null);
  const canvasRef = useRef<HTMLCanvasElement>(null);
  const citedPage = Number.isSafeInteger(page) && page > 0 ? page : 1;
  const [pageNumber, setPageNumber] = useState(citedPage);
  const [zoom, setZoom] = useState(1);
  const [state, setState] = useState<{ url?: string; pdf?: PDFDocumentProxy; error?: string; originalVerified?: boolean }>({});
  const [viewError, setViewError] = useState('');
  const [layingOut, setLayingOut] = useState(true);
  const [highlight, setHighlight] = useState<{ left: number; top: number; width: number; height: number }>();

  useEffect(() => {
    const dialog = dialogRef.current;
    const opener = document.activeElement;
    dialog?.showModal();
    return () => {
      if (dialog?.open) dialog.close();
      if (opener instanceof HTMLElement && opener.isConnected) opener.focus();
    };
  }, []);

  useEffect(() => {
    const controller = new AbortController();
    const { signal } = controller;
    let objectUrl: string | undefined;
    let loading: ReturnType<typeof getDocument> | undefined;
    const pinned = typeof checksum === 'string' && /^[a-f\d]{64}$/i.test(checksum) ? checksum.toLowerCase() : null;
    async function load() {
      const file = workspaceId
        ? await downloadCollectionDocumentBlob(workspaceId, collectionId, documentId, token, signal)
        : await downloadGuestSource(documentId, token, signal);
      if (signal.aborted) return;
      if (file.size > maxPreviewBytes || await file.slice(0, 5).text() !== '%PDF-') throw new Error('Invalid preview.');
      const bytes = await file.arrayBuffer();
      if (pinned) {
        const digest = Array.from(new Uint8Array(await crypto.subtle.digest('SHA-256', bytes)),
          value => value.toString(16).padStart(2, '0')).join('');
        if (digest !== pinned) {
          if (!signal.aborted) setState({ error: 'The stored original does not match this cited version. Use the extracted citation to inspect the evidence.' });
          return;
        }
      }
      if (signal.aborted) return;
      objectUrl = URL.createObjectURL(new Blob([file], { type: 'application/pdf' }));
      setState({ url: objectUrl, originalVerified: !!pinned });
      loading = getDocument({ data: bytes, enableXfa: false, useWasm: false, useSystemFonts: true,
        disableFontFace: true, maxImageSize: 8_000_000 });
      try {
        const pdf = await loading.promise;
        if (!signal.aborted) setState({ url: objectUrl, pdf, originalVerified: !!pinned });
      } catch {
        if (!signal.aborted) setViewError('This PDF could not be rendered in the preview. You can open the original.');
      }
    }
    void load().catch(() => {
      if (!signal.aborted) setState({ error: 'This PDF is unavailable. It may have been removed or your access may have changed.' });
    });
    return () => {
      controller.abort();
      void loading?.destroy().catch(() => {});
      if (objectUrl) URL.revokeObjectURL(objectUrl);
    };
  }, [workspaceId, collectionId, documentId, token, checksum]);

  useEffect(() => {
    const pdf = state.pdf;
    const canvas = canvasRef.current;
    if (!pdf || !canvas) return;
    let current = true;
    let rendering: RenderTask | undefined;
    setHighlight(undefined);
    setViewError('');
    setLayingOut(true);
    async function paint() {
      if (!pdf || !canvas) return;
      const original = await pdf.getPage(pageNumber);
      if (!current) return;
      const base = original.getViewport({ scale: 1 });
      const scale = Math.min(1.1 * zoom, 1600 / Math.max(base.width, base.height));
      const viewport = original.getViewport({ scale });
      if (!Number.isFinite(scale) || scale <= 0 || !viewport.width || !viewport.height) throw new Error('Invalid PDF page.');
      canvas.width = Math.ceil(viewport.width);
      canvas.height = Math.ceil(viewport.height);
      rendering = original.render({ canvas, viewport, annotationMode: AnnotationMode.DISABLE });
      await rendering.promise;
      if (!current) return;
      if (pageNumber === citedPage && state.originalVerified) {
        const box = pdfBoxInPoints(locator?.bbox, original.view);
        if (box) {
          const [x, y] = viewport.convertToViewportPoint(box[0], box[1]);
          const [z, w] = viewport.convertToViewportPoint(box[2], box[3]);
          setHighlight({ left: 100 * Math.min(x, z) / viewport.width, top: 100 * Math.min(y, w) / viewport.height,
            width: 100 * Math.abs(z - x) / viewport.width, height: 100 * Math.abs(w - y) / viewport.height });
        }
      }
      setLayingOut(false);
    }
    void paint().catch(() => {
      if (current) { setLayingOut(false); setViewError('This page is unavailable in the preview. Open the original to inspect it.'); }
    });
    return () => { current = false; rendering?.cancel(); };
  }, [state.pdf, state.originalVerified, pageNumber, citedPage, zoom, locator]);

  function closeDialog() {
    dialogRef.current?.close();
    onClose();
  }

  return <dialog className="pdf-dialog" ref={dialogRef} aria-labelledby="pdf-preview-title"
    onCancel={event => { event.preventDefault(); closeDialog(); }}
    onClick={event => { if (event.target === event.currentTarget) closeDialog(); }}>
    <div className="pdf-frame">
      <header><div><h2 id="pdf-preview-title">{title}</h2><p>Cited page {citedPage}</p></div>
        <button type="button" className="icon-button" aria-label="Close PDF preview" autoFocus onClick={closeDialog}><Icon name="close" /></button></header>
      {state.error ? <p role="alert" className="state-panel">{state.error}</p> : state.url ? <>
        <div className="pdf-actions">
          {state.pdf && <>
            <button className="button button-outlined" type="button" disabled={pageNumber <= 1} onClick={() => setPageNumber(pageNumber - 1)}>Previous page</button>
            <span className="pdf-page-count" aria-live="polite">Page {pageNumber} of {state.pdf.numPages}</span>
            <button className="button button-outlined" type="button" disabled={pageNumber >= state.pdf.numPages} onClick={() => setPageNumber(pageNumber + 1)}>Next page</button>
            <label className="pdf-zoom">Zoom<select value={zoom} onChange={event => setZoom(Number(event.target.value))}>
              <option value={0.75}>75%</option><option value={1}>100%</option><option value={1.25}>125%</option><option value={1.5}>150%</option>
            </select></label>
          </>}
          <a className="button button-outlined" href={state.url + '#page=' + citedPage} target="_blank" rel="noopener noreferrer">Open cited page <Icon name="external" size={15} /></a>
          <a className="button button-outlined" href={state.url} download="cited-document.pdf">Download PDF</a>
        </div>
        <div className="pdf-viewport" tabIndex={0} role="region" aria-label="Original PDF page">
          {viewError && <p role="status" className="state-panel">{viewError}</p>}
          {!viewError && (!state.pdf || layingOut) && <p role="status">Rendering original page…</p>}
          {state.pdf && <div className="pdf-sheet" hidden={!!viewError || layingOut}
            style={{ width: `${Math.round(100 * zoom)}%` }}>
            <canvas ref={canvasRef} role="img" aria-label={`Original PDF page ${pageNumber}`} />
            {highlight && <div className="pdf-highlight" aria-hidden="true" data-testid="pdf-evidence-highlight"
              style={{ left: highlight.left + '%', top: highlight.top + '%', width: highlight.width + '%', height: highlight.height + '%' }} />}
          </div>}
        </div>
      </> : <p role="status" className="state-panel">Loading authorized PDF…</p>}
      {excerpt && <div className="pdf-excerpt"><SourcePassage text={excerpt} label="Cited excerpt" />
        {state.pdf && !viewError && !layingOut && pageNumber === citedPage && <p>{highlight
          ? highlightDescription
          : 'The cited page is shown. Verified highlight coordinates are unavailable for this source.'}</p>}
      </div>}
    </div>
  </dialog>;
}
