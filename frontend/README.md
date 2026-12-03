# Frontend — Citenza Document Intelligence Platform

React 19 + TypeScript + Vite + Tailwind CSS interface for Citenza: Your documents. Verified answers.

## Prerequisites
- Node.js `v20+` / npm `10+`
- FastAPI backend running at `http://127.0.0.1:8000` with the current database migrations applied

## Local Development Setup

1. **Install dependencies:**
   ```bash
   npm install
   ```

2. **Configure environment (Optional):**
   Copy `.env.example` to `.env` if a custom backend URL is desired:
   ```bash
   cp .env.example .env
   ```
   *Configured variables:*
   - `VITE_API_BASE_URL`: Base URL for the FastAPI backend (defaults to `http://127.0.0.1:8000` if omitted).

3. **Start the development server:**
   ```bash
   npm run dev
   ```
   The application will be accessible at `http://localhost:5173`.

4. **Run frontend tests:**
   ```bash
   npm test
   ```
   Executes the frontend unit and component tests.

5. **Build production bundle:**
   ```bash
   npm run build
   ```
   Type-checks via `tsc -b` and builds production assets into `dist/`.

---

## Workspace workflows

### 1. Authentication & Session State
- **Guest access**: A temporary guest workspace starts empty. Create a collection and upload documents to try research within the session limits.
- **Sign In / Sign Up**: Click "Sign In" or "Sign Up" in the header to open the auth modal. Passwords require at least 8 characters.
- **Session Restoration**: Authenticated sessions are restored via `GET /api/v1/auth/me`. If a token expires or becomes invalid, local session state is cleared cleanly.
- **Logout**: Discards client-side tokens and notifies `POST /api/v1/auth/logout`.

### 2. Workspaces & Roles
- **Workspace Selector**: Located in the top header. Shows the active workspace name, slug, and the caller's role (`owner`, `admin`, `member`, `viewer`).
- **Create Workspace**: Authorized users can create new workspaces by specifying name, slug, and description.
- **Manage Workspace**: Modal providing:
  - **Members Tab**: Lists members with email, full name, role, and joined date. Owners and Admins can invite new members by registered email or remove existing members (owners cannot be removed).
  - **Collections Tab**: Lists private collections in the selected workspace and allows owners/admins to create new private collections.

### 3. Collection Selection & Querying
- The collection dropdown lists the collections available in the active workspace.
- Private collection queries automatically include the bearer token in the `Authorization` header.
- Answers, citations, and abstention reasons are rendered according to the collection's grounding policy.

### 4. Persistent Query History
- Open Research History from the sidebar to review saved questions.
- Shows chronological paginated past queries with disposition labels and verified excerpt counts.
- Click any past query to inspect stored answer text, summary narrative, and citations.
- "Run Query Again" allows replaying any historical query directly into the search interface.
- Anonymous users see a friendly prompt to sign in.

---

## Known Limitations

1. **Stateless JWT Logout**: Backend tokens remain valid until expiration; client-side logout clears local tokens immediately.
2. **Private Document Ingestion**: Files uploaded from Collections & Documents become searchable after the background worker publishes the index.
3. **In-Memory Rate Limiting**: The public query endpoint is rate-limited per backend instance.
