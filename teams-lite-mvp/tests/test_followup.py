import tempfile
import unittest

from teams_lite.followup import previous_filing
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
