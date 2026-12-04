import tempfile
import unittest

from teams_lite.followup import guess_placement, previous_filing
from teams_lite.storage import Storage


class PreviousFilingTests(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.store = Storage(self._tmp.name)
        self.zenith = self.store.create_organization('Zenith')
        self.crm = self.store.create_project(self.zenith, 'CRM')

    def tearDown(self):
        self._tmp.cleanup()

    def _meeting(self, title, started, **placement):
        meeting = self.store.create_meeting(title, **placement)
        self.store.finish_meeting(meeting)
        with self.store._connect() as db:
            db.execute('UPDATE meetings SET started_utc=? WHERE id=?', (started, meeting))
        return meeting

    def test_the_newest_filed_meeting_with_the_same_title_decides(self):
        self._meeting('Daily Zenith', '2026-11-20T15:00:00+00:00', organization_id=self.zenith)
        self._meeting('daily  zenith', '2026-11-27T15:00:00+00:00', organization_id=self.zenith, project_id=self.crm)
        self._meeting('Daily Zenith', '2026-11-30T15:00:00+00:00')  # a later capture left in the Cofre
        current = self._meeting('Daily Zenith', '2026-12-01T15:00:00+00:00')
        self.assertEqual((self.zenith, self.crm, 'Zenith › CRM'),
                         previous_filing(self.store, 'DAILY ZENITH', exclude=current))

    def test_an_organization_without_project(self):
        self._meeting('Comité', '2026-11-20T15:00:00+00:00', organization_id=self.zenith)
        self.assertEqual((self.zenith, None, 'Zenith'), previous_filing(self.store, 'comite'))

    def test_nothing_to_follow(self):
        self._meeting('Daily Zenith', '2026-11-20T15:00:00+00:00')  # only in the Cofre
        self.assertIsNone(previous_filing(self.store, 'Daily Zenith'))
        self.assertIsNone(previous_filing(self.store, 'Kickoff'))
        self.assertIsNone(previous_filing(self.store, '   '))


if __name__ == '__main__':
    unittest.main()


class GuessPlacementTests(unittest.TestCase):
    TITLE = 'Reunión de Seguimiento Proyecto - Calidad de Agua Pisciculturas Cermaq'

    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.store = Storage(self._tmp.name)
        self.cermaq = self.store.create_organization('Cermaq')
        self.water = self.store.create_project(self.cermaq, 'Calidad de Agua Pisciculturas')
        self.store.create_project(self.cermaq, 'Psicultura')
        self.zenith = self.store.create_organization('Zenith')
        self.ia = self.store.create_project(self.zenith, 'IA')

    def tearDown(self):
        self._tmp.cleanup()

    def test_the_project_and_organization_named_in_the_title(self):
        self.assertEqual((self.cermaq, self.water, 'Cermaq › Calidad de Agua Pisciculturas'),
                         guess_placement(self.store, self.TITLE))
        self.assertEqual((self.cermaq, self.water, 'Cermaq › Calidad de Agua Pisciculturas'),
                         guess_placement(self.store, 'calidad de agua pisciculturas: avance'))  # no organization named

    def test_the_last_filed_meeting_with_the_same_title_comes_first(self):
        meeting = self.store.create_meeting(self.TITLE, organization_id=self.zenith, project_id=self.ia)
        self.store.finish_meeting(meeting)
        self.assertEqual((self.zenith, self.ia, 'Zenith › IA'), guess_placement(self.store, self.TITLE))
        self.assertEqual((self.cermaq, self.water, 'Cermaq › Calidad de Agua Pisciculturas'),
                         guess_placement(self.store, self.TITLE, exclude=meeting))  # the recording in progress

    def test_only_the_organization_named(self):
        self.assertEqual((self.cermaq, None, 'Cermaq'), guess_placement(self.store, 'Comité mensual CERMAQ'))

    def test_whole_words_only_and_never_a_tie(self):
        self.assertIsNone(guess_placement(self.store, 'Iniciativa de agua'))  # "IA" is no word of it
        self.assertEqual((self.zenith, self.ia, 'Zenith › IA'), guess_placement(self.store, 'Demo de IA'))
        self.store.create_project(self.cermaq, 'IA')
        self.assertIsNone(guess_placement(self.store, 'Demo de IA'))  # two projects named IA: no guess
        self.assertIsNone(guess_placement(self.store, 'Reunión de Teams'))
        self.assertIsNone(guess_placement(self.store, ''))
