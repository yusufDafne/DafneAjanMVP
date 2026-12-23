"""Prompt'taki sabit proje ve sekme adları kayıtlı adlarla tutarlı mı (Plan 06).

"ISPARTA HASTANE" (2026-12-22) REPORT_PROMPT'a girip cevaplara sızmıştı; kayıtlar "ISPARTA" diyordu.
Fikstür canlı `project_sources` ve kayıtlı sekme adlarından alındı (2026-12-23). Yeni proje veya rol
eklenince buraya da eklenir; testin amacı prompt'un kayıtsız bir ad uydurmasını yakalamaktır.
"""
import re
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "server" / "src"))

from nora.modules.reports.report_tools import REPORT_PROMPT

KNOWN_PROJECTS = {"ISPARTA", "LIBYA SAHAT", "PROJE ORTAK GİDERLERİ"}
KNOWN_TABS = {
    "Data_Proc", "Onay_listesi", "Data_Cash", "db_stock_track", "Mesai_Puantaj", "IdariKadro",
    "data_interim", "financedata",
    # İzin rolünün kaynağı henüz kayıtlı değil (Projects kayıt defteri erişim bekliyor, 2026-12-23).
    "İzinler",
}


def prompt_projects(prompt: str) -> set[str]:
    listed = re.search(r"Projeler \(([^)]*)\)", prompt).group(1)
    names = {name.strip(" …") for name in listed.split(",")}
    names |= set(re.findall(r"project=([A-ZÇĞİÖŞÜ][A-ZÇĞİÖŞÜ ]*?)[,)]", prompt))
    return {name for name in names if name}


def prompt_tabs(prompt: str) -> set[str]:
    roles = re.search(r"kaynağı ayrıdır: (.*?)\. Kaynak ID", prompt, re.S).group(1)
    tabs = set()
    for group in re.findall(r"\(([^)]*)\)", roles):
        tabs |= {name.strip() for name in group.split("/")}
    tabs |= set(re.findall(r"tahakkuku (\w+), ödemeler (\w+) sekmesi", prompt)[0])
    tabs |= set(re.findall(r"sheetName=(\w+)", prompt))
    return tabs


class PromptHygieneTests(unittest.TestCase):
    def test_report_prompt_names_only_known_projects(self):
        self.assertEqual(prompt_projects(REPORT_PROMPT) - KNOWN_PROJECTS, set())

    def test_report_prompt_names_only_known_tabs(self):
        self.assertEqual(prompt_tabs(REPORT_PROMPT) - KNOWN_TABS, set())

    def test_check_catches_an_invented_project_name(self):
        broken = REPORT_PROMPT.replace("ISPARTA,", "ISPARTA HASTANE,", 1)
        self.assertEqual(prompt_projects(broken) - KNOWN_PROJECTS, {"ISPARTA HASTANE"})


if __name__ == "__main__":
    unittest.main()
