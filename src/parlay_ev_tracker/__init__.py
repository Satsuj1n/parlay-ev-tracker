def main() -> None:
    """Entrypoint do console script (delega para a CLI)."""
    from parlay_ev_tracker.cli import run

    raise SystemExit(run())
