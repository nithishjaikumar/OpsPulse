# Google OAuth 2.0 / OpenID Connect Setup Guide

OpsPulse implements real backend-verified Google Sign-In using **Authorization Code Flow + PKCE (S256) + State + Nonce** with live Google JWKS signature verification (`backend/app/services/google_oauth.py`).

## Security Properties
- Verified on the backend: RS256 signature (Google JWKS), `iss`, `aud`, `exp`, `nonce`, and `email_verified == true`.
- Account mapping uses the immutable Google `sub` identifier (never auto-merges untrusted email strings).
- Newly provisioned Google accounts receive the least-privilege **`viewer`** role by default — never `admin`.
- Client secret is never exposed in frontend code or Git.

## Google Cloud Console Configuration (Zero Cost)
1. Go to [Google Cloud Console](https://console.cloud.google.com/) and create a free project (no billing account or credit card required for OAuth).
2. Navigate to **APIs & Services → OAuth consent screen**:
   - User Type: **External**
   - App name: `OpsPulse`
   - Support & developer email: your email
   - Scopes: `openid`, `email`, `profile`
   - Add your email under **Test users** while in Testing mode.
3. Navigate to **APIs & Services → Credentials → Create Credentials → OAuth client ID**:
   - Application type: **Web application**
   - Authorized JavaScript origins:
     - `http://127.0.0.1:5173`
     - `http://localhost:5173`
     - `https://opspulse-e8x.pages.dev` *(live Cloudflare Pages public demo)*
   - Authorized redirect URIs:
     - `http://127.0.0.1:8000/api/v1/auth/google/callback`
     - `https://opspulse-e8x.pages.dev/api/v1/auth/google/callback` *(recommended same-origin proxy callback — sets first-party `SameSite=Lax` cookies)*
     - `https://opspulse-api-gh2m.onrender.com/api/v1/auth/google/callback` *(optional fallback during transition)*
4. Add the generated credentials securely (never commit secrets or paste them into chat!):
   - **Local `.env`:**
     ```env
     GOOGLE_CLIENT_ID=<your-client-id>.apps.googleusercontent.com
     GOOGLE_CLIENT_SECRET=<your-client-secret>
     GOOGLE_REDIRECT_URI=http://127.0.0.1:8000/api/v1/auth/google/callback
     FRONTEND_BASE_URL=http://127.0.0.1:5173
     ```
   - **Render Environment (`opspulse-api`):**
     ```env
     GOOGLE_CLIENT_ID=<your-client-id>.apps.googleusercontent.com
     GOOGLE_CLIENT_SECRET=<your-client-secret>
     GOOGLE_REDIRECT_URI=https://opspulse-e8x.pages.dev/api/v1/auth/google/callback
     FRONTEND_BASE_URL=https://opspulse-e8x.pages.dev
     ```
5. Restart the backend API. `GET /api/v1/auth/providers` will immediately report `"google_oauth_configured": true` and the "Setup required" badge disappears on the Login page.

## Production Verification Status (`v1.0.0-pre-redesign`)
- **Live callback verified:** `GET https://opspulse-e8x.pages.dev/api/v1/auth/google/start` returns `302` to `accounts.google.com` with `redirect_uri=https://opspulse-e8x.pages.dev/api/v1/auth/google/callback`, `code_challenge_method=S256`, and `scope=openid email profile`.
- **Manual sign-in sign-off (owner-verified):** Real Google Sign-In succeeded in both **normal Chrome** and **Chrome Incognito mode** with no redirect loop and no cross-site cookie failure.
- **Consent screen mode:** Google Cloud OAuth consent screen remains in **Testing mode**, so only authorized Google test users can sign in with Google. Public recruiters and evaluators can access the application immediately using **Explore Demo Workspace (Restricted Role)**.
- **Note on session refresh & logout:** Confirming refresh persistence and logout specifically for your Google account can be checked anytime in Incognito via **`F5` → Sign out** (Demo Workspace refresh & logout are already verified automatically via Playwright in Chrome and Edge with third-party cookies blocked).
