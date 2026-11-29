import test from 'node:test';
import assert from 'node:assert/strict';
import React from 'react';
import { renderToStaticMarkup } from 'react-dom/server';

import { LandingPage } from '../src/components/LandingPage.tsx';
import { SessionSettingsView } from '../src/components/SessionSettingsView.tsx';
import { CollectionsView } from '../src/components/CollectionsView.tsx';
import { AuthProvider } from '../src/context/AuthContext.tsx';
import { WorkspaceProvider } from '../src/context/WorkspaceContext.tsx';
import {
  initiateGuestSession,
  fetchGuestSessionStatus,
  terminateGuestSession,
  createGuestCollection,
  uploadGuestDocument,
  fetchGuestHistory,
  recordGuestQuery,
} from '../src/api/client.ts';

// Helper to mock global fetch
function createMockFetch(resolver) {
  return async (url, options) => {
    const res = await resolver(url, options);
    return {
      ok: res.ok !== undefined ? res.ok : true,
      status: res.status || 200,
      statusText: res.statusText || 'OK',
      json: async () => res.data,
      text: async () => JSON.stringify(res.data),
    };
  };
}

function renderWithProviders(element) {
  return renderToStaticMarkup(
    React.createElement(
      AuthProvider,
      null,
      React.createElement(WorkspaceProvider, null, element)
    )
  );
}

// ----------------------------------------------------------------------------
// Test 1: LandingPage renders neutral SaaS branding, headline, and 3 primary CTAs
// ----------------------------------------------------------------------------
test('1. LandingPage: renders neutral branding, headline, and Sign In / Sign Up / Guest CTAs', () => {
  const html = renderWithProviders(React.createElement(LandingPage, {}));

  // Citenza product identity
  assert.match(html, /Citenza/);
  assert.match(html, /Document-grounded research/);
  assert.match(html, /Research you can/);
  assert.match(html, /Organize PDFs into collections/);

  // 3 Primary Entry CTAs
  assert.match(html, /Sign In/);
  assert.match(html, /Sign Up/);
  assert.match(html, /Continue as Guest/);

  assert.match(html, /Research across sources/);
  assert.match(html, /Inspect the evidence/);
  assert.match(html, /Temporary guest access with upload and query limits/);
  assert.doesNotMatch(html, /Research example|Sample document|Operations handbook/);

  // Must NOT show internal dashboard tables or public collections automatically
  assert.doesNotMatch(html, /Active Workspace/);
  assert.doesNotMatch(html, /sebi_cscrf/);
});

