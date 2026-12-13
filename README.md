# Webshop API — FastAPI, SQLModel & PostgreSQL

Dezelfde kleine webshop-API met een domeingedreven mappenstructuur, maar nu met
persistente opslag in PostgreSQL. SQLModel verzorgt de ORM én de validatie van
API-schema's. De bestaande domeinen en HTTP-routes zijn behouden.

## Starten

Vereisten: Python 3.11+ en Podman met Podman Compose (of een bestaande PostgreSQL-server).
Voer de commando's uit vanuit de projectmap.

```bash
python -m venv .venv
source .venv/bin/activate          # Windows: .venv\Scripts\activate
pip install -r requirements.txt

podman compose up -d --wait db
uvicorn main:app --reload
```

## Tests

De tests gebruiken een eigen in-memory SQLite-database, dus de app of de
PostgreSQL-container hoeft niet te draaien.

```bash
pip install -r requirements-dev.txt

python -m pytest -v                              # alle tests
python -m pytest -v --cov=app                    # met coverage
python -m pytest -v --cov=app --cov-report=term-missing   # welke regels missen
```

Achtergrond en uitleg per test: [docs/unit-tests.md](docs/unit-tests.md).
