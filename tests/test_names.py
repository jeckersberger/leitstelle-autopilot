"""Every name a module uses must exist: a forgotten import would otherwise only show while the bot runs."""
import builtins
import symtable
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
MODULE_NAMES = {"__file__", "__name__", "__doc__"}


def undefined_names(source, name):
    top = symtable.symtable(source, name, "exec")
    known = {s.get_name() for s in top.get_symbols() if s.is_assigned() or s.is_imported() or s.is_namespace()}
    known |= set(dir(builtins)) | MODULE_NAMES
    missing, tables = set(), [top]
    while tables:
        table = tables.pop()
        tables += table.get_children()
        for s in table.get_symbols():
            if s.is_declared_global() and s.is_assigned():
                known.add(s.get_name())
            if s.is_referenced() and (s.is_global() or table is top):
                missing.add(s.get_name())
    return missing - known


class NamesTest(unittest.TestCase):
    def test_finds_a_forgotten_import(self):
        self.assertEqual(undefined_names("import os\ndef f(a):\n    return os.path, balance.read(a), len(a)\n", "x"), {"balance"})

    def test_all_modules(self):
        for path in [ROOT / "main.py", *(ROOT / "missionchief").glob("*.py"), *(ROOT / "installer").glob("*.py")]:
            with self.subTest(path.name):
                self.assertEqual(undefined_names(path.read_text(encoding="utf-8"), path.name), set())


if __name__ == "__main__":
    unittest.main()
