"""Permite ejecutar `python -m rentals` cuando src/ está en PYTHONPATH."""

from rentals.cli import main

if __name__ == "__main__":
    raise SystemExit(main())
