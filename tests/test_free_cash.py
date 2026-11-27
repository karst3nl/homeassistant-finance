"""Tests für die Kennzahl „frei verfügbares Geld“ auf der Übersicht."""

from __future__ import annotations

import re
from datetime import date

import recurring
import salary
from starlette.testclient import TestClient
from stats import dashboard_data


def create_account(client: TestClient, name: str, initial_cents: int = 0) -> dict:
    response = client.post(
        "/api/accounts",
        json={
            "name": name,
            "type": "checking",
            "initial_balance_cents": initial_cents,
        },
    )
    assert response.status_code == 201, response.text
    return response.json()


def start_date() -> str:
    return date.today().replace(day=1).isoformat()


def recurring_rule(
    name: str,
    amount_cents: int,
    direction: str,
    account_id: int,
    *,
    to_account_id: int | None = None,
    interval: str = "monthly",
) -> dict:
    return {
        "name": name,
        "amount_cents": amount_cents,
        "direction": direction,
        "interval": interval,
        "account_id": account_id,
        "to_account_id": to_account_id,
        "start_date": start_date(),
    }


def test_frei_verfuegbares_geld_beruecksichtigt_saldo_und_plangroessen(client: TestClient) -> None:
    giro = create_account(client, "Giro", 100000)
    savings = create_account(client, "Sparkonto", 50000)

    recurring.create_rule(recurring_rule("Miete", 90000, "expense", giro["id"]))
    recurring.create_rule(
        recurring_rule("Versicherung", 120000, "expense", giro["id"], interval="yearly")
    )
    recurring.create_rule(recurring_rule("Zinsen", 50000, "income", giro["id"]))
    recurring.create_rule(
        recurring_rule("Sparrate", 30000, "transfer", giro["id"], to_account_id=savings["id"])
    )

    # Saldo 1500 € - 900 € Miete - 100 € Versicherung/Monat - 300 € Sparrate = 200 €.
    # Wiederkehrende Zinsen zählen nicht zusätzlich mit.
    assert dashboard_data()["free_cash_cents"] == 20000


def test_gehaltsregel_erhoeht_den_wert_nicht_zusaetzlich(client: TestClient) -> None:
    account = create_account(client, "Giro", 100000)
    salary.create_rule(
        {
            "name": "Monatsgehalt",
            "amount_cents": 250000,
            "account_id": account["id"],
            "start_date": start_date(),
        }
    )

    # Das Gehalt ist noch nicht gebucht und daher nicht im Saldo enthalten.
    assert dashboard_data()["free_cash_cents"] == 100000


def test_gebuchte_einnahmen_erhoehen_frei_verfuegbares_geld(client: TestClient) -> None:
    account = create_account(client, "Giro", 100000)
    response = client.post(
        "/api/transactions",
        json={
            "account_id": account["id"],
            "booking_date": start_date(),
            "amount_cents": 50000,
        },
    )
    assert response.status_code == 201, response.text

    assert dashboard_data()["free_cash_cents"] == 150000


def test_frei_verfuegbares_geld_ohne_regeln_ist_der_saldo(client: TestClient) -> None:
    create_account(client, "Giro", 75000)
    assert dashboard_data()["free_cash_cents"] == 75000


def test_frei_verfuegbares_geld_ohne_konten_ist_null(client: TestClient) -> None:
    assert dashboard_data()["free_cash_cents"] == 0


def test_dashboard_zeigt_frei_verfuegbares_geld_oben(client: TestClient) -> None:
    response = client.get("/")
    assert response.status_code == 200

    text = response.text
    assert "Frei verfügbares Geld" in text
    assert "Saldo − Fixkosten − geplante Umbuchungen" in text
    assert text.index("Frei verfügbares Geld") < text.index("Saldo gesamt")
    assert text.index("Saldo gesamt") < text.index("Ausgaben diesen Monat")


def test_monatsausgaben_sind_rot(client: TestClient) -> None:
    page = client.get("/").text
    assert re.search(
        r"Ausgaben diesen Monat</h2>\s*<p class=\"value negative\">",
        page,
    )


def test_negatives_frei_verfuegbares_geld_wird_gekennzeichnet(client: TestClient) -> None:
    account = create_account(client, "Giro", 10000)
    recurring.create_rule(recurring_rule("Miete", 20000, "expense", account["id"]))

    page = client.get("/").text
    assert 'class="value negative"' in page
    assert "-100,00 EUR" in page
