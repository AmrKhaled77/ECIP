# ECIP -- Egypt Climate Information Platform  

Django REST API backend for the Egypt Climate Information Platform.

## Project Structure

```
ECIP/
├── manage.py
├── requirements.txt
├── .env.example          # copy to .env and fill in your values
├── .gitignore
│
├── config/               # project-level configuration
│   ├── settings/
│   │   ├── base.py       # shared settings
│   │   ├── dev.py        # development overrides
│   │   └── prod.py       # production overrides
│   ├── urls.py
│   ├── wsgi.py
│   └── asgi.py
│
└── apps/
    ├── climate/          # original app — models & migrations live here
    └── climate_api/      # new app — all API logic
        ├── models.py     # re-exports from apps.climate
        ├── admin.py
        ├── migrations/
        ├── urls/         # one file per domain + __init__ index
        ├── api/          # views split by responsibility
        │   ├── climate.py
        │   ├── governorates.py
        │   ├── risk/     # catalog · upload · actions · zonal
        │   ├── auth_upload.py
        │   ├── export_center.py
        │   └── chatbot.py
        ├── chatbot/      # engine + skills
        ├── services/     # business logic (zonal, queries)
        ├── utils/        # shared helpers
        └── management/commands/
```

## Run locally

The full application has two repositories: this Django API and the
`Clima-Frontend-Web` Next.js app. Start PostgreSQL first, then run each app in a
separate terminal.

### 1. Prepare the database

Create a PostgreSQL database (the default name is `ecip_db`) and configure the
credentials in `.env` as shown in [`.env.example`](.env.example).

If a database backup was provided, restore it into this database before starting
the API. For a custom-format backup, for example:

```powershell
createdb -U postgres ecip_db
pg_restore -U postgres --no-owner -d ecip_db path\to\ecip.dump
```

For a plain SQL backup, use `psql -U postgres -d ecip_db -f path\to\ecip.sql`.

**Climate observation tables and data are not included in this repository.**
Several source models use `managed = False`, so Django migrations do not create
those tables. Restore the project's PostgreSQL backup or load the source climate
tables and data before expecting climate endpoints to return observations. A
clone without that backup can start the web servers, but climate data pages will
not have source observations to query.

### 2. Install and start the backend

From the `ECIP` directory:

```powershell
python -m venv .venv
.\.venv\Scripts\Activate.ps1
python -m pip install --upgrade pip
python -m pip install -r requirements.txt
Copy-Item .env.example .env
# Edit .env with the PostgreSQL credentials for this machine.
python manage.py migrate
python manage.py seed_super_admin
```

The initial super admin is `ECIP-admin` with password `ECIP` (unless overridden
in `.env`). Change this password after the first login with
`python manage.py changepassword ECIP-admin`. A super admin can create other
super admins, admins and staff accounts from the **Users** page, including
names and email for each account's profile. The super admin can deactivate or
reactivate managed accounts. Staff accounts are read-only; admins and super
admins can upload data, and super admins can manage accounts.
Signed-in users can change their password from **Profile** and review their
import history. Only data successfully saved to the database appears there;
admins see their own records, the super admin sees all records, and staff have
no access to upload history.
Each history entry includes a paginated snapshot of the saved data rows. Existing
user-uploaded risk layers are added to the history during migration; their
uploader is shown as `Unknown` when the old database has no uploader metadata.
Set `CSRF_TRUSTED_ORIGINS` in `.env` to the frontend's origin when using a
different host or port.

After restoring source climate data, build the availability catalog once (or
again after a full data restore):

```powershell
python manage.py rebuild_climate_catalog
python manage.py runserver 127.0.0.1:8000
```

The catalog rebuild reads the source observation tables and can take time on a
large database. You do not need to rebuild it on every server start. The Django
API is available at `http://127.0.0.1:8000/api/v1/`.

### 3. Install and start the frontend

In another terminal, from `Clima-Frontend-Web`:

```powershell
npm ci
npm run dev
```

Open `http://localhost:3000`. By default, Next.js proxies API requests to
`http://127.0.0.1:8000`, so no frontend environment file is needed when both
servers run on the same machine. If the backend is elsewhere, set
`API_BACKEND_ORIGIN` in `.env.local` to its origin only (for example,
`http://192.168.1.50:8000`; do not append `/api/v1`) and restart Next.js.

Application login is provisioned by `python manage.py seed_super_admin` during
the backend setup above. Add staff and admin accounts from the super admin's
**Users** page.

## Environment Variables

See [`.env.example`](.env.example) for the development database variables.

Set `DJANGO_SETTINGS_MODULE` to:
- `config.settings.dev` — local development (default)
- `config.settings.prod` — production

## Climate availability catalog

Migration, initial population, incremental refresh, audit usage, and the handoff
for the next backend step are documented in [`STEP_HANDOFF.md`](STEP_HANDOFF.md).
