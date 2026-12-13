# Unit tests voor de Webshop API

Dit document hoort bij `tests/conftest.py`, `tests/test_customers.py` en
`tests/test_health.py`. Het legt uit **wat** er getest wordt, **waarom** de tests
zo geschreven zijn en **hoe** je zelf tests toevoegt of problemen oplost.

---

## 1. Wat is hier eigenlijk "unit" en wat is "integratie"?

De opdracht zegt "unit tests voor endpoints". Strikt genomen test je hier geen
losse functie: je stuurt een echt HTTP-request door de FastAPI-stack, laat
Pydantic valideren, laat SQLModel naar een database schrijven en controleert het
JSON-antwoord. Dat is een **integratietest op endpoint-niveau**.

Dat is bewust. De waarde zit in de keten:

```
HTTP-request → FastAPI-routing → Pydantic-validatie → endpoint → SQLModel → database → response_model → JSON
```

Een losse unit test van `create_customer()` zou de validatie, de statuscodes en
de response-serialisatie overslaan — precies de onderdelen waar het vaak misgaat.
De test is dus "unit" in de zin van: één endpoint, geïsoleerd, snel, zonder
netwerk of echte PostgreSQL.

Belangrijk: **de echte PostgreSQL-container wordt nooit aangeraakt.** De tests
gebruiken een eigen in-memory database.

---

## 2. De testopzet: `tests/conftest.py`

`conftest.py` is de plek waar pytest automatisch naar kijkt. Fixtures die daar
staan zijn in alle testbestanden beschikbaar zonder import.

### `engine` — een verse database per test

```python
test_engine = create_engine(
    "sqlite://",
    connect_args={"check_same_thread": False},
    poolclass=StaticPool,
)
SQLModel.metadata.create_all(test_engine)
```

Drie dingen zijn hier essentieel:

| Instelling | Waarom |
|---|---|
| `"sqlite://"` | Lege database in het geheugen. Verdwijnt zodra de verbinding sluit. |
| `StaticPool` | Zonder deze pool maakt SQLAlchemy per sessie een *nieuwe* verbinding, en dan is de in-memory database leeg. `StaticPool` hergebruikt één verbinding, zodat alle sessies dezelfde database zien. |
| `check_same_thread: False` | SQLite staat standaard geen gebruik vanuit meerdere threads toe. `TestClient` draait de app in een eigen thread. |

Omdat de fixture per test opnieuw draait (`function`-scope is de default), begin
je **elke test met een lege database en id's die weer bij 1 beginnen**. Daardoor
is de volgorde van tests irrelevant en kun je geen data van de ene test in de
andere tegenkomen. Dat is de belangrijkste eigenschap van een goede testsuite.

### `session` — om direct in de tabellen te kijken

Soms is de API niet genoeg. Bij `test_delete_customer_removes_its_addresses`
willen we controleren dat de adressen ook echt uit de tabel verdwijnen, terwijl
er geen endpoint is dat alle adressen toont. Deze fixture geeft een `Session` op
dezelfde testdatabase:

```python
with Session(test_engine) as db_session:
    yield db_session
```

### `client` — de app met een omgeleide database

Dit is de kern van de boilerplate:

```python
def get_test_session():
    with Session(engine) as db_session:
        yield db_session

app.dependency_overrides[get_session] = get_test_session
yield TestClient(app)
app.dependency_overrides.clear()
```

Waarom werkt dit?

- De endpoints krijgen hun sessie via `SessionDep`, en dat is
  `Annotated[Session, Depends(get_session)]`.
- FastAPI bewaart dependencies als **functieobject**. `app.dependency_overrides`
  is een dict met `get_session` als sleutel. Zolang je precies hetzelfde object
  importeert (`from app.database import get_session`), wordt elke request voor
  dit endpoint vervangen door `get_test_session`.
- `app.dependency_overrides.clear()` in de teardown is verplicht. Zonder dat
  lekt de override naar andere tests en test je per ongeluk met een database die
  al gesloten is.

### Let op: `TestClient(app)` zonder `with`

```python
yield TestClient(app)          # lifespan wordt NIET uitgevoerd
```

Als je `with TestClient(app) as client:` gebruikt, voert Starlette de
**lifespan** uit. In `main.py` roept die `create_db_and_tables()` aan, en die
gebruikt de echte engine uit `app/database.py` — dus je PostgreSQL-container. Dat
willen we niet: tests mogen nooit van een draaiende database afhangen.

