# Archive Nepal — Digital Collections (PRD)

## Original Problem Statement
Build an app that allows a signed-in user to create a Pinterest-like digital collection for Archive Nepal, sourcing images via live search against the Archive Nepal search API (https://archive-nepal.ent.us-central1.gcp.cloud.es.io/api/as/v1/engines/archive-nepal-engine/search.json). Admin must publish. Max 25 images per collection.

## User Choices
- Auth: Emergent-managed Google login
- Image source: Live search against Archive Nepal Elastic App Search API
- Workflow: Draft & submit flow with admin dashboard (approve/reject/unpublish)
- Admin email: monish.singh@archivenepal.org
- Public visitors: browse published collections
- Design: match archivenepal.org (heritage/parchment/terracotta serif aesthetic)

## Architecture
- Backend: FastAPI (/app/backend/server.py), MongoDB (collections: users, user_sessions, collections). Search proxied server-side with hidden API key (env: ARCHIVE_SEARCH_ENDPOINT, ARCHIVE_SEARCH_KEY, ADMIN_EMAILS).
- Auth: Emergent Google OAuth; session_token httpOnly cookie + Bearer fallback; UUID user_id pattern.
- Frontend: React + Tailwind + shadcn/ui. Pages: Home, SearchPage, MyCollections, CollectionEditor, CollectionDetailPublic, AdminDashboard, AuthCallback.

## Personas
- Visitor: browses published collections, searches archive.
- Curator (signed-in): creates boards, pins up to 25 archive images, submits for review.
- Admin (monish.singh@archivenepal.org): reviews, publishes, rejects with feedback, unpublishes.

## Core Requirements (static)
- Max 25 images per collection; no duplicates.
- Only admin can publish; draft → submitted → published/rejected lifecycle.
- Public sees only published collections.

## Implemented (2026-06-09)
- Google auth (session/cookie), RBAC admin via email allowlist.
- Live archive search proxy with masonry grid + pin-to-collection.
- Collections CRUD, add/remove items, cover auto-set, submit for review.
- Admin dashboard: approve/reject(note)/unpublish, review preview with lightbox.
- Public gallery + collection detail with lightbox.
- Verified: 12/12 backend tests pass, frontend flows pass (100%).

## Implemented (2026-06-09, iter 2-3)
- Per-item captions (editor textarea, shown on public board + lightbox).
- Drag-to-reorder images with position badges + reorder endpoint.
- Public curator profiles at /curator/:id.
- User photo uploads via Emergent Object Storage (POST /api/uploads, public GET /api/files/{path}), with required copyright consent enforced backend + frontend.
- Multi-photo upload (select several at once, per-file titles, shared consent, respects 25 cap).
- Share links: GET /api/collections/{id}/share serves Open Graph HTML (rich preview) + redirect; frontend Share button with native share, copy-link, and X/Facebook/WhatsApp. 26/26 backend tests pass.

## Backlog (P1/P2)
- P1: Per-item captions editing UI; reorder/drag items.
- P1: Categories/tag filtering on public gallery.
- P2: Collection likes/shares; curator profile pages.
- P2: Set CORS_ORIGINS to explicit frontend URL for credentialed requests hardening.
- P2: Split server.py into routers/models as it grows.

## Next Tasks
- Await user feedback on MVP; prioritize captions + public filtering.
