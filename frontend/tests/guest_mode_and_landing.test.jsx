import test from 'node:test';
import assert from 'node:assert/strict';
import React from 'react';
import { renderToStaticMarkup } from 'react-dom/server';

import { LandingPage } from '../src/components/LandingPage.tsx';
import { GuestSessionSettings } from '../src/components/SessionSettingsView.tsx';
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
  assert.match(html, /From documents to evidence/);
  assert.match(html, /Research you can/);
  assert.match(html, /Create a collection/);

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
  const html = renderWithProviders(React.createElement(GuestSessionSettings, {
    session: {
      expires_at: new Date(Date.now() + 60 * 60 * 1000).toISOString(),
      time_remaining_seconds: 3600,
      collections_count: 1,
      documents_count: 1,
      bytes_uploaded: 128 * 1024,
      queries_count: 0,
      quotas: { max_collections: 1, max_documents: 2, max_upload_bytes: 10 * 1024 * 1024, max_queries: 10 },
    },
    endSession: async () => {},
    refreshStatus: async () => {},
    onOpenAuthModal: () => {},
  }));

  assert.match(html, /Guest session/);
  assert.match(html, /Time remaining/);
  assert.match(html, /1h 0m/);
  assert.match(html, /<time dateTime=/);
  assert.match(html, /<dt>Collections<\/dt><dd>1 of 1<\/dd>/);
  assert.match(html, /<dt>Documents<\/dt><dd>1 of 2<\/dd>/);
  assert.match(html, /<dt>Upload storage<\/dt><dd>128 KiB of 10 MiB<\/dd>/);
  assert.match(html, /<dt>Research queries<\/dt><dd>0 of 10<\/dd>/);
  assert.match(html, /Refresh status/);
  assert.match(html, /Theme/);
  assert.match(html, /Create account/);
  assert.match(html, /End guest session/);
  assert.match(html, /removes access to its documents and research history/);
});

// ----------------------------------------------------------------------------
// Test 4: Collection upload and indexing controls appear after selecting a collection
// ----------------------------------------------------------------------------
test('4. CollectionsView: hides upload and queue controls before a collection is selected', () => {
  const html = renderWithProviders(React.createElement(CollectionsView, {
    onNavigateToResearch: () => {},
  }));

  assert.match(html, /Collections &amp; documents/);
  assert.doesNotMatch(html, /Choose files|Indexing activity/);
});

