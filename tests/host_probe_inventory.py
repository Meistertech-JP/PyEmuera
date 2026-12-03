"""G1 source inventory checks. SURVEY_REPO may point to any checkout containing the pin."""
import hashlib
import io
import json
import os
from pathlib import Path
import re
import subprocess
import unittest
import xml.etree.ElementTree as ET
from zipfile import ZipFile

ROOT = Path(__file__).resolve().parents[1]
INVENTORY = ROOT / "dev/3.2.0/gui-inventory.jsonl"
PIN = "a7da3263559a2f9723f3d79daf6e3327c49e818e"
ZIP = "vendor/emuera/Emuera1824-v24-with-notices.zip"


def work_dir():
    path = ROOT / ".work/3.2.0/host-probe-temp"
    path.mkdir(parents=True, exist_ok=True)
    return path


def rows():
    return [json.loads(line) for line in INVENTORY.read_text("utf-8").splitlines()]


class Inventory(unittest.TestCase):
    def test_references_and_case_vectors(self):
        data = rows()
        keys = [row["id"] for row in data[1:]]
        self.assertEqual(len(keys), len(set(keys)))
        contracts = {row["id"] for row in data if row["kind"] == "contract"}
        for row in data[1:]:
            if row["kind"] == "contract":
                self.assertTrue(row["owner"] and row["boundary"] and row["fixture"])
            else:
                self.assertIn(row["contract"], contracts)
                if row["kind"] == "case":
                    self.assertTrue(row["steps"] and row["expect"])
        self.assertEqual(sum(row["kind"] == "case" for row in data), 10)

    def test_pinned_compile_units_events_menus_and_settings(self):
        repo = Path(os.environ.get("SURVEY_REPO", ROOT.parent / "Emuera-Compatibility-Survey/repo"))
        if not repo.is_dir():
            self.skipTest("Set SURVEY_REPO to the fixed Survey checkout for native source verification")
        data = rows()
        header = data[0]
        self.assertEqual(header["survey"], PIN)
        outer = subprocess.check_output(["git", "-C", str(repo), "show", PIN + ":" + ZIP])
        self.assertEqual(hashlib.sha256(outer).hexdigest(), header["outer_sha256"])
        with ZipFile(io.BytesIO(outer)) as archive:
            inner = archive.read("Emuera1824+v24.zip")
        self.assertEqual(hashlib.sha256(inner).hexdigest(), header["inner_sha256"])
        with ZipFile(io.BytesIO(inner)) as source:
            project, = (path for path in source.namelist() if path.endswith(".csproj"))
            base = project.rsplit("/", 1)[0] + "/"
            project_xml = ET.fromstring(source.read(project))
            units = {e.attrib["Include"].replace("\\", "/") for e in project_xml.findall(".//{*}Compile")}
            self.assertEqual(len(units), 109)
            self.assertEqual(units, {p[len(base):] for p in source.namelist() if p.endswith(".cs")})
            events, menus, settings = set(), set(), set()
            lines = {}
            for path in units:
                raw = source.read(base + path)
                try:
                    text = raw.decode("utf-16" if raw.startswith((b"\xff\xfe", b"\xfe\xff")) else "utf-8-sig")
                except UnicodeError:
                    text = raw.decode("cp932")
                # Mask comments without shifting source coordinates or losing quoted labels.
                text = re.sub(r'''@"(?:[^"]|"")*"|"(?:\\.|[^"\\])*"|'(?:\\.|[^'\\])*'|//[^\n]*|/\*[\s\S]*?\*/''',
                              lambda m: re.sub(r"[^\n]", " ", m[0]) if m[0].startswith("/") else m[0], text)
                for no, line in enumerate(text.splitlines(), 1):
                    loc = f"{path}:{no}"
                    lines[loc] = line
                    if re.search(r"\+=\s*new\s+[\w.]*EventHandler\s*\(", line):
                        events.add(loc)
                    menu = re.search(r"this\.(\w+)\s*=\s*new System\.Windows\.Forms\.ToolStrip(?:MenuItem|TextBox)\(\)", line)
                    if menu:
                        menus.add((path, menu[1]))
                    if path in ("Forms/ConfigDialog.cs", "Forms/DebugConfigDialog.cs"):
                        settings.update(re.findall(r"Get(?:Config|Debug)Item\(ConfigCode\.(\w+)\)\.SetValue", line))
        self.assertEqual(events, {r["source"] for r in data if r["kind"] == "event"})
        self.assertEqual(menus, {(r["source"].split(":")[0], r["control"]) for r in data if r["kind"] == "menu"})
        self.assertEqual(settings, {r["key"] for r in data if r["kind"] == "setting"})
        for row in data[1:]:
            refs = row.get("source", [])
            for ref in refs if isinstance(refs, list) else [refs]:
                path, nums = ref.rsplit(":", 1)
                for num in nums.split(","):
                    self.assertTrue(lines[f"{path}:{num}"].strip(), (row["id"], ref))
            if row["kind"] == "event":
                self.assertIn(row["handler"], lines[row["source"]])
            if row["kind"] == "setting":
                self.assertIn(row["key"], lines[row["definition"]])


if __name__ == "__main__":
    unittest.main()
