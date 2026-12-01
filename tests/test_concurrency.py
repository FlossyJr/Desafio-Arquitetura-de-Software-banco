import threading
import unittest
from concurrent.futures import ThreadPoolExecutor

from bank_ledger.domain.errors import InsufficientFundsError
from bank_ledger.domain.models import EntryType

from .support import BankTestCase


class ConcurrencyTests(BankTestCase):
    def test_parallel_credits_and_debits_keep_balance_exact(self) -> None:
        acc = self.new_account()
        self.ledger.record_entry(acc.id, EntryType.CREDIT, 100_000, "key-seed-0001")

        def work(i: int) -> None:
            kind = EntryType.CREDIT if i % 2 == 0 else EntryType.DEBIT
            self.ledger.record_entry(acc.id, kind, 100, f"key-par-{i:05d}")

        with ThreadPoolExecutor(max_workers=16) as pool:
            list(pool.map(work, range(200)))  # 100 créditos e 100 débitos de R$ 1,00

        self.assertEqual(self.balances.get_balance(acc.id).balance_cents, 100_000)
        entries = self.ledger.list_entries(acc.id, 0, 200)
        self.assertEqual(len(self.ledger.list_entries(acc.id, 200, 200)), 1)  # total de 201 lançamentos
        self.assertEqual([e.sequence for e in entries], list(range(1, 201)))  # sem buracos nem duplicatas
        self.assertTrue(self.balances.verify_integrity(acc.id).consistent)

    def test_concurrent_debits_never_overdraw(self) -> None:
        acc = self.new_account()
        self.ledger.record_entry(acc.id, EntryType.CREDIT, 1_000, "key-seed-0001")  # R$ 10,00
        outcomes: list[str] = []
        lock = threading.Lock()

        def debit(i: int) -> None:
            try:
                self.ledger.record_entry(acc.id, EntryType.DEBIT, 300, f"key-debit-{i:04d}")
                result = "ok"
            except InsufficientFundsError:
                result = "refused"
            with lock:
                outcomes.append(result)

        with ThreadPoolExecutor(max_workers=12) as pool:
            list(pool.map(debit, range(30)))

        self.assertEqual(outcomes.count("ok"), 3)  # 3 x 3,00 = 9,00; o resto é recusado
        self.assertEqual(self.balances.get_balance(acc.id).balance_cents, 100)
        self.assertTrue(self.balances.verify_integrity(acc.id).consistent)

    def test_concurrent_retries_with_same_idempotency_key_post_once(self) -> None:
        acc = self.new_account()

        def retry(_: int) -> bool:
            return self.ledger.record_entry(acc.id, EntryType.CREDIT, 777, "same-key-retry")[1]

        with ThreadPoolExecutor(max_workers=10) as pool:
            replays = list(pool.map(retry, range(20)))

        self.assertEqual(replays.count(False), 1)  # exatamente um processamento real
        self.assertEqual(self.balances.get_balance(acc.id).balance_cents, 777)

    def test_readers_are_not_blocked_by_writers(self) -> None:
        acc = self.new_account()
        stop = threading.Event()
        errors: list[BaseException] = []

        def writer() -> None:
            i = 0
            while not stop.is_set():
                self.ledger.record_entry(acc.id, EntryType.CREDIT, 1, f"key-w-{i:06d}")
                i += 1

        def reader() -> None:
            try:
                for _ in range(100):
                    report = self.balances.verify_integrity(acc.id)
                    assert report.consistent  # snapshot sempre consistente, mesmo com escrita em curso
            except BaseException as exc:  # noqa: BLE001
                errors.append(exc)

        w = threading.Thread(target=writer)
        w.start()
        reader()
        stop.set()
        w.join()
        self.assertEqual(errors, [])


if __name__ == "__main__":
    unittest.main()
