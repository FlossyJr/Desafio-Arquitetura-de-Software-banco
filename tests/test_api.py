import unittest

from .support import API_KEY, OTHER_CPF, VALID_CPF, BankTestCase

AUTH = {"X-API-Key": API_KEY}


def idem(key: str) -> dict[str, str]:
    return {**AUTH, "Idempotency-Key": key}


class ApiTests(BankTestCase):
    def setUp(self) -> None:
        super().setUp()
        self.client = self.make_client()

    def open(self, cpf: str = VALID_CPF) -> str:
        response = self.client.post("/v1/accounts", json={"holder_name": "Maria Silva", "document": cpf}, headers=AUTH)
        self.assertEqual(response.status_code, 201, response.get_data(as_text=True))
        return response.get_json()["id"]

    def test_health_endpoints_need_no_auth(self) -> None:
        self.assertEqual(self.client.get("/health/live").status_code, 200)
        self.assertEqual(self.client.get("/health/ready").status_code, 200)

    def test_authentication_required(self) -> None:
        self.assertEqual(self.client.get("/v1/accounts/x").status_code, 401)
        self.assertEqual(self.client.get("/v1/accounts/x", headers={"X-API-Key": "wrong"}).status_code, 401)

    def test_full_flow(self) -> None:
        account_id = self.open()
        created = self.client.post(
            f"/v1/accounts/{account_id}/entries",
            json={"type": "credit", "amount": "150.75", "description": "Depósito"},
            headers=idem("api-key-0001"),
        )
        self.assertEqual(created.status_code, 201)
        self.assertEqual(created.get_json()["balance_after"], "150.75")

        debit = self.client.post(
            f"/v1/accounts/{account_id}/entries",
            json={"type": "DEBIT", "amount": 50},
            headers=idem("api-key-0002"),
        )
        self.assertEqual(debit.status_code, 201)

        balance = self.client.get(f"/v1/accounts/{account_id}/balance", headers=AUTH).get_json()
        self.assertEqual(balance["balance"], "100.75")

        statement = self.client.get(f"/v1/accounts/{account_id}/entries", headers=AUTH).get_json()
        self.assertEqual([e["sequence"] for e in statement["items"]], [1, 2])
        self.assertIsNone(statement["next_after"])

        past = self.client.get(f"/v1/accounts/{account_id}/balance?at=2020-01-01T00:00:00Z", headers=AUTH)
        self.assertEqual(past.get_json()["balance"], "0.00")

        integrity = self.client.get(f"/v1/accounts/{account_id}/integrity", headers=AUTH).get_json()
        self.assertTrue(integrity["consistent"])

    def test_document_is_never_returned_in_clear(self) -> None:
        account_id = self.open()
        body = self.client.get(f"/v1/accounts/{account_id}", headers=AUTH).get_data(as_text=True)
        self.assertNotIn("52998224725", body)
        self.assertIn("***.982.247-**", body)

    def test_idempotent_replay_returns_200_and_header(self) -> None:
        account_id = self.open()
        payload = {"type": "CREDIT", "amount": "10.00"}
        first = self.client.post(f"/v1/accounts/{account_id}/entries", json=payload, headers=idem("retry-key-01"))
        again = self.client.post(f"/v1/accounts/{account_id}/entries", json=payload, headers=idem("retry-key-01"))
        self.assertEqual((first.status_code, again.status_code), (201, 200))
        self.assertEqual(again.headers["Idempotent-Replayed"], "true")
        self.assertEqual(first.get_json()["id"], again.get_json()["id"])

    def test_idempotency_conflict_is_409(self) -> None:
        account_id = self.open()
        self.client.post(f"/v1/accounts/{account_id}/entries", json={"type": "CREDIT", "amount": "10"}, headers=idem("retry-key-01"))
        clash = self.client.post(f"/v1/accounts/{account_id}/entries", json={"type": "CREDIT", "amount": "11"}, headers=idem("retry-key-01"))
        self.assertEqual(clash.status_code, 409)
        self.assertEqual(clash.get_json()["error"]["code"], "idempotency_conflict")

    def test_error_mapping(self) -> None:
        account_id = self.open()
        cases = [
            ({"type": "DEBIT", "amount": "1.00"}, idem("err-key-0001"), 422, "insufficient_funds"),
            ({"type": "WIRE", "amount": "1.00"}, idem("err-key-0002"), 422, "validation_error"),
            ({"type": "CREDIT", "amount": "1.005"}, idem("err-key-0003"), 422, "validation_error"),
            ({"type": "CREDIT", "amount": "-1"}, idem("err-key-0004"), 422, "validation_error"),
            ({"type": "CREDIT", "amount": "1.00"}, AUTH, 422, "validation_error"),  # sem Idempotency-Key
        ]
        for payload, headers, status, code in cases:
            with self.subTest(payload=payload):
                response = self.client.post(f"/v1/accounts/{account_id}/entries", json=payload, headers=headers)
                self.assertEqual(response.status_code, status)
                self.assertEqual(response.get_json()["error"]["code"], code)

    def test_not_found_and_duplicates(self) -> None:
        self.assertEqual(self.client.get("/v1/accounts/unknown", headers=AUTH).status_code, 404)
        self.open()
        again = self.client.post("/v1/accounts", json={"holder_name": "Outra Pessoa", "document": VALID_CPF}, headers=AUTH)
        self.assertEqual(again.status_code, 409)
        self.assertEqual(self.open(OTHER_CPF) != "", True)

    def test_malformed_requests(self) -> None:
        bad_json = self.client.post("/v1/accounts", data="{not json", content_type="application/json", headers=AUTH)
        self.assertEqual(bad_json.status_code, 422)
        wrong_type = self.client.post("/v1/accounts", data="x", content_type="text/plain", headers=AUTH)
        self.assertEqual(wrong_type.status_code, 422)
        too_big = self.client.post("/v1/accounts", data="x" * 20_000, content_type="application/json", headers=AUTH)
        self.assertEqual(too_big.status_code, 413)
        self.assertEqual(self.client.get("/v1/accounts/x/balance?at=garbage", headers=AUTH).status_code, 422)

    def test_blocked_account_via_api(self) -> None:
        account_id = self.open()
        self.assertEqual(self.client.post(f"/v1/accounts/{account_id}/block", headers=AUTH).status_code, 200)
        response = self.client.post(
            f"/v1/accounts/{account_id}/entries", json={"type": "CREDIT", "amount": "1"}, headers=idem("blocked-key-1")
        )
        self.assertEqual(response.get_json()["error"]["code"], "account_blocked")

    def test_request_id_is_propagated_and_security_headers_set(self) -> None:
        response = self.client.get("/health/live", headers={"X-Request-ID": "trace-123"})
        self.assertEqual(response.headers["X-Request-ID"], "trace-123")
        self.assertEqual(response.headers["Cache-Control"], "no-store")
        self.assertEqual(response.headers["X-Content-Type-Options"], "nosniff")

    def test_database_busy_translates_to_503_with_retry_after(self) -> None:
        from bank_ledger.domain.errors import TemporarilyUnavailableError

        account_id = self.open()

        def boom(*args, **kwargs):  # type: ignore[no-untyped-def]
            raise TemporarilyUnavailableError("ocupado")

        self.services.ledger.record_entry = boom  # type: ignore[method-assign]
        response = self.client.post(
            f"/v1/accounts/{account_id}/entries", json={"type": "CREDIT", "amount": "1"}, headers=idem("busy-key-001")
        )
        self.assertEqual(response.status_code, 503)
        self.assertEqual(response.headers["Retry-After"], "1")

    def test_unexpected_errors_do_not_leak_details(self) -> None:
        def boom(*args, **kwargs):  # type: ignore[no-untyped-def]
            raise RuntimeError("segredo-interno")

        self.services.accounts.get_account = boom  # type: ignore[method-assign]
        client = self.make_client()
        with self.assertLogs("bank_ledger.http", level="ERROR"):
            response = client.get("/v1/accounts/abc", headers=AUTH)
        self.assertEqual(response.status_code, 500)
        self.assertNotIn("segredo-interno", response.get_data(as_text=True))


if __name__ == "__main__":
    unittest.main()
