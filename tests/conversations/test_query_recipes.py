import asyncio
import json
import tempfile
import unittest
from pathlib import Path

from nora.modules.knowledge import query_recipes
from nora.modules.planning.learning_loop import LearningLoop

HEADERS = ["Tarih", "Firma", "Tutar", "Para Birimi"]


class FakeGas:
    def __init__(self, result=None, error=None):
        self.result, self.error, self.calls = result, error, []

    async def call(self, action, params):
        self.calls.append((action, params))
        if self.error:
            raise self.error
        return self.result


class RecipeTests(unittest.TestCase):
    def setUp(self):
        self.temporary = tempfile.TemporaryDirectory()
        self.addCleanup(self.temporary.cleanup)
        self.store = query_recipes.RecipeStore(Path(self.temporary.name) / "nora.sqlite3")

    def test_invented_columns_and_fields_are_rejected(self):
        text = json.dumps([
            {"question": "En son hareket ne zaman?", "args": {"filters": [{"column": "Tarih", "op": "notEmpty"}],
                                                             "sort": {"by": "Tarih", "dir": "desc"}, "limit": 1}},
            {"question": "Uydurma", "args": {"sort": {"by": "İŞLEM TARİHİ"}}},
            {"question": "Kötü alan", "args": {"deleteRows": True}},
        ])
        recipes, rejected = query_recipes.parse_recipes(text, HEADERS)
        self.assertEqual([r["question"] for r in recipes], ["En son hareket ne zaman?"])
        self.assertEqual(len(rejected), 2)
        with self.assertRaises(ValueError):
            query_recipes.validate_args({"dateColumn": "Tarih", "period": "geçen yıl"}, HEADERS)
        summed = query_recipes.validate_args({"aggregates": [{"column": "Tutar", "fn": "sum"}]}, HEADERS)
        self.assertEqual(summed["groupBy"], ["Para Birimi"])  # farklı para birimleri toplanmaz
        upper = query_recipes.validate_args({"aggregates": [{"column": "TUTAR", "fn": "sum"}]}, ["TUTAR", "PARA BİRİMİ"])
        self.assertEqual(upper["groupBy"], ["PARA BİRİMİ"])

    def test_verification_statuses_and_chat_ranking(self):
        recipe = {"question": "Firma bazında toplam tutar", "args": {"groupBy": ["Firma"],
                                                                      "aggregates": [{"column": "Tutar", "fn": "sum"}]}}
        latest = {"question": "En son hareket ne zaman?", "args": {"sort": {"by": "Tarih", "dir": "desc"}, "limit": 1}}
        ok = asyncio.run(query_recipes.verify(FakeGas({"matchedRows": 0, "groups": [{"key": ["A"]}]}),
                                              self.store, "sid", "Data_Cash", recipe, "fp1"))
        failed = asyncio.run(query_recipes.verify(FakeGas(error=RuntimeError("Sütun bulunamadı: X")),
                                                  self.store, "sid", "Data_Cash", latest, "fp1"))
        self.assertEqual((ok, failed), ("verified", "failed"))
        chat = self.store.for_chat("sid", "en son hangi tarihte hareket var")
        self.assertEqual([r["question"] for r in chat], ["Firma bazında toplam tutar"])  # yalnızca doğrulanmış
        self.assertEqual(chat[0]["args"]["spreadsheetId"], "sid")
        self.assertEqual(self.store.mark_stale("sid", "Data_Cash", "fp2"), 2)
        self.assertEqual(self.store.for_chat("sid", "toplam"), [])

    def test_failed_recipe_becomes_one_tool_gap_card(self):
        loop = LearningLoop(self.store.db_path)
        loop.record_tool_gap("KASA", "Data_Cash", "Kasa ile finans farkı?", "sum_diff aracı yok")
        loop.record_tool_gap("KASA", "Data_Cash", "Başka soru", "yine yok")
        cards = loop.cards("OPEN")
        self.assertEqual((len(cards), cards[0]["kind"], cards[0]["signalCount"]), (1, "tool_gap", 2))


class RankingTests(unittest.TestCase):
    def test_turkish_suffixes_match_and_one_recipe_per_tab(self):
        with tempfile.TemporaryDirectory() as folder:
            store = query_recipes.RecipeStore(Path(folder) / "nora.sqlite3")
            for tab, question in (("BELGELER", "En son eklenen belge hangisidir?"),
                                  ("BELGELER", "Belge sayısı kaç?"),
                                  ("Data_Cash", "En son girilen hareketin tarihi nedir?")):
                store.save("sid", tab, {"question": question, "args": {"limit": 1}}, status="verified",
                           matched_rows=1, failure=None, fingerprint=None)
            ranked = store.for_chat("sid", "Libya kasasına en son hangi tarihte hareket girilmiş?")
        self.assertEqual([r["args"]["sheetName"] for r in ranked], ["Data_Cash", "BELGELER"])


class TruncationTests(unittest.TestCase):
    def test_sorted_limited_result_is_not_a_false_alarm(self):
        from nora.modules.conversations.answer_check import misleadingly_truncated
        self.assertFalse(misleadingly_truncated({"truncated": True}, {"sort": {"by": "Tarih", "dir": "desc"}, "limit": 1}))
        self.assertTrue(misleadingly_truncated({"truncated": True}, {"limit": 20}))
        self.assertFalse(misleadingly_truncated({"truncated": False}, {}))
