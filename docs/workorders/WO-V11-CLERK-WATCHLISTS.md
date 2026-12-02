# Workorder: Clerk Login Upgrade & `/watchlists` UI (`WO-V11-CLERK`)

- **Project:** Market Intel (`arnavxchaurasia/Insights`)
- **Repo root:** `C:\Users\arnav\dev\market-intel`
- **Maps to:** `WORKORDER.md` Decision G (`Clerk`) + `V11.1–V11.3`
- **Context:** `backend/` already has `UserAccount`, `Watchlist` (`b2c3d4e5f6a7`), `GET/PUT /api/watchlist`, and `GET /api/notifications?watchlist_only=true`. This workorder replaces the local-only `X-User-Token` auth with **Clerk** (`@clerk/nextjs` + FastAPI RS256 JWKS verification) and adds the `/watchlists` UI.
- **Do NOT touch `mx-agent/`.**

---

## 0. Rules & Verification

- Never commit real Clerk keys (`NEXT_PUBLIC_CLERK_PUBLISHABLE_KEY`, `CLERK_SECRET_KEY`, `.env.local`, `.env`). Commit `.env.local.example` / `.env.example` placeholders only.
- **Next.js 16:** Use `frontend/proxy.ts` (`clerkMiddleware`, NOT `middleware.ts`). Keep public routes (`/`, `/flows`, `/actions`, `/calendar`, `/impact`, `/digest`, `/about`, `/admin`) public; protect `/watchlists`.
- **Cache Components (`next.config.ts`):** Do NOT use `export const dynamic = "force-dynamic"`. Wrap dynamic sections in `<Suspense>`.
- **Offline tests:** Backend tests must never hit Clerk over the network; test `MI_AUTH_PROVIDER="fake"` and test RS256 verification locally with an ephemeral RSA keypair (`PyJWT[crypto]`).
- **Verification before commit:**
  - `backend/`: `ruff check .`, `ruff format --check .`, `mypy app`, `alembic upgrade head` (temp DB), `pytest -q`
  - `frontend/`: `npm run lint`, `npx next typegen`, `npx tsc --noEmit`, `npm run build`

---

## 1. Backend: Clerk JWT Verification (`backend/`)

1. Add `PyJWT[crypto]>=2.9` to `backend/requirements.in` (and install/pin in `backend/requirements.txt`).
2. Add to `backend/app/config.py` (`Settings`):
   - `auth_provider: str = "fake"` (`"fake" | "clerk"`)
   - `clerk_jwks_url: str | None = None`
   - `clerk_issuer: str | None = None`
   Update `backend/.env.example` with commented `MI_AUTH_PROVIDER=clerk`, `MI_CLERK_JWKS_URL=...`, `MI_CLERK_ISSUER=...`.
3. Create `backend/app/auth.py` with `resolve_user_from_request(request: Request, session: Session) -> UserAccount | None`:
   - Reads `Authorization: Bearer <token>` (or `?token=` query param for SSE), plus keeps `X-User-Token` fallback ONLY when `settings.auth_provider == "fake"`.
   - When `settings.auth_provider == "clerk"`: verifies RS256 JWT against `settings.clerk_jwks_url` (`jwt.PyJWKClient`) and optional `settings.clerk_issuer`, extracts `sub` (`clerk_user_id`), and auto-provisions/looks up the matching `UserAccount` row (`token_hash = sha256(sub)`) so `Watchlist.user_id` works seamlessly with zero breaking DB changes.
   - Update `GET/PUT /api/watchlist` and `GET /api/notifications` / `GET /api/stream` in `backend/app/main.py` to use `resolve_user_from_request`.
4. Add `backend/tests/test_auth.py` testing `fake` mode, `401` on missing/invalid bearer token, and RS256 Clerk JWT verification + `UserAccount` provisioning using a local ephemeral RSA keypair.

## 2. Frontend: `@clerk/nextjs` + `/watchlists` UI (`frontend/`)

1. Install `@clerk/nextjs` in `frontend/`.
2. Create `frontend/.env.local.example` with:
   ```env
   NEXT_PUBLIC_CLERK_PUBLISHABLE_KEY=pk_test_PASTE_YOUR_KEY_HERE
   CLERK_SECRET_KEY=sk_test_PASTE_YOUR_KEY_HERE
   ```
3. Create `frontend/proxy.ts` with `clerkMiddleware` protecting `/watchlists(.*)`.
4. Wrap `frontend/app/layout.tsx` in `<ClerkProvider>` (guard cleanly if `NEXT_PUBLIC_CLERK_PUBLISHABLE_KEY` is unset during CI `npm run build`).
5. Add `<SignedIn>` (`<UserButton />` + `/watchlists` link) and `<SignedOut>` (`<SignInButton />`) to `frontend/app/page.tsx` header.
6. Build `frontend/app/watchlists/page.tsx` (`"use client"`) using `useAuth().getToken()` to load and update `GET/PUT /api/watchlist` (`sectors`, `tickers`, `themes`), wrapped in `<Suspense>`, supporting light/dark mode and mobile width.

Commit as: `feat(auth): integrate Clerk login and /watchlists UI (V11)`.
