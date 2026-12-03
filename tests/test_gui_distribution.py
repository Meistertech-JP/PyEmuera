"""Catch omitted GUI modules, profiles and dead documentation links before archiving."""
import posixpath
import re
import unittest
from pathlib import Path

from tools.build_release_archives import path_inventory, runtime_files


ROOT = Path(__file__).resolve().parents[1]


class GuiDistribution(unittest.TestCase):
    def test_gui_sources_and_linked_profiles_are_in_both_archives(self):
        source = path_inventory()
        runtime = runtime_files(source)
        required = {"tools/__init__.py"}
        for folder, pattern in (("tools/reference_gui", "*.py"), ("examples/translation", "*.json")):
            required.update(p.relative_to(ROOT).as_posix() for p in (ROOT / folder).glob(pattern))
        for guide in ("gui-jsonl", "gui-protocol", "translation-jsonl"):
            required.update((f"docs/{guide}.md", f"docs/{guide}_ja.md"))
        for name in sorted(required):
            self.assertEqual(runtime[name], source[name], name)
            if not name.endswith(".md"):
                continue
            for link in re.findall(r"\]\(([^()\s]+)\)", runtime[name].decode("utf-8")):
                target = link.split("#", 1)[0]
                if target and ":" not in target:
                    self.assertIn(posixpath.normpath(posixpath.join("docs", target)), runtime, (name, link))
