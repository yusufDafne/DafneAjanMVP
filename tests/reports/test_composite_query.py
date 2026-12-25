import asyncio
import sys
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "server" / "src"))

from nora.modules.administration.admin_registry import AdminRegistryStore  # noqa: E402
from nora.modules.conversations.agent_engine import AgentEngine  # noqa: E402
from nora.modules.knowledge.query_recipes import currency_group_by  # noqa: E402
from nora.modules.reports.composite_query import evaluate, run_composite, step_table  # noqa: E402
from nora.modules.reports.report_tools import flag_future_dates, handle_report_tool  # noqa: E402

CASH = {"giris": {"groups": [{"key": ["LYD"], "count": 2, "sum:Tutar": 100.0},
                             {"key": ["USD"], "count": 1, "sum:Tutar": 30.0}], "matchedRows": 3},
        "cikis": {"groups": [{"key": ["LYD"], "count": 4, "sum:Tutar": 160.5}], "matchedRows": 4}}


class FakeGas:
    def __init__(self, answers):
        self.answers, self.calls = answers, []

    async def call(self, action, params):
        self.calls.append((action, params))
        answer = self.answers[params["filters"][0]["value"]]
        if isinstance(answer, Exception):
            raise answer
        return answer


def run(args, gas):
    return asyncio.run(run_composite(args, gas=gas, sources=None))


def cash_args(expr="giris - cikis"):
    step = lambda name: {"id": name, "spreadsheetId": "KASA", "sheetName": "Data_Cash", "value": "sum:Tutar",  # noqa: E731
                         "groupBy": ["Para Birimi"], "limit": 1, "sort": {"by": "Tutar"},
                         "filters": [{"column": "Giriş / Çıkış", "op": "eq", "value": name}]}
    return {"steps": [step("giris"), step("cikis")], "compute": [{"name": "net", "expr": expr}]}


