"""Testes da CLI: format_report (puro) + run() (integracao via arquivo temp)."""

from datetime import datetime
from pathlib import Path

import pytest

from parlay_ev_tracker.cli import format_report, run
from parlay_ev_tracker.core.report import build_ev_report
from parlay_ev_tracker.core.settlement import settle_parlay
from parlay_ev_tracker.domain.models import Bet, Leg, Outcome, SettledBet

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
