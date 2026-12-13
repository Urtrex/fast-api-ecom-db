"""Endpoint tests for the customers domain.

Each test talks to the API through ``client`` and uses a throwaway in-memory
database, so the order of execution and the state of the real PostgreSQL
container never matter.
"""

from sqlmodel import select

from app.domains.customers.models import Address


ADDRESS = {
    "street": "Kerkstraat 10",
    "city": "Utrecht",
    "postal_code": "3511 AA",
}

CUSTOMER = {
    "name": "Sam Jansen",
    "email": "sam@example.com",
    "addresses": [ADDRESS],
}


def create_customer(client, **overrides):
    """POST a valid customer and return the parsed JSON body."""
    payload = {**CUSTOMER, **overrides}
    response = client.post("/api/customers", json=payload)
    assert response.status_code == 201, response.text
    return response.json()


# --------------------------------------------------------------------------
# POST /api/customers
# --------------------------------------------------------------------------


def test_create_customer(client):
    response = client.post("/api/customers", json=CUSTOMER)

    assert response.status_code == 201
    customer = response.json()
    assert customer["id"] is not None
    assert customer["name"] == "Sam Jansen"
    assert customer["email"] == "sam@example.com"
    assert customer["addresses"][0]["city"] == "Utrecht"


def test_create_customer_applies_address_defaults(client):
    customer = create_customer(client)

    address = customer["addresses"][0]
    assert address["country"] == "Netherlands"
    # CustomerRead reuses AddressBase as read schema, so only the public fields
    # are exposed: no primary key and no foreign key.
    assert set(address) == {"street", "city", "postal_code", "country"}


def test_create_customer_without_addresses(client):
    customer = create_customer(client, addresses=[])

    assert customer["addresses"] == []


def test_create_customer_normalises_postal_code(client):
    customer = create_customer(
        client,
        addresses=[{**ADDRESS, "postal_code": "  3511 aa  "}],
    )

    assert customer["addresses"][0]["postal_code"] == "3511 AA"


def test_create_customer_rejects_invalid_email(client):
    response = client.post("/api/customers", json={**CUSTOMER, "email": "geen-email"})

    assert response.status_code == 422


def test_create_customer_rejects_short_name(client):
    response = client.post("/api/customers", json={**CUSTOMER, "name": "A"})

    assert response.status_code == 422


def test_create_customer_rejects_short_postal_code(client):
    response = client.post(
        "/api/customers",
        json={**CUSTOMER, "addresses": [{**ADDRESS, "postal_code": "12"}]},
    )

    assert response.status_code == 422


# --------------------------------------------------------------------------
# GET /api/customers and GET /api/customers/{id}
# --------------------------------------------------------------------------


def test_list_customers_empty(client):
    response = client.get("/api/customers")

    assert response.status_code == 200
    assert response.json() == []


def test_list_customers_is_ordered_by_id(client):
    ids = [
        create_customer(client, email=f"klant{i}@example.com")["id"]
        for i in range(3)
    ]

    response = client.get("/api/customers")

    assert response.status_code == 200
    assert [customer["id"] for customer in response.json()] == ids
    assert ids == sorted(ids)


def test_get_customer(client):
    customer = create_customer(client)

    response = client.get(f"/api/customers/{customer['id']}")

    assert response.status_code == 200
    assert response.json()["email"] == "sam@example.com"


def test_get_customer_not_found(client):
    response = client.get("/api/customers/999")

    assert response.status_code == 404
    assert response.json() == {"detail": "Customer not found"}


# --------------------------------------------------------------------------
# PATCH /api/customers/{id}
# --------------------------------------------------------------------------


def test_patch_customer_updates_single_field(client):
    customer = create_customer(client)

    response = client.patch(
        f"/api/customers/{customer['id']}",
        json={"name": "Samantha Jansen"},
    )

    assert response.status_code == 200
    updated = response.json()
    assert updated["name"] == "Samantha Jansen"
    # Fields that were not sent stay untouched.
    assert updated["email"] == "sam@example.com"
    assert updated["addresses"][0]["city"] == "Utrecht"


def test_patch_customer_replaces_addresses(client):
    customer = create_customer(client)

    response = client.patch(
        f"/api/customers/{customer['id']}",
        json={"addresses": [{**ADDRESS, "street": "Dorpsstraat 5", "city": "Zeist"}]},
    )

    assert response.status_code == 200
    addresses = response.json()["addresses"]
    assert len(addresses) == 1
    assert addresses[0]["city"] == "Zeist"


def test_patch_customer_clears_addresses_with_empty_list(client):
    customer = create_customer(client)

    response = client.patch(f"/api/customers/{customer['id']}", json={"addresses": []})

    assert response.status_code == 200
    assert response.json()["addresses"] == []


def test_patch_customer_rejects_explicit_null(client):
    customer = create_customer(client)

    response = client.patch(f"/api/customers/{customer['id']}", json={"name": None})

    assert response.status_code == 422


def test_patch_customer_not_found(client):
    response = client.patch("/api/customers/999", json={"name": "Samantha"})

    assert response.status_code == 404


# --------------------------------------------------------------------------
# DELETE /api/customers/{id}
# --------------------------------------------------------------------------


def test_delete_customer(client):
    customer = create_customer(client)

    response = client.delete(f"/api/customers/{customer['id']}")

    assert response.status_code == 204
    assert response.content == b""
    assert client.get(f"/api/customers/{customer['id']}").status_code == 404


def test_delete_customer_removes_its_addresses(client, session):
    customer = create_customer(client)

    client.delete(f"/api/customers/{customer['id']}")

    # The relationship is configured with cascade_delete=True, so the child
    # rows must be gone as well.
    assert session.exec(select(Address)).all() == []


def test_delete_customer_not_found(client):
    response = client.delete("/api/customers/999")

    assert response.status_code == 404
    assert response.json() == {"detail": "Customer not found"}
