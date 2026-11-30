import type { ResearchResult } from './api/research';

const oneLine = (value: string) => value.replace(/\s+/g, ' ').trim();
const markdownLiteral = (value: string) => oneLine(value).replaceAll('&', '&amp;').replaceAll('<', '&lt;').replaceAll('>', '&gt;')
  .replace(/[\\`*_{}\[\]()#!|+~.\-]/g, '\\$&');
const status = (value: string) => value.replaceAll('_', ' ');

export function researchExport(result: ResearchResult, format: 'txt' | 'md'): string {
  const mark = format === 'md';
  if (mark && result.markdown) return result.markdown;
  const literal = mark ? markdownLiteral : oneLine;
  const heading = (value: string) => mark ? '## ' + value : value;
  const title = mark ? '# Citenza research' : 'Citenza research';
  const numbers = new Map(result.evidence.map((entry, index) => [entry.id, index + 1]));
  const sources = new Map(result.sources.map(source => [source.version_id, source]));
  const lines = [title, '', heading('Objective'), '', literal(result.objective || 'Selected documents'), '',
    'Result · ' + status(result.status), '', heading('Findings'), ''];
  for (const step of result.steps) {
    lines.push(literal(step.question));
    for (const finding of result.findings.filter(item => item.step_id === step.id)) {
      const ids = [...finding.evidence_ids, ...finding.opposing_evidence_ids];
      const refs = ids.flatMap(id => numbers.has(id) ? ['[' + numbers.get(id) + ']'] : []);
      const unit = finding.original_unit;
      const value = finding.value && (unit && !finding.value.toLowerCase().endsWith(unit.toLowerCase())
        ? `${finding.value} ${unit}` : finding.value);
      const version = finding.version_id ? sources.get(finding.version_id) : undefined;
      const label = version ? `${finding.label} · ${version.title} (version ${version.version_number})` : finding.label;
      lines.push('- ' + [literal(label), status(finding.status), value && literal(value), finding.note && literal(finding.note), refs.join(' ')]
        .filter(Boolean).join(' · '));
    }
    lines.push('');
  }
  lines.push(heading('Limitations and open questions'), '', ...result.limitations.map(item => '- ' + literal(item)),
    '', heading('Sources'), '');
  result.evidence.forEach((item, index) => {
    const source = sources.get(item.version_id);
    lines.push(`[${index + 1}] ${literal(source?.title || 'Source document')} · Version ${source?.version_number ?? 'unknown'} · ${literal(item.locator.label)}`,
      (mark ? '> ' : '') + literal(item.excerpt), '');
  });
  return lines.join('\n');
}

export function csvCell(value: unknown): string {
  const raw = String(value ?? '');
  const unpadded = raw.replace(/^[\s\u0000-\u0020\u200B-\u200F\u202A-\u202E\u2060\uFEFF]+/, '');
  const cell = /^[=+\-@＝＋－＠]/u.test(unpadded) || /^[\t\r\n]/.test(raw) ? "'" + raw : raw;
  return '"' + cell.replaceAll('"', '""') + '"';
}

export function researchCsv(result: ResearchResult): string {
  const source = new Map(result.sources.map(item => [item.version_id, item]));
  const ledger = new Map(result.evidence.map(item => [item.id, item]));
  const steps = new Map(result.steps.map(step => [step.id, step.question]));
  const rows: unknown[][] = [['Objective', 'Dimension or field', 'Document', 'Version', 'Status', 'Source value',
    'Unit', 'Source locators', 'Excerpts', 'Notes']];
  for (const finding of result.findings) {
    const doc = finding.version_id ? source.get(finding.version_id) : undefined;
    const refs = [...finding.evidence_ids, ...finding.opposing_evidence_ids].flatMap(id => ledger.get(id) ?? []);
    rows.push([result.objective, steps.get(finding.step_id), doc?.title, doc?.version_number, status(finding.status),
      finding.value, finding.original_unit,
      refs.map(item => `${source.get(item.version_id)?.title || 'Source document'} · ${item.locator.label}`).join('\n'),
      refs.map(item => item.excerpt).join('\n'), finding.note]);
  }
  return '\uFEFF' + rows.map(row => row.map(csvCell).join(',')).join('\r\n') + '\r\n';
}

export function exportFilename(objective: string, extension: 'md' | 'txt' | 'csv'): string {
  const name = objective.normalize('NFKD').toLowerCase().replace(/[^a-z0-9]+/g, '-').replace(/(^-+|-+$)/g, '').slice(0, 56);
  return 'citenza-' + (name || 'research') + '.' + extension;
}

export function downloadResearch(result: ResearchResult, format: 'txt' | 'md' | 'csv') {
  const content = format === 'csv' ? researchCsv(result) : researchExport(result, format);
  const url = URL.createObjectURL(new Blob([content], { type: format === 'csv' ? 'text/csv;charset=utf-8' : 'text/plain;charset=utf-8' }));
  const anchor = document.createElement('a');
  anchor.href = url;
  anchor.download = exportFilename(result.objective, format);
  anchor.click();
  setTimeout(() => URL.revokeObjectURL(url), 1000);
}
