"""Testes da CLI: format_report (puro) + run() (integracao via arquivo temp)."""

from datetime import datetime
from pathlib import Path

import pytest

from parlay_ev_tracker.cli import format_odds, format_report, run
from parlay_ev_tracker.core.report import build_ev_report
from parlay_ev_tracker.core.settlement import settle_parlay
from parlay_ev_tracker.domain.models import Bet, Leg, Outcome, SettledBet
from parlay_ev_tracker.gateways.odds_api_gateway import EventOdds, MarketOdds, OutcomeOdds

pytestmark = pytest.mark.unit

CSV_HEADER = "bet_id,placed_at,stake,event,market,selection,odds,outcome\n"


def _settled(odds, outcomes, stake: float = 10.0) -> SettledBet:
    legs = tuple(Leg(market="m", selection="s", odds=o) for o in odds)
    bet = Bet(legs=legs, stake=stake, placed_at=datetime(2026, 6, 5))
    return SettledBet(bet=bet, result=settle_parlay(bet, list(outcomes)))


class TestFormatReport:
    def test_includes_key_metrics(self) -> None:
        report = build_ev_report([_settled([2.0, 3.0], [Outcome.WIN, Outcome.WIN])])
        out = format_report(report, n_pending=2)
        assert "ROI" in out
        assert "teorico" in out
        assert "pendentes: 2" in out

    def test_small_sample_warning_present(self) -> None:
        report = build_ev_report([_settled([2.0, 3.0], [Outcome.WIN, Outcome.WIN])])
        assert "Amostra pequena" in format_report(report)


class TestRun:
    def test_runs_on_csv_and_prints_report(self, tmp_path: Path, capsys) -> None:
        csv = tmp_path / "bets.csv"
        csv.write_text(
            CSV_HEADER
            + "1,2026-06-05,10,Fla x Pal,corners,over,1.8,win\n"
            + "1,2026-06-05,10,Fla x Pal,goals,btts,1.9,win\n"
        )
        code = run([str(csv)])
        out = capsys.readouterr().out
        assert code == 0
        assert "Relatorio de EV" in out
        assert "ROI" in out

    def test_bankroll_flag_prints_curve(self, tmp_path: Path, capsys) -> None:
        csv = tmp_path / "bets.csv"
        csv.write_text(CSV_HEADER + "1,2026-06-05,10,,m,s,2.0,win\n")
        code = run([str(csv), "--bankroll", "100"])
        out = capsys.readouterr().out
        assert code == 0
        assert "Banca" in out

    def test_all_pending_prints_nothing_settled(self, tmp_path: Path, capsys) -> None:
        csv = tmp_path / "bets.csv"
        csv.write_text(CSV_HEADER + "1,2026-06-05,10,,m,s,2.0,pending\n")
        code = run([str(csv)])
        out = capsys.readouterr().out
        assert code == 0
        assert "Nenhuma combinada liquidada" in out

    def test_missing_file_returns_error_code(self, tmp_path: Path) -> None:
        assert run([str(tmp_path / "naoexiste.csv")]) == 2

    def test_malformed_csv_returns_error_code(self, tmp_path: Path) -> None:
        csv = tmp_path / "bad.csv"
        csv.write_text(CSV_HEADER + "1,2026-06-05,10,,m,s,0.5,win\n")  # odds <= 1.0
        assert run([str(csv)]) == 2


# --- Entrada hostil / fronteira (auditoria adversarial) --------------------


def test_truncated_row_returns_exit_code_2(tmp_path: Path, capsys) -> None:
    # Linha com menos colunas que o header -> erro tratado (exit 2), nao traceback.
    csv = tmp_path / "trunc.csv"
    csv.write_text(CSV_HEADER + "1,2026-06-05,10,,m,s,2.0\n")
    code = run([str(csv)])
    err = capsys.readouterr().err
    assert code == 2
    assert "Erro ao ler" in err


def test_csv_with_bom_header_parses_successfully(tmp_path: Path, capsys) -> None:
    # Exports de Excel/Sheets vem com BOM UTF-8; utf-8-sig deve absorve-lo.
    csv = tmp_path / "bom.csv"
    csv.write_bytes(
        b"\xef\xbb\xbf" + (CSV_HEADER + "1,2026-06-05,10,,m,s,2.0,win\n").encode("utf-8")
    )
    code = run([str(csv)])
    out = capsys.readouterr().out
    assert code == 0
    assert "Relatorio de EV" in out


