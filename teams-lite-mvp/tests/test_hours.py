import csv
import io
import tempfile
import unittest
from datetime import date

from teams_lite.hours import PERIODS, format_duration, hours_by_place, hours_csv, period_range
from teams_lite.storage import Storage


class HoursTests(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.store = Storage(self._tmp.name)
        self.zenith = self.store.create_organization("Zenith")
        self.crm = self.store.create_project(self.zenith, "CRM")

    def tearDown(self):
        self._tmp.cleanup()

    def _meeting(self, started, ended, **placement):
        meeting = self.store.create_meeting("Reunión", **placement)
        with self.store._connect() as db:
            db.execute("UPDATE meetings SET started_utc=?, ended_utc=?, status=? WHERE id=?",
                       (started, ended, "completed" if ended else "recording", meeting))
        return meeting

    def test_hours_add_up_by_organization_and_project_in_a_period(self):
        # Times in UTC; Chile is UTC-3 in December.
        self._meeting("2026-12-01T13:00:00+00:00", "2026-12-01T14:30:00+00:00",
                      organization_id=self.zenith, project_id=self.crm)
        self._meeting("2026-12-03T15:00:00+00:00", "2026-12-03T15:30:00+00:00",
                      organization_id=self.zenith, project_id=self.crm)
        self._meeting("2026-12-02T15:00:00+00:00", "2026-12-02T15:45:00+00:00", organization_id=self.zenith)
        self._meeting("2026-12-02T18:00:00+00:00", "2026-12-02T18:20:00+00:00")  # in the Cofre
        self._meeting("2026-11-20T15:00:00+00:00", "2026-11-20T17:00:00+00:00",
                      organization_id=self.zenith, project_id=self.crm)  # last month
        self._meeting("2026-12-04T15:00:00+00:00", None, organization_id=self.zenith)  # still recording

        start, end = period_range("semana", date(2026, 12, 4))  # Monday 30/11 to Sunday 6/12
        rows = hours_by_place(self.store, start, end)
        self.assertEqual([("Zenith", "CRM", 2, 7200), ("Zenith", "Sin proyecto", 1, 2700),
                          ("Cofre de reuniones", "", 1, 1200)],
                         [(row.organization, row.project, row.meetings, round(row.seconds)) for row in rows])
        everything = hours_by_place(self.store, None, None)
        self.assertEqual(14400, round(everything[0].seconds))

    def test_periods(self):
        today = date(2026, 12, 4)
        self.assertEqual((date(2026, 11, 30), date(2026, 12, 6)), period_range("semana", today))
        self.assertEqual((date(2026, 12, 1), date(2026, 12, 31)), period_range("mes", today))
        self.assertEqual((date(2026, 11, 1), date(2026, 11, 30)), period_range("mes_anterior", today))
        self.assertEqual((date(2025, 12, 1), date(2025, 12, 31)), period_range("mes_anterior", date(2026, 1, 15)))
        self.assertEqual((None, None), period_range("todo", today))
        self.assertEqual(["semana", "mes", "mes_anterior", "todo"], [key for key, _label in PERIODS])

    def test_durations_and_the_export_for_excel(self):
        self.assertEqual("1 h 30 min", format_duration(5400))
        self.assertEqual("45 min", format_duration(2700))
        self.assertEqual("0 min", format_duration(10))
        self._meeting("2026-12-01T13:00:00+00:00", "2026-12-01T14:30:00+00:00",
                      organization_id=self.zenith, project_id=self.crm)
        rows = list(csv.reader(io.StringIO(hours_csv(hours_by_place(self.store, None, None))), delimiter=";"))
        self.assertEqual([["Organización", "Proyecto", "Reuniones", "Horas", "Duración"],
                          ["Zenith", "CRM", "1", "1,50", "1:30"],
                          ["Total", "", "1", "1,50", "1:30"]], rows)


if __name__ == "__main__":
    unittest.main()
