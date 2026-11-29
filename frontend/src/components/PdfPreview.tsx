import { useEffect, useRef, useState } from 'react';
import { downloadCollectionDocumentBlob, downloadGuestSource } from '../api/client';
import { Icon } from './Icon';

type PdfPreviewProps = {
  workspaceId?: string | null;
  collectionId: string;
  documentId: string;
  token: string;
  title: string;
  page: number;
  onClose: () => void;
};

export default function PdfPreview({ workspaceId, collectionId, documentId, token, title, page, onClose }: PdfPreviewProps) {
  const dialogRef = useRef<HTMLDialogElement>(null);
  const [state, setState] = useState<{ url?: string; error?: string }>({});
  useEffect(() => {
    const dialog = dialogRef.current;
    dialog?.showModal();
    const controller = new AbortController();
    let objectUrl: string | undefined;
    const download = workspaceId
      ? downloadCollectionDocumentBlob(workspaceId, collectionId, documentId, token, controller.signal)
      : downloadGuestSource(documentId, token, controller.signal);
    download
      .then(async file => {
        if (await file.slice(0, 5).text() !== '%PDF-') throw new Error('Invalid PDF');
        if (!controller.signal.aborted) {
          objectUrl = URL.createObjectURL(new Blob([file], { type: 'application/pdf' }));
          setState({ url: objectUrl });
        }
      })
      .catch(() => {
        if (!controller.signal.aborted) setState({ error: 'This PDF is unavailable. It may have been removed or your access may have changed.' });
      });
    return () => {
      controller.abort();
      if (objectUrl) URL.revokeObjectURL(objectUrl);
      if (dialog?.open) dialog.close();
    };
  }, [workspaceId, collectionId, documentId, token]);
  function closeDialog() {
    dialogRef.current?.close();
    onClose();
  }
  const citedPage = Number.isSafeInteger(page) && page > 0 ? page : 1;
  return <dialog className="pdf-dialog" ref={dialogRef} aria-labelledby="pdf-preview-title" onCancel={event => { event.preventDefault(); closeDialog(); }}
    onClick={event => { if (event.target === event.currentTarget) closeDialog(); }}>
    <div className="pdf-frame">
      <header><div><h2 id="pdf-preview-title">{title}</h2><p>Cited page {citedPage}</p></div>
        <button type="button" className="icon-button" aria-label="Close PDF preview" autoFocus onClick={closeDialog}><Icon name="close" /></button></header>
      {state.error ? <p role="alert" className="state-panel">{state.error}</p> : state.url
        ? <>
          <div className="pdf-actions">
            <a className="button button-outlined" href={state.url + '#page=' + citedPage} target="_blank" rel="noopener noreferrer">Open cited page <Icon name="external" size={15} /></a>
            <a className="button button-outlined" href={state.url} download="cited-document.pdf">Download PDF</a>
          </div>
          <iframe title={'PDF preview of ' + title} src={state.url + '#page=' + citedPage} />
        </>
        : <p role="status" className="state-panel">Loading authorized PDF…</p>}
    </div>
  </dialog>;
}