def test_negative_margin_returns_exit_code_2(tmp_path: Path, capsys) -> None:
    csv = tmp_path / "ok.csv"
    csv.write_text(CSV_HEADER + "1,2026-06-05,10,,m,s,2.0,win\n")
    code = run([str(csv), "--margin", "-0.5"])
    err = capsys.readouterr().err
    assert code == 2
    assert err != ""


def test_nan_margin_does_not_poison_report(tmp_path: Path, capsys) -> None:
    csv = tmp_path / "ok.csv"
    csv.write_text(CSV_HEADER + "1,2026-06-05,10,,m,s,2.0,win\n")
    code = run([str(csv), "--margin", "nan"])
    captured = capsys.readouterr()
    assert code == 2
    assert "nan" not in captured.out.lower()


def test_nonpositive_bankroll_returns_error_and_stderr(tmp_path: Path, capsys) -> None:
    csv = tmp_path / "ok.csv"
    csv.write_text(CSV_HEADER + "1,2026-06-05,10,,m,s,2.0,win\n")
    code = run([str(csv), "--bankroll", "0"])
    err = capsys.readouterr().err
    assert code == 2
    assert "banca" in err.lower()


# --- EV teorico exato (market_odds) na saida da CLI -------------------------

CSV_HEADER_MO = "bet_id,placed_at,stake,event,market,selection,odds,market_odds,outcome\n"


def _settled_mo(legs_data, outcomes, stake: float = 10.0) -> SettledBet:
    legs = tuple(Leg(market="m", selection="s", odds=o, market_odds=mo) for o, mo in legs_data)
    bet = Bet(legs=legs, stake=stake, placed_at=datetime(2026, 6, 5))
    return SettledBet(bet=bet, result=settle_parlay(bet, list(outcomes)))


class TestFormatReportExact:
    def test_shows_exact_line_when_available(self) -> None:
        settled = [_settled_mo([(1.91, (1.91, 1.91))], [Outcome.WIN])]
        assert "exato" in format_report(build_ev_report(settled)).lower()

    def test_omits_exact_line_when_unavailable(self) -> None:
        report = build_ev_report([_settled([2.0, 3.0], [Outcome.WIN, Outcome.WIN])])
        assert "exato" not in format_report(report).lower()


def test_run_with_market_odds_column_shows_exact(tmp_path: Path, capsys) -> None:
    csv = tmp_path / "bets.csv"
    csv.write_text(CSV_HEADER_MO + "1,2026-06-05,10,Fla,corners,over,1.91,1.91|1.91,win\n")
    code = run([str(csv)])
    out = capsys.readouterr().out
    assert code == 0
    assert "exato" in out.lower()


class TestFormatReportExactDetails:
    def test_exact_line_shows_value_fraction_and_footer(self) -> None:
        # asserts fortes: valor formatado, fracao de cobertura e rodape '** exato'
        report = build_ev_report([_settled_mo([(1.91, (1.91, 1.91))], [Outcome.WIN])])
        out = format_report(report)
        assert f"R$ {report.avg_exact_theoretical_return_per_unit:.2f}" in out
        assert f"{report.n_with_market_odds}/{report.n_bets} combinadas" in out
        assert "** exato" in out

    def test_partial_coverage_shows_k_of_n_fraction(self) -> None:
        # 1 combinada com market_odds, outra sem -> fracao "1/2" (k < N)
        settled = [
            _settled_mo([(1.91, (1.91, 1.91))], [Outcome.WIN]),
            _settled([2.0, 3.0], [Outcome.WIN, Outcome.WIN]),
        ]
        out = format_report(build_ev_report(settled))
        assert "1/2 combinadas" in out


def test_warns_on_few_decided_even_with_many_bets() -> None:
    # muitas combinadas mas poucas DECIDIDAS (resto VOID) -> aviso presente
    settled = [_settled([2.0], [Outcome.VOID]) for _ in range(35)]
    settled += [_settled([2.0], [Outcome.WIN]) for _ in range(2)]
    assert "Amostra pequena" in format_report(build_ev_report(settled))


def test_no_warning_when_enough_decided() -> None:
    settled = [_settled([2.0], [Outcome.WIN]) for _ in range(30)]
    assert "Amostra pequena" not in format_report(build_ev_report(settled))


