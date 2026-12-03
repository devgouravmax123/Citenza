import { useId, useState } from 'react';
import { Icon } from './Icon';

const previewLimit = 220;

export function SourcePassage({ text, label }: { text: string; label: string }) {
  const [expanded, setExpanded] = useState(false);
  const passageId = useId();
  const labelId = useId();
  const reflowed = text.replace(/\s+/g, ' ').trim();
  const truncated = reflowed.length > previewLimit;
  const snippet = reflowed.slice(0, previewLimit);
  const preview = truncated ? `${snippet.replace(/\s+\S*$/, '').trimEnd()}…` : text;
  const hasFullPassage = truncated || /[\r\n]/.test(text);

  return (
    <div className="source-passage">
      <p className="source-passage-label" id={labelId}>{label}</p>
      <div id={passageId} className="source-passage-text" data-expanded={expanded || undefined}
        role={expanded ? 'region' : undefined} aria-labelledby={expanded ? labelId : undefined}
        tabIndex={expanded ? 0 : undefined}>
        <blockquote>{expanded ? text : preview}</blockquote>
      </div>
      {hasFullPassage && <button className="source-passage-toggle" type="button" aria-expanded={expanded}
        aria-controls={passageId} onClick={() => setExpanded(open => !open)}>
        {expanded ? 'Show less' : 'Read full passage'} <Icon name="down" size={15} />
      </button>}
    </div>
  );
}
