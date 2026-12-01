"""Regression tests for the review-12 SAVE/LOAD runtime observations."""

from test_core import Harness
from pyemuera.errors import EraError


class SaveMenuPermission(Harness):
    def test_savegame_is_rejected_during_eventtrain(self):
        vm = self.make(
            '@SYSTEM_TITLE\nBEGIN TRAIN\n'
            '@EVENTTRAIN\nPRINTL BEFORE\nSAVEGAME\nPRINTL AFTER\nRETURN\n'
        )

        with self.assertRaises(EraError) as caught:
            vm.run()

        self.assertEqual(caught.exception.code, 'E_FLOW')
        self.assertEqual(
            caught.exception.message,
            '@EVENTTRAIN中でSAVEGAME/LOADGAME命令を実行することはできません',
        )
        self.assertIn('BEFORE\n', self.output.getvalue())
        self.assertNotIn('AFTER', self.output.getvalue())
        self.assertNotIn('何番にセーブしますか', self.output.getvalue())

    def test_loadgame_is_rejected_during_eventtrain(self):
        vm = self.make(
            '@SYSTEM_TITLE\nBEGIN TRAIN\n'
            '@EVENTTRAIN\nPRINTL BEFORE\nLOADGAME\nPRINTL AFTER\nRETURN\n'
        )

        with self.assertRaises(EraError) as caught:
            vm.run()

        self.assertEqual(caught.exception.code, 'E_FLOW')
        self.assertEqual(
            caught.exception.message,
            '@EVENTTRAIN中でSAVEGAME/LOADGAME命令を実行することはできません',
        )
        self.assertIn('BEFORE\n', self.output.getvalue())
        self.assertNotIn('AFTER', self.output.getvalue())
        self.assertNotIn('何番をロードしますか', self.output.getvalue())


if __name__ == '__main__':
    import unittest

    unittest.main()
