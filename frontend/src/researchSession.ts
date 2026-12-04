import type { QueryRequest } from './types/query';

export interface ConversationTurn {
  question: string;
  collectionId: QueryRequest['collection_id'];
  documentIds: string[];
}

const contextual = /^(?:explain (?:this|that|it)\b|(?:what|which|why|how)\b.{0,90}\b(?:that|this|those|its|they|it|the previous)\b|compare (?:it|this|that)\b|which assumptions were used\b|tell me more\b)/i;
const documentScope = (request: QueryRequest) => request.document_ids ?? (request.document_id ? [request.document_id] : []);

export function followUpRequest(request: QueryRequest, earlier: ConversationTurn | undefined): QueryRequest {
  if (!earlier || earlier.collectionId !== request.collection_id || !contextual.test(request.query.trim())) return request;
  const currentIds = documentScope(request);
  if (earlier.documentIds.length !== currentIds.length || currentIds.some(id => !earlier.documentIds.includes(id))) return request;
  // Context is only an earlier user question. The server retrieves and verifies sources again.
  const previous = earlier.question.replace(/\s+/g, ' ').trim();
  const separator = '\nEarlier question: ';
  const room = 500 - request.query.length - separator.length;
  return {
    ...request,
    query: previous && room >= 16 ? request.query + separator + previous.slice(0, Math.min(room, 180)) : request.query,
  };
}

export function rememberQuestion(request: QueryRequest, question: string): ConversationTurn {
  return { question, collectionId: request.collection_id, documentIds: documentScope(request) };
}
