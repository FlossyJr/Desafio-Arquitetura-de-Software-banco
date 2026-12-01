import unittest

from bank_ledger.domain.document import mask_cpf, normalize_cpf
from bank_ledger.domain.errors import (
    AccountBlockedError,
    InsufficientFundsError,
    ValidationError,
)
from bank_ledger.domain.models import Account, AccountStatus, EntryType
from bank_ledger.domain.money import format_cents, parse_amount_to_cents
from bank_ledger.domain.timeutil import parse_client_instant, utc_now


def _account(balance: int = 1000, status: AccountStatus = AccountStatus.ACTIVE) -> Account:
    return Account("id", "Maria", "hash", "***", status, balance, 0, None, utc_now())


class MoneyTests(unittest.TestCase):
    def test_parses_valid_amounts(self) -> None:
        self.assertEqual(parse_amount_to_cents("10.50"), 1050)
        self.assertEqual(parse_amount_to_cents(10), 1000)
        self.assertEqual(parse_amount_to_cents(0.1), 10)
        self.assertEqual(parse_amount_to_cents("0.01"), 1)

    def test_rejects_invalid_amounts(self) -> None:
        for bad in ["abc", "0", "-5", "1.999", "NaN", "Infinity", None, True, [], "1e30", "999999999999"]:
            with self.subTest(bad=bad), self.assertRaises(ValidationError):
                parse_amount_to_cents(bad)

    def test_format(self) -> None:
        self.assertEqual(format_cents(5), "0.05")
        self.assertEqual(format_cents(123456), "1234.56")


class DocumentTests(unittest.TestCase):
    def test_valid_cpf_is_normalized_and_masked(self) -> None:
        digits = normalize_cpf("529.982.247-25")
        self.assertEqual(digits, "52998224725")
        self.assertEqual(mask_cpf(digits), "***.982.247-**")

    def test_invalid_cpf(self) -> None:
        for bad in ["", "123", "111.111.111-11", "529.982.247-24"]:
            with self.subTest(bad=bad), self.assertRaises(ValidationError):
                normalize_cpf(bad)


class AccountRuleTests(unittest.TestCase):
    def test_credit_and_debit(self) -> None:
        account = _account(1000)
        self.assertEqual(account.next_balance(EntryType.CREDIT, 500), 1500)
        self.assertEqual(account.next_balance(EntryType.DEBIT, 1000), 0)

    def test_cannot_overdraw(self) -> None:
        with self.assertRaises(InsufficientFundsError):
            _account(1000).next_balance(EntryType.DEBIT, 1001)

    def test_blocked_account_rejects_everything(self) -> None:
        for kind in EntryType:
            with self.subTest(kind=kind), self.assertRaises(AccountBlockedError):
                _account(status=AccountStatus.BLOCKED).next_balance(kind, 1)


class TimeTests(unittest.TestCase):
    def test_requires_timezone(self) -> None:
        with self.assertRaises(ValidationError):
            parse_client_instant("2026-01-01T10:00:00")
        with self.assertRaises(ValidationError):
            parse_client_instant("ontem")
        self.assertEqual(parse_client_instant("2026-01-01T10:00:00-03:00").hour, 13)


if __name__ == "__main__":
    unittest.main()
