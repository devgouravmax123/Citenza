import type { ValidatedExcerptItem, RegulatoryStatus } from '../types/query';
import { Icon } from './Icon';
import { SourcePassage } from './SourcePassage';

interface EvidenceCardProps {
  excerpt: ValidatedExcerptItem;
  isHistorical?: boolean;
  onPreview?: () => void;
}

const statusDescriptions: Record<RegulatoryStatus, { label: string; description: string }> = {
  ACTIVE_CURRENT: {
    label: 'Active / current',
    description: 'Supported by full baseline in indexed collection; no superseding edge found.',
  },
  PARTIALLY_AMENDED: {
    label: 'Partially amended',
    description: 'A specific provision or clause has been amended by a subsequent document.',
  },
  SUPERSEDED: {
    label: 'Superseded',
    description: 'Fully superseded or rescinded by a newer document in the collection.',
  },
  INFORMATIONAL: {
    label: 'Informational',
    description: 'Background or reference passage without operative mandate changes.',
  },
  UNRESOLVED: {
    label: 'Currency not resolved',
    description: 'Passage verified from collection; active legal or operational currency is not established beyond the indexed collection.',
  },
};

export function EvidenceCard({ excerpt, isHistorical = false, onPreview }: EvidenceCardProps) {
  const status = statusDescriptions[excerpt.regulatory_status];
  const location = excerpt.source_locator?.label || (excerpt.page_start
    ? excerpt.page_end && excerpt.page_end !== excerpt.page_start
      ? `Pages ${excerpt.page_start}–${excerpt.page_end}`
      : `Page ${excerpt.page_start}`
    : null);
  const edges = [...new Set(excerpt.applicable_edge_ids ?? [])];
  const locator = excerpt.source_locator;

  return (
    <article className="evidence-card">
      <div className="evidence-identity">
        <h3>{excerpt.title || 'Source document'}</h3>
        {(location || isHistorical) && <p className="source-note">{location}{location && isHistorical && ' · '}{isHistorical && 'Historical excerpt'}</p>}
      </div>
      <SourcePassage text={excerpt.excerpt_text} label="Verified excerpt" />
      {locator?.limitation && <p className="source-note">{locator.limitation}
        {locator.method === 'ocr' && locator.confidence != null && ` OCR confidence ${Math.round(locator.confidence)}%.`}</p>}
      <div className="evidence-actions">
        {onPreview && <button type="button" className="button button-outlined" onClick={onPreview}>
          <Icon name="source" size={16} /> Preview cited page
        </button>}
        <details className="evidence-details">
          <summary>Source details</summary>
          <dl>
            <dt>Status</dt><dd>{status?.label || excerpt.regulatory_status || 'Unknown'}</dd>
            {status && <dd>{status.description}</dd>}
            {excerpt.status_reason && <><dt>Rationale</dt><dd>{excerpt.status_reason}</dd></>}
            {excerpt.circular_number && <><dt>Document reference</dt><dd>{excerpt.circular_number}</dd></>}
            {excerpt.issue_date && <><dt>Issue date</dt><dd>{excerpt.issue_date}</dd></>}
            {!!excerpt.acting_document_ids?.length && <><dt>Acting documents</dt><dd>{excerpt.acting_document_ids.length}</dd></>}
            {!!edges.length && <><dt>Graph edges</dt><dd>{edges.join(', ')}</dd></>}
          </dl>
        </details>
      </div>
    </article>
  );
}
