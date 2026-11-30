import type { QueryRequest, QueryResponse } from './types/query';

export interface ConversationTurn {
  question: string;
  collectionId: QueryRequest['collection_id'];
  documentId?: string;
}

const contextual = /^(?:explain (?:this|that|it)\b|(?:what|which|why|how)\b.{0,90}\b(?:that|this|those|its|they|it|the previous)\b|compare (?:it|this|that)\b|which assumptions were used\b|tell me more\b)/i;
const singleSourceReference = /\b(?:this|that|it|its|the previous)\b/i;

export function followUpRequest(request: QueryRequest, earlier: ConversationTurn | undefined): QueryRequest {
  if (!earlier || earlier.collectionId !== request.collection_id || !contextual.test(request.query.trim())) return request;
  // Context is only an earlier user question. The server retrieves and verifies sources again.
  const previous = earlier.question.replace(/\s+/g, ' ').trim();
  const separator = '\nEarlier question: ';
  const room = 500 - request.query.length - separator.length;
  const docId = request.document_id || (singleSourceReference.test(request.query) && !/^compare\b/i.test(request.query)
    ? earlier.documentId : undefined);
  return {
    ...request,
    query: previous && room >= 16 ? request.query + separator + previous.slice(0, Math.min(room, 180)) : request.query,
    ...(docId && { document_id: docId }),
  };
}

export function rememberQuestion(request: QueryRequest, question: string, response: QueryResponse): ConversationTurn {
  const ids = [...new Set(response.verified_excerpts?.map(item => item.document_id).filter(Boolean))];
  return { question, collectionId: request.collection_id, documentId: ids.length === 1 ? ids[0] : undefined };
}