De prijs daarvan is dat de lifespan-regel niet door coverage gedekt wordt (zie
§5). Dat is een bewuste afweging, niet een fout.

---

## 3. Wat wordt er getest?

Er zijn 20 tests in drie categorieën.

### 3.1 Health check (`tests/test_health.py`)

```python
def test_health_check(client):
    assert client.get("/").json() == {"status": "ok"}
```

Eén regel, maar waardevol: dit is de smoke test. Faalt deze, dan is er iets mis
met de app zelf (imports, routing) en hoef je de rest niet te geloven.

### 3.2 POST `/api/customers`

| Test | Wat het bewijst |
|---|---|
| `test_create_customer` | Happy path: 201, id toegekend, adres meegemaakt. Dit is de boilerplate van de opdracht. |
| `test_create_customer_applies_address_defaults` | `country` krijgt de default `"Netherlands"`. En: het response-schema lekt geen `id`/`customer_id` van het adres. |
| `test_create_customer_without_addresses` | `addresses` is optioneel en wordt `[]`. |
| `test_create_customer_normalises_postal_code` | `"  3511 aa  "` wordt `"3511 AA"` — `strip_whitespace` + `to_upper` uit `PostalCode`. |
| `test_create_customer_rejects_invalid_email` | Pydantic/`EmailStr` blokkeert ongeldige input met 422. |
| `test_create_customer_rejects_short_name` | `min_length=2` werkt. |
| `test_create_customer_rejects_short_postal_code` | `min_length=3` op `PostalCode` werkt. |

De drie 422-tests zijn geen "negatieve tests om het negative testen". Ze
controleren de **contractgrens**: welke input mag de API weigeren? Zonder deze
tests kun je een validatieregel slopen zonder dat er iets rood wordt.

### 3.3 GET `/api/customers` en `/api/customers/{id}`

| Test | Wat het bewijst |
|---|---|
| `test_list_customers_empty` | Lege database geeft `[]`, niet `null` of een fout. |
| `test_list_customers_is_ordered_by_id` | De `order_by(Customer.id)` in de query werkt: de lijst is oplopend. |
| `test_get_customer` | Bestaande id geeft 200 met de juiste data. |
| `test_get_customer_not_found` | Onbekende id geeft 404 met exact `{"detail": "Customer not found"}`. |

De not-found-test controleert ook de **body**, niet alleen de statuscode. Een 404
met een lege body is technisch "goed", maar nutteloos voor een client.

### 3.4 PATCH `/api/customers/{id}`

Dit endpoint heeft de meeste regels, dus de meeste tests:

| Test | Wat het bewijst |
|---|---|
| `test_patch_customer_updates_single_field` | Partieel updaten: alleen `name` mee → `email` en adressen blijven staan (`exclude_unset=True`). |
| `test_patch_customer_replaces_addresses` | Adressen mee → de lijst wordt **vervangen**, niet aangevuld. |
| `test_patch_customer_clears_addresses_with_empty_list` | `[]` is een geldige waarde die alles wist. Dit onderscheidt "niet meegestuurd" van "leeg gemaakt". |
| `test_patch_customer_rejects_explicit_null` | `{"name": null}` geeft 422 door de `model_validator`. |
| `test_patch_customer_not_found` | 404 vóór er iets gewijzigd wordt. |

Dat onderscheid tussen *weggelaten* en *expliciet null* is de subtielste logica in
je code. Daarom staan er twee losse tests tegenover: `[]` moet mogen, `null` moet
geweigerd worden.

### 3.5 DELETE `/api/customers/{id}`

| Test | Wat het bewijst |
|---|---|
| `test_delete_customer` | 204, **lege body**, en daarna is de klant echt weg (GET → 404). |
| `test_delete_customer_removes_its_addresses` | `cascade_delete=True` verwijdert de adresrijen mee. |
| `test_delete_customer_not_found` | Onbekende id geeft 404. |

`assert response.content == b""` is bewust: bij 204 hoort geen body. Veel
implementaties sturen per ongeluk `null` terug.

---

## 4. De commando's

Vanuit de projectroot, met de venv actief:

```bash
# Alle tests, met naam per test
python -m pytest -v

# Coverage van de app-package
python -m pytest -v --cov=app

# Welke regels missen precies?
python -m pytest -v --cov=app --cov-report=term-missing
```

