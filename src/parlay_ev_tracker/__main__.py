"""Permite rodar via `python -m parlay_ev_tracker <csv>`.

Caminho a prova de bala (independe do editable install):
    PYTHONPATH=src uv run python -m parlay_ev_tracker examples/sample.csv
"""

from parlay_ev_tracker.cli import run

if __name__ == "__main__":
    raise SystemExit(run())
