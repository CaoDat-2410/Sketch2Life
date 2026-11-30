# Local disposable demo

This configuration is for local synthetic data only. It uses throwaway Postgres and MinIO credentials, the Firebase Auth emulator, the ClamAV scanner, sandbox billing, and no AI provider. Install Docker Desktop with Compose 2.24.4 or later, Node 22.13+ and pnpm 11.19. The API is at http://127.0.0.1:8080; the authentication emulator is at http://127.0.0.1:9099. Give Docker at least 4 GB of memory: ClamAV alone uses about 1 GB or more, and its first start can take several minutes. Do not use this configuration for real data.

In PowerShell from the repository root, choose a local password of at least six characters. Disabling Compose's implicit environment file makes the setup independent of a root configuration file:

```powershell
$env:COMPOSE_DISABLE_ENV_FILE = '1'
$env:S2L_DEMO_PASSWORD = Read-Host 'Local demo password (at least six characters)'
docker compose -p sketch2life -f compose.yaml -f compose.demo.yaml --profile firebase-emulator up -d --build
```

The seed service migrates all heads and seeds once. It refreshes fixed emulator accounts on subsequent starts, including after emulator data is lost. All demo users share the chosen password; the teacher is `lan.le@sketch2life.edu.test` (Lê Ngọc Lan). Other synthetic emails are in `backend/tools/seed/data.py`. If startup fails, inspect `docker compose -p sketch2life -f compose.yaml -f compose.demo.yaml --profile firebase-emulator logs seed`. A partial seed requires a reset; stages commit separately. An installation created with the former `seed-` identifiers also requires a reset before using these identifiers.

The mail worker starts with the stack and only retries until SMTP is set. To send account mail through your own SMTP account, keep the `SKETCH2LIFE_SMTP_*` settings (host, port, STARTTLS, from, username, password) in a file outside Git and start the API and the mail worker with it:

```powershell
docker compose -p sketch2life --env-file <your-smtp-file> -f compose.yaml -f compose.demo.yaml --profile firebase-emulator up -d --build api email-worker
```

Seeded `.test` addresses cannot receive mail; use a real address for the account you create. Links in the mail point to the local emulator, so open them on the demo machine.

To start the web app separately, from the repository root in another PowerShell window:

```powershell
$env:VITE_API_PROXY_TARGET = 'http://127.0.0.1:8080'
$env:VITE_SKETCH2LIFE_API_BASE_URL = 'http://127.0.0.1:5173'
$env:VITE_BE1_BASE_URL = 'http://127.0.0.1:5173'
$env:VITE_BE1_ORGANIZATION_ID = 'org-hoa-sen'
$env:VITE_FIREBASE_PROJECT_ID = 'sketch2life-local'
$env:VITE_FIREBASE_AUTH_DOMAIN = 'sketch2life-local.firebaseapp.com'
$env:VITE_FIREBASE_APP_ID = 'local-demo-app'
$env:VITE_FIREBASE_API_KEY = 'fake-api-key'
$env:VITE_FIREBASE_AUTH_EMULATOR_URL = 'http://127.0.0.1:9099'
pnpm install --frozen-lockfile
pnpm --dir apps/web dev
```

Open http://127.0.0.1:5173. The Vite proxy forwards API paths to port 8080, avoiding cross-origin API requests. The example selects the seeded school `org-hoa-sen`.

To erase the entire disposable Compose project and its volumes, including the seed marker, run this from the repository root with the password still set:

```powershell
docker compose -p sketch2life -f compose.yaml -f compose.demo.yaml --profile firebase-emulator down -v
```

Then run the startup command again. This removes all data in that Compose project.

The seed cannot reproduce real AI or video generation, real payments, previous object-store assets, or real users. Some seeded story assets are process-local fixtures and cannot be downloaded after seeding; profile-share invitations and accepted shares expire under product rules. Sessions, runtime links, monthly included credits and other time-limited data can expire. The teacher allocation is backed by a sandbox-paid non-expiring top-up; consumed credits are finite. The capacity subscription's demo end date is extended independently of its original invoice term. The art renderer is unavailable unless its separately built `dist-demo` exists in the image build context.