Resultaat op dit moment:

```
20 passed
TOTAL   83%
```

Nuttige varianten:

```bash
python -m pytest -v -k patch          # alleen tests met "patch" in de naam
python -m pytest -v tests/test_customers.py::test_delete_customer
python -m pytest -v --lf              # alleen de tests die vorige keer faalden
```

---

## 5. Coverage: 83% — wat mist er en is dat erg?

```
app\database.py                         16      3    81%   21, 25-26
app\domains\customers\endpoints.py      47      3    94%   59-61
app\domains\customers\models.py         32      0   100%
app\seed.py                             12     12     0%   3-25
```

Drie soorten "gemiste" regels, met een verschillende conclusie:

**a. `database.py:21` (`create_db_and_tables`) en `25-26` (`get_session`)**
Deze worden overgeslagen omdat de test de dependency vervangt en de lifespan niet
draait. Ze worden dus wél gebruikt in productie, maar niet in de tests. Hier is
niets mis mee: het testen van `create_engine`/`create_all` zou neerkomen op het
testen van SQLAlchemy.

**b. `endpoints.py:59-61` (de `IntegrityError` → 409 bij delete)**
Dit is op dit moment **onbereikbare code**. De fout treedt op als een klant nog
carts of orders heeft, maar die tabellen bestaan nog niet in dit project. Je kunt
deze tak dus niet via de API triggeren. Twee opties:

1. Laten staan en accepteren dat coverage hier 94% is.
2. Defensief testen door de fout te forceren — maar dan test je je mock, niet je
   app. Ik raad optie 1 aan tot het `carts`/`orders`-domein er is; dan komt er
   vanzelf een test bij.

**c. `app/seed.py`**
Dit is een demo-script, geen applicatiecode. Het hoort niet in je
coverage-cijfer. Netter is om het uit te sluiten:

```toml
# pyproject.toml
[tool.coverage.run]
omit = ["app/seed.py"]
```

Dan kom je op ~94%. Dat is geen gesjoemel: je meet dan alleen de code die de API
daadwerkelijk draait.

**Conclusie:** 83% met de hand op het hart is hier beter dan 100% met tests die
niets bewijzen. De ongedekte regels zijn infrastructuur, dood pad, en een script.

---

## 6. Valkuilen: SQLite ≠ PostgreSQL

Dit is het belangrijkste om te begrijpen, want hier gaan de meeste tests stuk op
het moment dat je ze naar een echte database verhuist.

| Onderwerp | SQLite in de tests | PostgreSQL in productie |
|---|---|---|
| **Foreign keys** | Staat **uit** tenzij je `PRAGMA foreign_keys=ON` zet. | Altijd actief. |
| **Cascade** | De ORM-cascade (`cascade="all, delete-orphan"`) doet het werk. | ORM-cascade én `ON DELETE CASCADE` in de database. |
| **Unique constraints** | `email` heeft in dit model **geen** unique constraint, dus een dubbele klant mag. In beide databases. | Idem. Voeg je `unique=True` toe, dan moet je een 409-test toevoegen. |
| **Case sensitivity** | `"Sam@Example.com"` blijft zoals het is. | Idem, want `EmailStr` doet geen normalisatie van de local part. |
| **Autoincrement** | Begint per test bij 1. | Loopt door over de hele levensduur van de volume. |

Praktisch gevolg: de test
`test_delete_customer_removes_its_addresses` bewijst dat de **ORM-cascade** werkt.
Wil je ook de database-cascade testen, dan moet je in de fixture een event
toevoegen die `PRAGMA foreign_keys=ON` uitvoert:

```python
from sqlalchemy import event

@event.listens_for(test_engine, "connect")
def _enable_sqlite_fks(dbapi_connection, _record):
    cursor = dbapi_connection.cursor()
    cursor.execute("PRAGMA foreign_keys=ON")
    cursor.close()
```

Dat is een bewuste keuze, geen verplichting. Voor endpoint-tests is de
ORM-cascade genoeg.

---

## 7. Jouw stuk: zelf één test toevoegen

Dit is de oefening waarmee je controleert of je het patroon écht snapt. Voeg
onderstaande test toe aan `tests/test_customers.py` **zonder** naar de rest te
kijken. Dit zijn de stappen:

1. **Kies het gedrag.** We testen: een klant met twee adressen krijgt ze in
   dezelfde volgorde terug als waarin ze zijn meegestuurd.
