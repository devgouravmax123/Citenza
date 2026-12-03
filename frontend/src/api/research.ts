import { API_BASE_URL, apiFetch } from './client';
import type { SourceLocator } from '../types/query';

export const researchModes = [
  ['auto', 'Automatic'], ['question', 'Find evidence'], ['summary', 'Document summary'],
  ['deep_research', 'Deep research'], ['comparison', 'Compare documents'],
  ['claim_verification', 'Verify a claim'], ['contradictions', 'Investigate conflicts'],
  ['version_comparison', 'Compare versions'], ['extraction', 'Extract fields'],
  ['gaps', 'Research gaps'], ['report', 'Research report'],
  ['experimental', 'Experimental evidence discovery'],
] as const;
export type ResearchMode = typeof researchModes[number][0];
export type FieldKind = 'text' | 'entity' | 'date' | 'quantity' | 'definition' | 'requirement' | 'reference';

export interface ResearchScope {
  collection_id: string;
  workspace_id?: string;
}
export interface VersionRef {
  document_id: string;
  version_id: string;
}
export interface ResearchSource extends VersionRef {
  title: string;
  version_number: number;
  is_latest: boolean;
  sha256?: string | null;
}
export interface ResearchInput extends ResearchScope {
  mode: ResearchMode;
  objective: string;
  sources: VersionRef[];
  dimensions: string[];
  fields: { name: string; kind: FieldKind }[];
}
export interface ResearchEvidence extends VersionRef {
  id: string;
  excerpt: string;
  locator: SourceLocator;
  figure_region?: SourceLocator | null;
}
export interface ResearchFinding {
  id: string;
  step_id: string;
  status: string;
  label: string;
  note: string;
  version_id?: string | null;
  evidence_ids: string[];
  opposing_evidence_ids: string[];
  value?: string | null;
  original_unit?: string | null;
}
export interface ResearchResult extends ResearchScope {
  mode: ResearchMode;
  objective: string;
  status: 'complete' | 'partial' | 'insufficient';
  claim_outcome?: string | null;
  steps: { id: string; question: string }[];
  sources: ResearchSource[];
  findings: ResearchFinding[];
  evidence: ResearchEvidence[];
  limitations: string[];
  markdown?: string | null;
}

const base = API_BASE_URL + '/api/v1/research/v1';

async function request<T>(path: string, signal: AbortSignal, token?: string, body?: object): Promise<T> {
  const response = await apiFetch(base + path, {
    method: body ? 'POST' : 'GET', signal: AbortSignal.any([signal, AbortSignal.timeout(70_000)]), cache: 'no-store',
    headers: { ...(token && { Authorization: 'Bearer ' + token }), ...(body && { 'Content-Type': 'application/json' }) },
    ...(body && { body: JSON.stringify(body) }),
  });
  if (!response.ok) {
    const error = await response.json().catch(() => ({})) as { detail?: unknown };
    throw new Error(typeof error.detail === 'string' ? error.detail :
      response.status === 422 ? 'Review the objective, source selection and requested fields.' : 'Research is temporarily unavailable.');
  }
  return response.json() as Promise<T>;
}

export function fetchResearchStatus(signal: AbortSignal) {
  return request<{ enabled: boolean; experimental?: boolean }>('/status', signal);
}

export function fetchResearchSources(scope: ResearchScope, offset: number, token: string, signal: AbortSignal) {
  const query = new URLSearchParams({ collection_id: scope.collection_id, offset: String(offset) });
  if (scope.workspace_id) query.set('workspace_id', scope.workspace_id);
  return request<{ sources: ResearchSource[]; more: boolean }>('/sources?' + query, signal, token);
}

export function runResearch(input: ResearchInput, token: string, signal: AbortSignal) {
  return request<ResearchResult>('', signal, token, input);
}

export function validateResearch(result: ResearchResult, token: string, signal: AbortSignal) {
  return request<{ valid: boolean }>('/validate', signal, token, {
    collection_id: result.collection_id, workspace_id: result.workspace_id,
    historical: result.mode === 'version_comparison' || result.mode === 'contradictions',
    sources: result.sources.map(({ document_id, version_id }) => ({ document_id, version_id })),
  });
}