// ----------------------------------------------------------------------------
// Test 2: Ephemeral Guest Session API Client calls
// ----------------------------------------------------------------------------
test('2. Guest API Client: initiate, status, terminate, collections, upload, and history', async () => {
  const originalFetch = global.fetch;

  let capturedRequests = [];
  global.fetch = createMockFetch((url, options) => {
    capturedRequests.push({ url, options });
    if (url.includes('/api/v1/guest/session/terminate')) {
      return {
        ok: true,
        data: {
          session_id: 'test-guest-session',
          is_active: false,
          cleaned_up: true,
          deleted_documents_count: 2,
          deleted_bytes: 524288,
          message: 'Guest session terminated and all ephemeral storage purged.',
        },
      };
    }
    if (url.includes('/api/v1/guest/session') && options?.method === 'GET') {
      return {
        ok: true,
        data: {
          session_id: 'test-guest-session',
          is_active: true,
          expires_at: '2026-11-09T00:00:00Z',
          time_remaining_seconds: 86400,
          collections_count: 1,
          documents_count: 2,
          bytes_uploaded: 524288,
          queries_count: 3,
          quotas: {
            max_collections: 1,
            max_documents: 2,
            max_upload_bytes: 10485760,
            max_queries: 10,
            ttl_hours: 24,
          },
        },
      };
    }
    if (url.includes('/api/v1/guest/session')) {
      return {
        ok: true,
        data: {
          session_id: 'test-guest-session',
          token: 'guest-jwt-token-12345',
          expires_at: '2026-11-09T00:00:00Z',
          quotas: {
            max_collections: 1,
            max_documents: 2,
            max_upload_bytes: 10485760,
            max_queries: 10,
            ttl_hours: 24,
          },
        },
      };
    }
    if (url.includes('/api/v1/guest/collections')) {
      return {
        ok: true,
        data: {
          id: 'guest-col-1',
          name: 'Temporary FinOps',
          description: 'Guest sandbox collection',
          policy_name: 'general_static',
          created_at: '2026-11-08T00:00:00Z',
          is_temporary: true,
        },
      };
    }
    if (url.includes('/api/v1/guest/history/record')) {
      return {
        ok: true,
        data: { status: 'recorded', id: 'rec-123' },
      };
    }
    if (url.includes('/api/v1/guest/history')) {
      return {
        ok: true,
        data: {
          items: [
            {
              id: 'rec-123',
              query_text: 'What are the FinOps rules?',
              collection_id: 'guest-col-1',
              disposition: 'VERIFIED_HISTORICAL_EXCERPTS',
              answer_text: 'Cloud FinOps retention requires daily snapshot lifecycle.',
              created_at: '2026-11-08T00:00:00Z',
              citations_count: 1,
            },
          ],
          total: 1,
        },
      };
    }
    return { ok: true, data: {} };
  });

  try {
    // 1. Initiate session
    const initRes = await initiateGuestSession();
    assert.strictEqual(initRes.session_id, 'test-guest-session');
    assert.strictEqual(initRes.token, 'guest-jwt-token-12345');
    assert.strictEqual(initRes.quotas.max_collections, 1);
    assert.strictEqual(initRes.quotas.max_documents, 2);

    // 2. Fetch session status
    const statusRes = await fetchGuestSessionStatus('guest-jwt-token-12345');
    assert.strictEqual(statusRes.is_active, true);
    assert.strictEqual(statusRes.queries_count, 3);

    // 3. Create collection
    const colRes = await createGuestCollection('Temporary FinOps', 'Guest sandbox', 'guest-jwt-token-12345');
    assert.strictEqual(colRes.id, 'guest-col-1');
    assert.strictEqual(colRes.is_temporary, true);

    // 4. Record query history
    const recRes = await recordGuestQuery('What are the FinOps rules?', 'guest-col-1', 'VERIFIED_HISTORICAL_EXCERPTS', 'Answer text', 1, 'guest-jwt-token-12345');
    assert.strictEqual(recRes.status, 'recorded');

    // 5. Fetch guest history
    const histRes = await fetchGuestHistory('guest-jwt-token-12345');
    assert.strictEqual(histRes.total, 1);
    assert.strictEqual(histRes.items[0].query_text, 'What are the FinOps rules?');

    // 6. Terminate session
    const termRes = await terminateGuestSession('guest-jwt-token-12345');
    assert.strictEqual(termRes.cleaned_up, true);
    assert.strictEqual(termRes.deleted_documents_count, 2);
  } finally {
    global.fetch = originalFetch;
  }
});

// ----------------------------------------------------------------------------
// Test 3: SessionSettingsView renders quotas and deletion controls in Guest Mode
// ----------------------------------------------------------------------------
test('3. SessionSettingsView: shows guest quotas, expiry and the cleanup action', () => {
  const html = renderWithProviders(React.createElement(SessionSettingsView, {}));

  // Guest Mode Ephemeral notice
  assert.match(html, /Temporary guest access/);
  assert.match(html, /Guest Session &amp; Data Deletion/);
  assert.match(html, /Time remaining before access ends/);

  // Quotas meters
  assert.match(html, /Collections/);
  assert.match(html, /PDF Documents/);
  assert.match(html, /Upload Capacity/);
  assert.match(html, /Queries/);

  // Zero Permanent Storage Guarantee
  assert.match(html, /Ephemeral Session Policy/);
  assert.match(html, /All documents, metadata, indexes, and queries generated during this guest session are kept in an isolated temporary partition\./);

  // Purge Action
  assert.match(html, /End guest session/);
  assert.match(html, /Upload your documents again in your new workspace/);
});

// ----------------------------------------------------------------------------
// Test 4: Ingestion Reality Guard on CollectionsView
// ----------------------------------------------------------------------------
test('4. CollectionsView: renders Free-Tier Ingestion Reality Guard and accurate queue status', () => {
  const html = renderWithProviders(React.createElement(CollectionsView, {
    onNavigateToResearch: () => {},
  }));

  assert.match(html, /Publishing schedule/);
  assert.match(html, /queued for background indexing/);
  assert.match(html, /worker normally runs every four hours/);
  assert.match(html, /Search becomes available when the worker publishes the index/);
});

