"""Distribution checks for the bundled ZORKERB game."""
import importlib.util
from pathlib import Path
import unittest


ROOT = Path(__file__).resolve().parents[1]
spec = importlib.util.spec_from_file_location('release_builder', ROOT / 'tools/build_release_archives.py')
builder = importlib.util.module_from_spec(spec)
spec.loader.exec_module(builder)


class BundledGames(unittest.TestCase):
    def test_both_games_and_licenses_are_mapped_from_allowlisted_bytes(self):
        source = builder.path_inventory()
        runtime = builder.runtime_files(source)
        zork = {n for n in source if n.startswith('examples/zorkerb/')}
        self.assertTrue(zork)
        self.assertIn('examples/zorkerb/ZORKERB-I/ERB/02_Flow.ERB', zork)
        self.assertIn('examples/zorkerb/ZORKERB-I/CSV/GameBase.csv', zork)
        self.assertIn('examples/zorkerb/ZORKERB-II/ERB/02_Flow.ERB', zork)
        self.assertIn('examples/zorkerb/ZORKERB-II/CSV/GameBase.csv', zork)
        self.assertIn('examples/zorkerb/LICENSE', zork)
        self.assertIn('examples/zorkerb/licenses/ZORK1-MIT.txt', zork)
        self.assertIn('examples/zorkerb/licenses/ZORK2-MIT.txt', zork)
        for name in zork:
            relative = name[len('examples/zorkerb/'):]
            if (Path(relative).parts[1:2] in (('ERB',), ('CSV',))
                    or relative in ('ZORKERB-I.bat', 'ZORKERB-II.bat')):
                self.assertEqual(runtime[relative], source[name])
            else:
                self.assertEqual(runtime['zorkerb/' + relative], source[name])
        self.assertIn('ZORKERB-I.bat', runtime)
        self.assertIn('ZORKERB-II.bat', runtime)
        self.assertIn('ZORKERB-I/ERB/02_Flow.ERB', runtime)
        self.assertIn('ZORKERB-II/ERB/02_Flow.ERB', runtime)
        for game in ('ZORKERB-I', 'ZORKERB-II'):
            self.assertIn(f'zorkerb/{game}/README_en.md', runtime)
            self.assertNotIn(f'{game}/README_en.md', runtime)
        bat1 = runtime['ZORKERB-I.bat'].decode('utf-8')
        bat2 = runtime['ZORKERB-II.bat'].decode('utf-8')
        self.assertIn('PyEmuera.pyz ZORKERB-I', bat1)
        self.assertIn('PyEmuera.pyz ZORKERB-II', bat2)
        self.assertNotIn('PyEmuera-3.0.0.pyz', bat1 + bat2)
        self.assertEqual(runtime['sample/replay.txt'], source['examples/smoke/replay.txt'])
        self.assertEqual([n for n in runtime if n.lower().endswith('.pyz')], ['PyEmuera.pyz'])


if __name__ == '__main__':
    unittest.main()
