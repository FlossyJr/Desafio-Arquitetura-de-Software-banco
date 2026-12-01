import sqlite3
import unittest

from bank_ledger.domain.errors import (
    AccountBlockedError,
    AccountNotFoundError,
    DuplicateAccountError,
    IdempotencyConflictError,
    InsufficientFundsError,
    ValidationError,
)
from bank_ledger.domain.models import EntryType

from .support import OTHER_CPF, VALID_CPF, BankTestCase


class AccountTests(BankTestCase):
    def test_open_account_masks_and_hashes_document(self) -> None:
        account = self.new_account()
        self.assertEqual(account.balance_cents, 0)
        self.assertEqual(account.document_masked, "***.982.247-**")
        self.assertNotIn("52998224725", account.document_hash)
        conn = self.database.connect()
        try:
            dump = " ".join(str(tuple(r)) for r in conn.execute("SELECT * FROM accounts"))
        finally:
            conn.close()
        self.assertNotIn("52998224725", dump)  # CPF puro nunca é persistido

    def test_duplicate_document_is_rejected(self) -> None:
        self.new_account()
        with self.assertRaises(DuplicateAccountError):
            self.new_account(VALID_CPF.replace(".", "").replace("-", ""))  # mesma pessoa, outro formato

    def test_invalid_holder_name(self) -> None:
        with self.assertRaises(ValidationError):
            self.accounts.open_account("A", VALID_CPF)

    def test_unknown_account(self) -> None:
        with self.assertRaises(AccountNotFoundError):
            self.accounts.get_account("nope")


class LedgerTests(BankTestCase):
    def test_credit_then_debit_updates_balance(self) -> None:
        acc = self.new_account()
        self.ledger.record_entry(acc.id, EntryType.CREDIT, 10_000, "key-credit-1")
        entry, replayed = self.ledger.record_entry(acc.id, EntryType.DEBIT, 2_500, "key-debit-01")
        self.assertFalse(replayed)
        self.assertEqual(entry.sequence, 2)
        self.assertEqual(entry.balance_after_cents, 7_500)
        self.assertEqual(self.balances.get_balance(acc.id).balance_cents, 7_500)

    def test_insufficient_funds_leaves_no_trace(self) -> None:
        acc = self.new_account()
        self.ledger.record_entry(acc.id, EntryType.CREDIT, 1_000, "key-credit-1")
        with self.assertRaises(InsufficientFundsError):
            self.ledger.record_entry(acc.id, EntryType.DEBIT, 1_001, "key-debit-01")
        self.assertEqual(len(self.ledger.list_entries(acc.id)), 1)
        self.assertEqual(self.balances.get_balance(acc.id).balance_cents, 1_000)

    def test_idempotent_replay_returns_same_entry_without_double_posting(self) -> None:
        acc = self.new_account()
        first, r1 = self.ledger.record_entry(acc.id, EntryType.CREDIT, 5_000, "same-key-001")
        second, r2 = self.ledger.record_entry(acc.id, EntryType.CREDIT, 5_000, "same-key-001")
        self.assertFalse(r1)
        self.assertTrue(r2)
        self.assertEqual(first.id, second.id)
        self.assertEqual(self.balances.get_balance(acc.id).balance_cents, 5_000)

    def test_idempotency_key_reused_with_different_payload_conflicts(self) -> None:
        acc = self.new_account()
        self.ledger.record_entry(acc.id, EntryType.CREDIT, 5_000, "same-key-001")
        with self.assertRaises(IdempotencyConflictError):
            self.ledger.record_entry(acc.id, EntryType.CREDIT, 9_999, "same-key-001")

    def test_idempotency_key_is_scoped_per_account(self) -> None:
        a, b = self.new_account(), self.new_account(OTHER_CPF)
        self.ledger.record_entry(a.id, EntryType.CREDIT, 100, "shared-key-01")
        _, replayed = self.ledger.record_entry(b.id, EntryType.CREDIT, 100, "shared-key-01")
        self.assertFalse(replayed)

    def test_missing_or_malformed_idempotency_key(self) -> None:
        acc = self.new_account()
        for bad in ["", "short", "has space in it", "x" * 65]:
            with self.subTest(bad=bad), self.assertRaises(ValidationError):
                self.ledger.record_entry(acc.id, EntryType.CREDIT, 100, bad)

    def test_blocked_account_rejects_entries(self) -> None:
        acc = self.new_account()
        self.accounts.block_account(acc.id)
        with self.assertRaises(AccountBlockedError):
            self.ledger.record_entry(acc.id, EntryType.CREDIT, 100, "key-blocked-1")

    def test_pagination(self) -> None:
        acc = self.new_account()
        for i in range(5):
            self.ledger.record_entry(acc.id, EntryType.CREDIT, 100, f"key-page-{i:03d}")
        page1 = self.ledger.list_entries(acc.id, 0, 2)
        page2 = self.ledger.list_entries(acc.id, page1[-1].sequence, 10)
        self.assertEqual([e.sequence for e in page1], [1, 2])
        self.assertEqual([e.sequence for e in page2], [3, 4, 5])

    def test_ledger_is_append_only_at_database_level(self) -> None:
        acc = self.new_account()
        self.ledger.record_entry(acc.id, EntryType.CREDIT, 100, "key-immutable")
        conn = self.database.connect()
        try:
            with self.assertRaises(sqlite3.DatabaseError):
                conn.execute("UPDATE ledger_entries SET amount_cents = 1")
            with self.assertRaises(sqlite3.DatabaseError):
                conn.execute("DELETE FROM ledger_entries")
        finally:
            conn.close()