2. **Bedenk de input.** Een `postal_code` moet minimaal 3 tekens zijn, dus
   `"1234 AB"` en `"5678 CD"` zijn veilig.
3. **Gebruik de helper.** `create_customer(client, addresses=[...])` doet de POST
   en controleert al dat de statuscode 201 is. Je hoeft dus alleen de assertie op
   de inhoud te schrijven.
4. **Schrijf de assertie.** Vergelijk de `street`-waarden van
   `customer["addresses"]` met je input. Gebruik een lijst-comprehension:
   `[address["street"] for address in customer["addresses"]]`.
5. **Draai alleen jouw test:**
   ```bash
   python -m pytest -v -k addresses_order
   ```
6. **Controleer dat hij écht iets meet.** Verander tijdelijk de verwachte
   volgorde. De test moet dan **falen**. Faalt hij niet, dan test je niets.
7. **Zet de volgorde terug** en draai de hele suite.

Verwacht resultaat: 21 passed.

De oplossing staat in §8. Probeer het eerst zelf — het kost je vijf minuten en
het is precies het soort vraag dat je op een toets krijgt.

---

## 8. Naslag: het patroon voor een nieuw endpoint

Elke nieuwe endpoint-test heeft dezelfde vorm:

```python
def test_<wat>_<verwacht_gedrag>(client):
    # 1. Arrange: zet data klaar via de API (of via de session-fixture)
    created = create_customer(client, email="iemand@example.com")

    # 2. Act: precies één request
    response = client.get(f"/api/customers/{created['id']}")

    # 3. Assert: statuscode eerst, dan de body
    assert response.status_code == 200
    assert response.json()["email"] == "iemand@example.com"
```

Vuistregels:

- **Eén gedrag per test.** `test_patch_updates_email_and_addresses_and_returns_200`
  is te veel: bij een fout weet je niet welke regel brak.
- **Assert op statuscode én relevante velden.** Een 200 met een lege body is een
  bug die je anders mist.
- **Test de rand, niet de middleware.** Of een request 422 geeft bij ontbrekende
  `Content-Type` is het werk van FastAPI, niet van jouw endpoint.
- **Gebruik `client` voor gedrag, `session` voor opslag.** Zodra je "staat het
  echt in de tabel?" wilt weten, is `session` je vriend.
- **Geen `sleep`, geen volgorde-afhankelijkheid, geen echte database.** Als een
  test traag of flaky is, is de opzet fout, niet de test.

### De oplossing van §7

```python
def test_create_customer_keeps_address_order(client):
    streets = ["Kerkstraat 10", "Dorpsstraat 5"]

    customer = create_customer(
        client,
        addresses=[
            {**ADDRESS, "street": "Kerkstraat 10", "postal_code": "3512 AB"},
            {**ADDRESS, "street": "Dorpsstraat 5", "postal_code": "3701 CD"},
        ],
    )

    assert [address["street"] for address in customer["addresses"]] == streets
```

---

## 9. Over de waarschuwing in de output

```
StarletteDeprecationWarning: Using `httpx` with `starlette.testclient` is deprecated;
install `httpx2` instead.
```

Deze komt van de nieuwste Starlette, niet van jouw code. `TestClient` werkt nog
prima; de waarschuwing zegt dat de onderliggende HTTP-client in een toekomstige
versie vervangen wordt. Je kunt hem negeren, of `httpx2` installeren als je een
streepje-loze output wilt. Het heeft geen invloed op de tests of op de
opdracht.

---

## 10. Checklist voordat je dit inlevert/uitvoert

- [ ] `pip install -r requirements-dev.txt` (bevat nu `pytest`, `httpx`, `pytest-cov`)
- [ ] `python -m pytest -v` → 20 passed
- [ ] `python -m pytest -v --cov=app --cov-report=term-missing` → 83% of hoger
- [ ] De PostgreSQL-container is **niet** nodig voor de tests
- [ ] Jouw eigen test uit §7 toegevoegd → 21 passed
- [ ] Je kunt uitleggen waarom `StaticPool` nodig is
- [ ] Je kunt uitleggen waarom `TestClient(app)` niet in een `with` staat
- [ ] Je kunt uitleggen waarom `app.dependency_overrides.clear()` in de teardown staat
- [ ] Je weet waarom 83% hier een goed cijfer is
