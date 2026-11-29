import { useEffect, useState } from 'react';
import { fetchDocumentFormats } from '../api/client';

export function useDocumentFormats() {
  const [formats, setFormats] = useState(['pdf']);
  useEffect(() => {
    const controller = new AbortController();
    fetchDocumentFormats(controller.signal).then(result => {
      if (!controller.signal.aborted) setFormats(result);
    }).catch(() => undefined);
    return () => controller.abort();
  }, []);
  const extension = (file: File) => file.name.split('.').pop()?.toLowerCase();
  return {
    accept: formats.map(format => `.${format}`).join(','),
    label: formats.map(format => format.toUpperCase()).join(', '),
    pdfOnly: formats.length === 1,
    allows: (file: File) => formats.includes(extension(file) ?? ''),
    isPdf: (file: File) => extension(file) === 'pdf',
  };
}