def test_shows_both_implied_bases() -> None:
    # TODO #4: implied por aposta (equal) e por R$ (stake-weighted), cada uma com
    # o VALOR certo na POSICAO certa (swap de posicoes/valor deve quebrar aqui)
    settled = [
        _settled([2.0], [Outcome.WIN], stake=100.0),  # implied 0.5
        _settled([4.0], [Outcome.LOSE], stake=10.0),  # implied 0.25
    ]
    report = build_ev_report(settled)
    out = format_report(report)
    assert f"{report.avg_implied_win_prob * 100:.1f}% por aposta" in out
    assert f"{report.avg_implied_win_prob_weighted * 100:.1f}% por R$" in out
    # valores genuinamente distintos (37.5% vs 47.7%) -- nao e o mesmo numero 2x
    assert report.avg_implied_win_prob != pytest.approx(report.avg_implied_win_prob_weighted)


# --- Subcomando odds + format_odds (gateway de odds via API) ----------------


def _event(
    home: str = "Fla",
    away: str = "Pal",
    market_key: str = "h2h",
    outcomes: tuple[tuple[str, float], ...] = (("Fla", 1.91), ("Pal", 1.95)),
) -> EventOdds:
    return EventOdds(
        event_id="e1",
        home=home,
        away=away,
        commence_time="2026-06-10T20:00:00Z",
        markets=(
            MarketOdds(key=market_key, outcomes=tuple(OutcomeOdds(n, p) for n, p in outcomes)),
        ),
    )


class TestFormatOdds:
    def test_shows_prices_and_overround(self) -> None:
        out = format_odds([_event()])
        assert "Fla @ 1.91" in out
        assert "Pal @ 1.95" in out
        assert "overround" in out

    def test_empty_events(self) -> None:
        assert "Nenhum evento" in format_odds([])

    def test_event_without_markets(self) -> None:
        ev = EventOdds(event_id="e", home="A", away="B", commence_time="t", markets=())
        assert "sem bookmaker" in format_odds([ev])


def test_odds_subcommand_without_key_returns_2(monkeypatch, capsys) -> None:
    monkeypatch.delenv("ODDS_API_KEY", raising=False)
    code = run(["odds", "soccer_x"])
    err = capsys.readouterr().err
    assert code == 2
    assert "ODDS_API_KEY" in err


def test_odds_subcommand_success_prints_overround(monkeypatch, capsys) -> None:
    # injeta fetch_odds (sem rede) e uma key falsa -> caminho de sucesso da CLI
    monkeypatch.setenv("ODDS_API_KEY", "fake")
    monkeypatch.setattr("parlay_ev_tracker.cli.fetch_odds", lambda *a, **k: [_event()])
    code = run(["odds", "soccer_x"])
    out = capsys.readouterr().out
    assert code == 0
    assert "overround" in out
    assert "Fla @ 1.91" in out


# --- report --save-db / --from-db (persistencia SQLite via CLI) -------------


def test_report_save_db_then_from_db_round_trips(tmp_path: Path, capsys) -> None:
    csv = tmp_path / "bets.csv"
    csv.write_text(CSV_HEADER + "1,2026-06-05,10,Fla,corners,over,1.8,win\n")
    db = tmp_path / "bets.db"
    assert run([str(csv), "--save-db", str(db)]) == 0  # reporta do CSV e persiste
    capsys.readouterr()
    code = run(["report", "--from-db", str(db)])  # reporta a partir do DB
    out = capsys.readouterr().out
    assert code == 0
    assert "Relatorio de EV" in out


def test_report_from_db_empty_says_nothing_settled(tmp_path: Path, capsys) -> None:
    db = tmp_path / "empty.db"  # nao existe -> init_db cria schema vazio -> []
    code = run(["report", "--from-db", str(db)])
    out = capsys.readouterr().out
    assert code == 0
    assert "Nenhuma combinada" in out


# --- report --strategy (simulacao de staking via CLI) ----------------------


def test_report_strategy_flat_prints_simulation(tmp_path: Path, capsys) -> None:
    csv = tmp_path / "bets.csv"
    csv.write_text(CSV_HEADER + "1,2026-06-05,10,,m,s,2.0,win\n")
    code = run([str(csv), "--bankroll", "100", "--strategy", "flat", "--stake", "10"])
    out = capsys.readouterr().out
    assert code == 0
    assert "Simulacao (flat" in out


def test_report_strategy_without_bankroll_errors(tmp_path: Path, capsys) -> None:
    csv = tmp_path / "bets.csv"
    csv.write_text(CSV_HEADER + "1,2026-06-05,10,,m,s,2.0,win\n")
    code = run([str(csv), "--strategy", "flat", "--stake", "10"])
    err = capsys.readouterr().err
    assert code == 2
    assert "bankroll" in err.lower()