class BalanceAtInstantTests(BankTestCase):
    def test_balance_at_past_instants(self) -> None:
        acc = self.new_account()
        t0 = self.clock.current
        self.clock.advance(hours=1)
        self.ledger.record_entry(acc.id, EntryType.CREDIT, 10_000, "key-time-001")  # 13:00 -> 100,00
        t1 = self.clock.current
        self.clock.advance(hours=1)
        self.ledger.record_entry(acc.id, EntryType.DEBIT, 3_000, "key-time-002")  # 14:00 -> 70,00
        t2 = self.clock.current
        self.clock.advance(hours=1)
        self.ledger.record_entry(acc.id, EntryType.CREDIT, 500, "key-time-003")  # 15:00 -> 75,00

        self.assertEqual(self.balances.get_balance(acc.id, t0).balance_cents, 0)
        self.assertEqual(self.balances.get_balance(acc.id, t1).balance_cents, 10_000)  # limite inclusivo
        self.assertEqual(self.balances.get_balance(acc.id, t2).balance_cents, 7_000)
        self.assertEqual(self.balances.get_balance(acc.id, self.clock.current).balance_cents, 7_500)
        self.assertEqual(self.balances.get_balance(acc.id).balance_cents, 7_500)

    def test_entries_in_same_instant_are_ordered_by_sequence(self) -> None:
        acc = self.new_account()
        self.ledger.record_entry(acc.id, EntryType.CREDIT, 1_000, "key-same-t-01")
        self.ledger.record_entry(acc.id, EntryType.DEBIT, 400, "key-same-t-02")
        self.assertEqual(self.balances.get_balance(acc.id, self.clock.current).balance_cents, 600)

    def test_clock_regression_never_reorders_ledger(self) -> None:
        acc = self.new_account()
        self.clock.advance(hours=1)
        e1, _ = self.ledger.record_entry(acc.id, EntryType.CREDIT, 100, "key-clock-001")
        self.clock.advance(hours=-1)  # relógio do servidor voltou
        e2, _ = self.ledger.record_entry(acc.id, EntryType.CREDIT, 100, "key-clock-002")
        self.assertGreaterEqual(e2.recorded_at, e1.recorded_at)


class IntegrityTests(BankTestCase):
    def test_integrity_ok_after_operations(self) -> None:
        acc = self.new_account()
        self.ledger.record_entry(acc.id, EntryType.CREDIT, 9_000, "key-integ-001")
        self.ledger.record_entry(acc.id, EntryType.DEBIT, 1_234, "key-integ-002")
        report = self.balances.verify_integrity(acc.id)
        self.assertTrue(report.consistent)
        self.assertEqual(report.ledger_balance_cents, 7_766)

    def test_integrity_detects_tampering_of_materialized_balance(self) -> None:
        acc = self.new_account()
        self.ledger.record_entry(acc.id, EntryType.CREDIT, 9_000, "key-integ-001")
        conn = self.database.connect()
        try:
            conn.execute("UPDATE accounts SET balance_cents = 1 WHERE id = ?", (acc.id,))
        finally:
            conn.close()
        with self.assertLogs("bank_ledger.application", level="ERROR"):
            self.assertFalse(self.balances.verify_integrity(acc.id).consistent)

    def test_failed_transaction_rolls_back_everything(self) -> None:
        acc = self.new_account()
        original = self.ledger._uow  # noqa: SLF001

        def failing_factory(*, write: bool):  # type: ignore[no-untyped-def]
            uow = original(write=write)
            real_update = None

            class Wrapper:
                def __enter__(self_inner):  # type: ignore[no-untyped-def]
                    nonlocal real_update
                    uow.__enter__()
                    real_update = uow.accounts.update_balance

                    def boom(*args, **kwargs):  # type: ignore[no-untyped-def]
                        raise RuntimeError("falha simulada após gravar o lançamento")

                    uow.accounts.update_balance = boom  # type: ignore[method-assign]
                    return uow

                def __exit__(self_inner, *exc):  # type: ignore[no-untyped-def]
                    return uow.__exit__(*exc)

            return Wrapper()

        self.ledger._uow = failing_factory  # type: ignore[assignment] # noqa: SLF001
        with self.assertRaises(RuntimeError):
            self.ledger.record_entry(acc.id, EntryType.CREDIT, 100, "key-rollback-1")
        self.ledger._uow = original  # noqa: SLF001
        self.assertEqual(self.ledger.list_entries(acc.id), [])  # lançamento desfeito: tudo ou nada
        self.assertTrue(self.balances.verify_integrity(acc.id).consistent)


if __name__ == "__main__":
    unittest.main()
