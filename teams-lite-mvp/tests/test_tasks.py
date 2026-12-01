import json
import tempfile
import unittest
from pathlib import Path

from teams_lite.storage import Storage
from teams_lite.tasks import TASKS_FILE, list_tasks, load_done, parse_tasks, set_done, task_key

MINUTES = """# Minuta: Daily

## Decisiones
| Decisión | Motivo |
| --- | --- |
| Usar Azure | Costo |

## Tareas
| Tarea | Responsable | Fecha |
|:------|:-----------:|------:|
| Migrar el **CRM** | Luis | 2026-12-15 |
| Enviar la propuesta | No indicado | No indicado |
|  |  |  |

## Pendientes
| Tema | Responsable |
| --- | --- |
| Definir el presupuesto | Ana |
"""


class ParseTasksTests(unittest.TestCase):
    def test_reads_only_the_tareas_table(self):
        tasks = parse_tasks(MINUTES)
        self.assertEqual([('Migrar el CRM', 'Luis', '2026-12-15'), ('Enviar la propuesta', 'No indicado', 'No indicado')],
                         [(task.text, task.owner, task.due) for task in tasks])

    def test_columns_are_found_by_name_and_headings_may_be_bold(self):
        minutes = "**Tareas:**\n\n| Fecha | Tarea | Responsable |\n|---|---|---|\n| viernes | Revisar el contrato | Ana |\n"
        [task] = parse_tasks(minutes)
        self.assertEqual(('Revisar el contrato', 'Ana', 'viernes'), (task.text, task.owner, task.due))

    def test_minutes_without_a_tareas_table_have_no_tasks(self):
        self.assertEqual([], parse_tasks('# Minuta\n\n## Tareas\nNo se asignaron tareas.\n\n## Pendientes\n- Nada\n'))
        self.assertEqual([], parse_tasks(''))

    def test_the_key_ignores_case_accents_and_formatting(self):
        self.assertEqual(task_key('Migrar el CRM', 'Luis'), task_key('migrar el crm', 'LUIS'))
        self.assertEqual(task_key('Revisión', 'Ana'), task_key('Revision', 'Ana'))
        self.assertNotEqual(task_key('Migrar el CRM', 'Luis'), task_key('Migrar el CRM', 'Ana'))


class TaskStatusTests(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.store = Storage(self._tmp.name)

    def tearDown(self):
        self._tmp.cleanup()

    def _meeting(self, title, minutes=None, **placement):
        meeting_id = self.store.create_meeting(title, **placement)
        self.store.finish_meeting(meeting_id)
        if minutes is not None:
            (self.store.root / meeting_id / 'minutes.md').write_text(minutes, encoding='utf-8')
        return meeting_id

    def test_done_state_is_saved_in_the_meeting_folder_and_survives_new_minutes(self):
        meeting = self._meeting('Daily', MINUTES)
        folder = self.store.root / meeting
        key = task_key('Migrar el CRM', 'Luis')
        set_done(folder, key, True)
        self.assertEqual({'done': [key]}, json.loads((folder / TASKS_FILE).read_text(encoding='utf-8')))
        self.assertEqual({key}, load_done(folder))
        # Regenerated minutes word the same task differently only in case and formatting.
        (folder / 'minutes.md').write_text(MINUTES.replace('Migrar el **CRM**', 'Migrar el crm'), encoding='utf-8')
        self.assertEqual([True, False], [task.done for task in list_tasks(self.store)])
        set_done(folder, key, False)
        self.assertEqual(set(), load_done(folder))

    def test_a_damaged_status_file_counts_as_nothing_done(self):
        meeting = self._meeting('Daily', MINUTES)
        (self.store.root / meeting / TASKS_FILE).write_text('{no es json', encoding='utf-8')
        self.assertEqual(set(), load_done(self.store.root / meeting))
        self.assertEqual([False, False], [task.done for task in list_tasks(self.store)])

    def test_lists_tasks_by_placement_newest_meeting_first(self):
        zenith = self.store.create_organization('Zenith')
        crm = self.store.create_project(zenith, 'CRM')
        old = self._meeting('Vieja', '## Tareas\n| Tarea | Responsable | Fecha |\n|---|---|---|\n| A | Ana | lunes |\n',
                            organization_id=zenith, project_id=crm)
        with self.store._connect() as db:
            db.execute("UPDATE meetings SET started_utc='2020-01-01T00:00:00+00:00' WHERE id=?", (old,))
        new = self._meeting('Nueva', MINUTES, organization_id=zenith, project_id=crm)
        vault = self._meeting('Suelta', '## Tareas\n| Tarea | Responsable | Fecha |\n|---|---|---|\n| B | Bea | hoy |\n')
        self._meeting('Sin minuta')

        everything = list_tasks(self.store)
        self.assertEqual([vault, new, new, old], [task.meeting_id for task in everything])
        self.assertEqual(['Nueva', 'Nueva', 'Vieja'],
                         [task.title for task in list_tasks(self.store, organization_id=zenith, project_id=crm)])
        self.assertEqual(['B'], [task.text for task in list_tasks(self.store, organization_id=None)])


if __name__ == '__main__':
    unittest.main()