def test_report_strategy_invalid_param_errors(tmp_path: Path, capsys) -> None:
    # percent com fraction > 1 -> PercentStake rejeita -> exit 2 (erro tratado)
    csv = tmp_path / "bets.csv"
    csv.write_text(CSV_HEADER + "1,2026-06-05,10,,m,s,2.0,win\n")
    code = run([str(csv), "--bankroll", "100", "--strategy", "percent", "--stake", "5"])
    err = capsys.readouterr().err
    assert code == 2
    assert err != ""


def test_report_strategy_kelly_does_not_bet(tmp_path: Path, capsys) -> None:
    # Kelly em combinada -EV nao aposta -> banca termina = inicial (a tese)
    csv = tmp_path / "bets.csv"
    csv.write_text(CSV_HEADER + "1,2026-06-05,10,,m,s,2.0,win\n")
    code = run([str(csv), "--bankroll", "100", "--strategy", "kelly", "--stake", "0.5"])
    out = capsys.readouterr().out
    assert code == 0
    assert "Simulacao (kelly" in out
    assert "R$ 100.00 -> R$ 100.00" in out


def test_report_strategy_without_stake_errors(tmp_path: Path, capsys) -> None:
    # --strategy com --bankroll mas SEM --stake -> _build_strategy levanta -> exit 2
    csv = tmp_path / "bets.csv"
    csv.write_text(CSV_HEADER + "1,2026-06-05,10,,m,s,2.0,win\n")
    code = run([str(csv), "--bankroll", "100", "--strategy", "flat"])
    err = capsys.readouterr().err
    assert code == 2
    assert "stake" in err.lower()


def test_report_save_db_failure_returns_2(tmp_path: Path, capsys) -> None:
    csv = tmp_path / "bets.csv"
    csv.write_text(CSV_HEADER + "1,2026-06-05,10,,m,s,2.0,win\n")
    bad = tmp_path / "dir_inexistente" / "x.db"  # diretorio-pai nao existe
    code = run([str(csv), "--save-db", str(bad)])
    err = capsys.readouterr().err
    assert code == 2
    assert err != ""


def test_report_from_db_corrupt_returns_2(tmp_path: Path, capsys) -> None:
    bad = tmp_path / "garbage.db"
    bad.write_text("isto nao e um banco sqlite\n")
    code = run(["report", "--from-db", str(bad)])
    err = capsys.readouterr().err
    assert code == 2
    assert err != ""


def test_report_from_db_and_csv_warns_precedence(tmp_path: Path, capsys) -> None:
    csv = tmp_path / "bets.csv"
    csv.write_text(CSV_HEADER + "1,2026-06-05,10,,m,s,2.0,win\n")
    db = tmp_path / "x.db"  # vazio -> le do DB; CSV ignorado com aviso
    code = run([str(csv), "--from-db", str(db)])
    err = capsys.readouterr().err
    assert code == 0
    assert "from-db" in err.lower() or "precedencia" in err.lower()


def test_odds_network_error_returns_2(monkeypatch, capsys) -> None:
    monkeypatch.setenv("ODDS_API_KEY", "fake")

    def boom(*args, **kwargs):
        raise OSError("conexao recusada")

    monkeypatch.setattr("parlay_ev_tracker.cli.fetch_odds", boom)
    code = run(["odds", "soccer_x"])
    err = capsys.readouterr().err
    assert code == 2
    assert "rede" in err.lower()


def test_odds_malformed_response_returns_2(monkeypatch, capsys) -> None:
    monkeypatch.setenv("ODDS_API_KEY", "fake")

    def boom(*args, **kwargs):
        raise ValueError("formato inesperado")

    monkeypatch.setattr("parlay_ev_tracker.cli.fetch_odds", boom)
    code = run(["odds", "soccer_x"])
    err = capsys.readouterr().err
    assert code == 2
    assert "consultar odds" in err.lower()


def test_format_odds_empty_outcomes_shows_nd() -> None:
    # mercado sem vias -> market_overround levanta ValueError -> "overround n/d"
    ev = EventOdds(
        event_id="e",
        home="A",
        away="B",
        commence_time="t",
        markets=(MarketOdds(key="h2h", outcomes=()),),
    )
    assert "n/d" in format_odds([ev])