class InterpreterTests(unittest.TestCase):
    def test_groups_align_by_currency_and_missing_sum_counts_as_zero(self):
        gas = FakeGas(CASH)
        result = run(cash_args(), gas)
        self.assertEqual(result["results"]["net"], {"LYD": -60.5, "USD": 30.0})
        self.assertEqual(result["missing"]["net"], {"USD": ["cikis"]})
        sent = gas.calls[0][1]
        self.assertEqual(sent["aggregates"], [{"column": "Tutar", "fn": "sum"}])  # value'dan otomatik
        self.assertNotIn("limit", sent)  # grup kesmesin
        self.assertNotIn("sort", sent)

    def test_model_style_input_shared_fields_newline_header_and_turkish_names(self):
        # 2026-12-24 koşu #12: model ortak alanları üste, başlıktaki satır sonunu düz "\\n" olarak yazdı
        gas = FakeGas({"giris": {"totals": {"count": 2, "sum:TUTAR (KDV DAHİL)": 10.0}, "truncated": True},
                       "cikis": {"totals": {"count": 1, "sum:TUTAR (KDV DAHİL)": 4.0}, "truncated": True}})
        steps = [{"id": name, "value": "sum:TUTAR\\n(KDV DAHİL)",
                  "filters": [{"column": "TÜR", "op": "eq", "value": name}]} for name in ("giris", "cikis")]
        result = run({"spreadsheetId": "KASA", "sheetName": "Data_Proc", "steps": steps,
                      "compute": [{"name": "yüzde_fark", "expr": "(giris - cikis) / giris * 100"}]}, gas)
        self.assertEqual(result["results"]["yüzde_fark"], 60.0)
        self.assertFalse(result["truncated"])  # gruplamasız toplam satır listesi kesik olsa da tamdır
        sent = gas.calls[0][1]
        self.assertEqual((sent["spreadsheetId"], sent["sheetName"], sent["limit"]), ("KASA", "Data_Proc", 1))
        self.assertEqual(sent["aggregates"], [{"column": "TUTAR (KDV DAHİL)", "fn": "sum"}])

    def test_money_sum_is_grouped_by_currency_from_catalog(self):
        self.assertEqual(currency_group_by(["Tutar", "Para Birimi"], [{"column": "Tutar", "fn": "sum"}], []),
                         ["Para Birimi"])
        self.assertEqual(currency_group_by(["Tutar", "Para Birimi"], [{"column": "Tutar", "fn": "sum"}],
                                           ["PARA BİRİMİ"]), ["PARA BİRİMİ"])
        self.assertEqual(currency_group_by(["Miktar", "Para Birimi"], [{"column": "Miktar", "fn": "sum"}], []), [])
        gas = FakeGas(CASH)
        profile = ([{"header": "Tutar"}, {"header": "Para Birimi"}], None)
        args = cash_args()
        for step in args["steps"]:
            step.pop("groupBy")
        with patch("nora.modules.reports.composite_query.tab_profile", return_value=profile):
            result = asyncio.run(run_composite(args, gas=gas, sources=SimpleNamespace(db_path="x")))
        self.assertEqual(gas.calls[0][1]["groupBy"], ["Para Birimi"])
        self.assertEqual(result["results"]["net"], {"LYD": -60.5, "USD": 30.0})

    def test_scalar_ratio_and_division_by_zero(self):
        ok = step_table({"totals": {"count": 5}, "matchedRows": 5}, "count")
        zero = step_table({"totals": {"count": 0}, "matchedRows": 0}, "count")
        table, _ = evaluate("a / b * 100", {"a": ok, "b": ok})
        self.assertEqual(table["values"][()], 100.0)
        self.assertIsNone(evaluate("a / b", {"a": ok, "b": zero})[0]["values"][()])

    def test_truncated_or_non_additive_step_leaves_missing_key_unknown(self):
        truncated = step_table({"groups": [{"key": ["TL"], "sum:T": 5}], "truncated": True}, "sum:T")
        other = step_table({"groups": [{"key": ["USD"], "sum:T": 2}]}, "sum:T")
        table, missing = evaluate("a - b", {"a": truncated, "b": other})
        self.assertIsNone(table["values"][("usd",)])
        self.assertIsNone(step_table({"groups": []}, "avg:T")["fill"])
        self.assertEqual(missing, {("usd",): ["a"], ("tl",): ["b"]})

    def test_only_numbers_names_and_arithmetic_are_allowed(self):
        tables = {"a": step_table({"totals": {"count": 1}}, "count")}
        for expr in ("__import__('os')", "a.real", "a ** 2", "open", "'x'", "a if a else 1", "[a]", "a // 1",
                     "lambda: 1", "x" * 201):
            with self.subTest(expr=expr[:20]), self.assertRaises(ValueError):
                evaluate(expr, tables)

    def test_mixed_grouping_width_is_rejected(self):
        one = step_table({"groups": [{"key": ["TL"], "count": 1}]}, "count")
        two = step_table({"groups": [{"key": ["F", "TL"], "count": 1}]}, "count")
        with self.assertRaises(ValueError):
            evaluate("a + b", {"a": one, "b": two})

    def test_step_failure_and_bad_input_become_tool_errors(self):
        failing = FakeGas({**CASH, "cikis": RuntimeError("başlık yok: Tutar")})
        result = asyncio.run(handle_report_tool("report_composite_query", cash_args(), gas=failing,
                                                sources=None, checks=None, knowledge=None))
        self.assertIn("cikis adımı çalışmadı", result["error"])
        bad = asyncio.run(handle_report_tool("report_composite_query", cash_args("giris + yok"), gas=FakeGas(CASH),
                                             sources=None, checks=None, knowledge=None))
        self.assertIn("bilinmeyen ad", bad["error"])


    def test_missing_date_column_is_filled_only_when_unambiguous(self):
        args = cash_args()
        for step in args["steps"]:
            step["period"] = "this_month"
        one = ([{"header": "Tarih", "type": "date"}, {"header": "Tutar", "type": "number"}], None)
        gas = FakeGas(CASH)
        with patch("nora.modules.reports.composite_query.tab_profile", return_value=one):
            result = asyncio.run(run_composite(args, gas=gas, sources=SimpleNamespace(db_path="x")))
        self.assertEqual(gas.calls[0][1]["dateColumn"], "Tarih")
        self.assertEqual(result["steps"]["giris"]["dateColumn"], "Tarih")
        two = ([{"header": "TALEP TARİHİ", "type": "date"}, {"header": "FATURA TARİHİ", "type": "date"}], None)
        with patch("nora.modules.reports.composite_query.tab_profile", return_value=two), \
                self.assertRaisesRegex(ValueError, "TALEP TARİHİ, FATURA TARİHİ"):
            asyncio.run(run_composite(args, gas=FakeGas(CASH), sources=SimpleNamespace(db_path="x")))


class FutureDateHintTests(unittest.TestCase):
    def test_year_typo_at_top_of_latest_list_gets_a_hint_but_near_future_does_not(self):
        flagged = flag_future_dates({"rows": [{"row": 7, "values": ["FİRMA", "2206-04-24"]},
                                              {"row": 3, "values": ["FİRMA", "2026-12-24"]}]})
        self.assertIn("2206-04-24", flagged["hint"])
        near = flag_future_dates({"rows": [{"row": 2, "values": ["2028-06-30", "abc", 5]}], "hint": "eski"})
        self.assertEqual(near["hint"], "eski")
        self.assertEqual(flag_future_dates({"rows": [{"values": ["9999-99-99"]}]}), {"rows": [{"values": ["9999-99-99"]}]})


class ScopeTests(unittest.TestCase):
    def test_any_out_of_scope_step_denies_the_whole_call(self):
        with tempfile.TemporaryDirectory() as tmp:
            agent = object.__new__(AgentEngine)
            agent.admin_registry = AdminRegistryStore(Path(tmp) / "nora.sqlite3")
            agent._chat_user = {"scopes": [{"type": "project", "value": "ISPARTA"}]}
            own = {"project": "ISPARTA", "role": "kasa", "sheetName": "Data_Cash"}
            other = {"project": "LIBYA SAHAT", "role": "kasa", "sheetName": "Data_Cash"}
            self.assertFalse(agent._scope_denied("report_composite_query", {"steps": [own, own]}, False))
            self.assertTrue(agent._scope_denied("report_composite_query", {"steps": [own, other]}, False))
            self.assertFalse(agent._scope_denied("report_composite_query", {"steps": [own, other]}, True))


if __name__ == "__main__":
    unittest.main()
