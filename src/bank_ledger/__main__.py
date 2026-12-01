"""Execução local: python -m bank_ledger"""

from __future__ import annotations

from .bootstrap import build_app, configure_logging
from .config import ConfigurationError, Settings


def main() -> int:
    try:
        settings = Settings.from_env()
    except ConfigurationError as exc:
        print(f"Erro de configuração: {exc}")
        return 2
    configure_logging(settings.log_level)
    app = build_app(settings)
    # Servidor de desenvolvimento do Flask.
    app.run(host=settings.host, port=settings.port, threaded=True)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
