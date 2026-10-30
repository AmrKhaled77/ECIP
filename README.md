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

## Quick Start

```bash
# 1. Create & activate virtual environment
python -m venv venv
venv\Scripts\activate          # Windows
source venv/bin/activate       # Linux / macOS

# 2. Install dependencies
pip install -r requirements.txt

# 3. Configure environment
copy .env.example .env         # Windows
cp .env.example .env           # Linux / macOS
# Edit .env with your DB credentials

# 4. Run migrations
python manage.py migrate

# 5. Start dev server
python manage.py runserver
```

## Environment Variables

See [`.env.example`](.env.example) for all supported variables.

Set `DJANGO_SETTINGS_MODULE` to:
- `config.settings.dev` — local development (default)
- `config.settings.prod` — production

## Climate availability catalog

Migration, initial population, incremental refresh, audit usage, and the handoff
for the next backend step are documented in [`STEP_HANDOFF.md`](STEP_HANDOFF.md).
