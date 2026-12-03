import csv
import io
import tempfile
import unittest
from datetime import date

from teams_lite.decisions import list_decisions, parse_decisions, section_csv
from teams_lite.storage import Storage
from teams_lite.tasks import list_tasks, set_description, set_priority, set_solution, task_key

MINUTES = """# Minuta

## Decisiones

- La prioridad es resolver la integración con **Incomex**.
* Se quita el precio del detalle de la licencia en el `portal`.
1. Se hará un *kick-off* el jueves.

## Tareas
| Tarea | Responsable | Fecha |
|---|---|---|
| Migrar el CRM | Luis | 03/12/2026 |
| Enviar el acta | Ana | Realizado |
"""


class ParseDecisionsTests(unittest.TestCase):
    def test_bullets_and_numbered_items_without_markdown(self):
        self.assertEqual(["La prioridad es resolver la integración con Incomex.",
                          "Se quita el precio del detalle de la licencia en el portal.",
                          "Se hará un kick-off el jueves."], parse_decisions(MINUTES))

    def test_a_table_gives_its_first_column_and_bold_headings_count(self):
        minutes = "**Decisiones:**\n\n| Decisión | Motivo |\n| --- | --- |\n| Usar Azure | Costo |\n\n## Pendientes\n- Nada\n"
        self.assertEqual(["Usar Azure"], parse_decisions(minutes))

    def test_minutes_without_decisions(self):
        self.assertEqual([], parse_decisions("# Minuta\n\n## Decisiones\nNo se tomaron decisiones.\n"))
        self.assertEqual([], parse_decisions(""))


class SectionTests(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.store = Storage(self._tmp.name)
        self.zenith = self.store.create_organization("Zenith")
        self.crm = self.store.create_project(self.zenith, "CRM")
        self.meeting = self.store.create_meeting("Daily CRM", organization_id=self.zenith, project_id=self.crm)
        self.store.finish_meeting(self.meeting)
        with self.store._connect() as db:  # Tuesday 1 December 2026, midday in Chile
            db.execute("UPDATE meetings SET started_utc='2026-12-01T15:00:00+00:00' WHERE id=?", (self.meeting,))
        (self.store.root / self.meeting / "minutes.md").write_text(MINUTES, encoding="utf-8")
        other = self.store.create_meeting("Suelta")
        self.store.finish_meeting(other)
        (self.store.root / other / "minutes.md").write_text("## Decisiones\n- Otra cosa\n", encoding="utf-8")

    def tearDown(self):
        self._tmp.cleanup()

    def test_decisions_are_listed_by_place_with_their_meeting_day(self):
        decisions = list_decisions(self.store, organization_id=self.zenith, project_id=self.crm)
        self.assertEqual(3, len(decisions))
        self.assertEqual(("Daily CRM", date(2026, 12, 1)), (decisions[0].title, decisions[0].day))
        self.assertEqual(4, len(list_decisions(self.store)))

    def test_the_section_exports_tasks_and_decisions_for_excel(self):
        folder = self.store.root / self.meeting
        set_priority(folder, task_key("Migrar el CRM", "Luis"), "high")
        set_description(folder, task_key("Migrar el CRM", "Luis"), "Primero los contactos.")
        set_solution(folder, task_key("Enviar el acta", "Ana"), "Enviada por correo.")
        tasks = list_tasks(self.store, organization_id=self.zenith, project_id=self.crm)
        decisions = list_decisions(self.store, organization_id=self.zenith, project_id=self.crm)
        text = section_csv(tasks, decisions, date(2026, 12, 9), {self.meeting: "Zenith › CRM"})
        rows = list(csv.reader(io.StringIO(text), delimiter=";"))
        # The columns added later go last, so the earlier ones keep their place.
        self.assertEqual(["Tipo", "Descripción", "Responsable", "Fecha", "Estado", "Reunión", "Fecha de la reunión",
                          "Lugar", "Prioridad", "Detalle", "Solución"], rows[0])
        self.assertEqual(["Tarea", "Migrar el CRM", "Luis", "03/12/2026", "Vencida", "Daily CRM", "01/12/2026",
                          "Zenith › CRM", "Alta", "Primero los contactos.", ""], rows[1])
        self.assertEqual(["Tarea", "Enviar el acta", "Ana", "", "Hecha", "Daily CRM", "01/12/2026", "Zenith › CRM",
                          "Media", "", "Enviada por correo."], rows[2])
        self.assertEqual(["Decisión", "La prioridad es resolver la integración con Incomex.", "", "01/12/2026", "",
                          "Daily CRM", "01/12/2026", "Zenith › CRM", "", "", ""], rows[3])
        self.assertEqual(6, len(rows))


if __name__ == "__main__":
    unittest.main()
