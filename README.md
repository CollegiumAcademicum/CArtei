# CArtei

Django web app of **CArtei**, the tenant management system of Collegium Academicum:
tenants, rooms and WGs, documents, enrollment proofs, Übergabe, Kaution, AG-Abfragen.
Login via Keycloak OIDC; the database schema is owned by
[`cartei_db`](https://github.com/CollegiumAcademicum/cartei_db). Django reads and writes
it through `managed=False` mirror models and never migrates domain tables.

Part of the [`cartei_project`](https://github.com/CollegiumAcademicum/cartei_project)
umbrella repo: setup, rules and rights are documented there.

| Doc | |
|-----|--|
| [Setup and PR workflow](https://github.com/CollegiumAcademicum/cartei_project/blob/main/CONTRIBUTING.md) | local run with `cartei.settings_dev`, tests, pointer bump |
| [Conventions](https://github.com/CollegiumAcademicum/cartei_project/blob/main/docs/conventions.md) | schema rule, naming, audit/logging, i18n, ISO dates, UI patterns |
| [Access rights](https://github.com/CollegiumAcademicum/cartei_project/blob/main/docs/access-rights.md) | roles, groups, who may do what |
| [Operations](https://github.com/CollegiumAcademicum/cartei_deployment/blob/main/operations.md) | the production VM |

## Quick start

```bash
uv sync
uv run pytest                                   # SQLite, no services needed
DJANGO_SETTINGS_MODULE=cartei.settings_dev uv run manage.py runserver   # needs a migrated cartei_db Postgres
```

## Branches

`main` is what prod runs (updated at 04:00), `test` is what
[staging](https://cartei-staging.ca-hd.de) runs a few minutes after a push. Merge a
feature branch into `test` to try it, then open the PR from the feature branch to `main`;
never merge `test` into `main`. Details: [conventions §12](https://github.com/CollegiumAcademicum/cartei_project/blob/main/docs/conventions.md#12-git-and-pull-requests).

## Layout

| Path | What |
|------|------|
| `cartei/settings.py` | All config from env (`settings_dev.py`, `settings_test.py` for local/tests); logging in `logging_config.py` |
| `app/models.py` | Mirror models (`managed=False`) of the `cartei_db` tables |
| `app/views/` | Views by feature: `tenant.py`, `rooms.py`, `document.py`, `handover.py`, `deposit.py`, `abfragen.py`, `admin_views.py`, … |
| `app/tenant_access.py` | Per-item access rules (roles → visible/editable fields and resources) |
| `app/features.py` | Feature switches: which parts are on (`CARTEI_FEATURES`), and which URL belongs to which part |
| `app/auth.py` | Keycloak OIDC backend, FreeIPA group sync |
| `app/middleware.py` | 404 for parts that are off, impersonation, UI language, audit actor |
| `app/access_log.py` | File-access log (`app.access`) |
| `app/document_generation/` | Typst PDFs on the CA letterhead (Wohnungsgeberbescheinigung, Kautionsabrechnung, Briefkastenliste) |
| `app/templates/app/`, `app/static/app/` | Templates; `ca.css`, JS |
| `locale/en/` | English translation (msgids are the German text) |
| `tests/` | pytest-django |
