import json
import tempfile
import unittest
from datetime import date
from pathlib import Path

from teams_lite.storage import Storage
from teams_lite.tasks import (
    TASKS_FILE,
    add_business_days,
    due_date,
    list_tasks,
    meeting_recap,
    load_done,
    overdue_tasks,
    parse_tasks,
    place_recap,
    set_done,
    set_description,
    set_owner,
    set_priority,
    set_solution,
    set_state,
    task_key,
)
from teams_lite.people import Person, save_people
from teams_lite.tasks import MANUAL_DIR, add_manual_task, delete_manual_task, owners_due, task_context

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
        set_done(folder, key, True, on=date(2026, 12, 3))
        self.assertEqual({'done': [key], 'done_on': {key: '2026-12-03'}},
                         json.loads((folder / TASKS_FILE).read_text(encoding='utf-8')))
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

    def test_each_task_has_a_due_date_and_overdue_ones_are_listed(self):
        minutes = ('## Tareas\n| Tarea | Responsable | Fecha |\n|---|---|---|\n'
                   '| Enviar la propuesta | Ana | 2026-12-03 |\n'
                   '| Revisar el contrato | Luis | No indicado |\n'
                   '| Migrar el CRM | Luis | 15 de diciembre |\n'
                   '| Llamar al cliente | Bea | lunes |\n')
        meeting = self._meeting('Seguimiento', minutes)
        with self.store._connect() as db:  # Tuesday 1 December 2026, midday in Chile
            db.execute("UPDATE meetings SET started_utc='2026-12-01T15:00:00+00:00' WHERE id=?", (meeting,))
        tasks = list_tasks(self.store)
        self.assertEqual([(date(2026, 12, 3), False), (date(2026, 12, 8), True), (date(2026, 12, 15), False),
                          (date(2026, 12, 7), False)],
                         [(task.due_date, task.due_estimated) for task in tasks])

        today = date(2026, 12, 8)
        self.assertEqual(['Enviar la propuesta', 'Llamar al cliente'],
                         [task.text for task in overdue_tasks(self.store, today)])  # due today is not overdue yet
        set_done(self.store.root / meeting, task_key('Enviar la propuesta', 'Ana'), True)
        self.assertEqual(['Llamar al cliente'], [task.text for task in overdue_tasks(self.store, today)])
        self.assertEqual(['Revisar el contrato', 'Llamar al cliente'],
                         [task.text for task in overdue_tasks(self.store, date(2026, 12, 9))])


    def test_a_task_the_minutes_call_done_starts_done_and_can_be_reopened(self):
        minutes = ('## Tareas\n| Tarea | Responsable | Fecha |\n|---|---|---|\n'
                   '| Enviar el acta | Ana | Realizado |\n| Revisar el contrato | Luis | 04/12/2026 |\n')
        meeting = self._meeting('Seguimiento', minutes)
        folder = self.store.root / meeting
        [sent, review] = list_tasks(self.store)
        self.assertEqual((True, True), (sent.done, sent.completed_in_meeting))
        self.assertEqual((False, False), (review.done, review.completed_in_meeting))
        self.assertEqual(['Revisar el contrato'], [task.text for task in overdue_tasks(self.store, date(2027, 1, 1))])

        set_done(folder, sent.key, False)  # it was not really finished
        self.assertFalse(list_tasks(self.store)[0].done)
        set_done(folder, sent.key, True, on=date(2026, 12, 3))
        self.assertTrue(list_tasks(self.store)[0].done)
        self.assertEqual({'done': [sent.key], 'done_on': {sent.key: '2026-12-03'}},
                         json.loads((folder / TASKS_FILE).read_text(encoding='utf-8')))


    def _started(self, meeting, when):
        with self.store._connect() as db:
            db.execute('UPDATE meetings SET started_utc=? WHERE id=?', (when, meeting))

    def test_recap_of_the_last_meeting_with_the_same_title(self):
        table = '## Tareas\n| Tarea | Responsable | Fecha |\n|---|---|---|\n'
        old = self._meeting('Daily Zenith', table + '| Vieja | Ana | No indicado |\n')
        self._started(old, '2026-11-20T15:00:00+00:00')
        last = self._meeting('daily  zenith', table + '| Enviar la propuesta | Ana | 03/12/2026 |\n'
                             '| Migrar el CRM | Luis | 15/12/2026 |\n| Revisar el contrato | Bea | 10/12/2026 |\n'
                             '| Enviar el acta | Ana | Realizado |\n')
        self._started(last, '2026-12-01T15:00:00+00:00')
        current = self._meeting('Daily Zenith')  # the recording in progress: no minutes yet
        self._started(current, '2026-12-09T15:00:00+00:00')
        today = date(2026, 12, 9)

        self.assertEqual('La última daily  zenith dejó 3 tareas pendientes, 1 vencida.',
                         meeting_recap(self.store, 'Daily Zenith', today, exclude=current))
        self.assertEqual('La última Daily Zenith todavía no tiene minuta.',
                         meeting_recap(self.store, 'Daily Zenith', today))
        self.assertIsNone(meeting_recap(self.store, 'Kickoff CRM', today))  # nothing to compare with

        set_done(self.store.root / last, task_key('Enviar la propuesta', 'Ana'), True)
        set_done(self.store.root / last, task_key('Migrar el CRM', 'Luis'), True)
        self.assertEqual('La última daily  zenith dejó 1 tarea pendiente.',
                         meeting_recap(self.store, 'DAILY ZENITH', today, exclude=current))
        set_done(self.store.root / last, task_key('Revisar el contrato', 'Bea'), True)
        self.assertEqual('La última daily  zenith no dejó tareas pendientes.',
                         meeting_recap(self.store, 'Daily Zenith', today, exclude=current))


    def test_the_recap_also_says_the_last_meetings_decisions(self):
        decisions = '## Decisiones\n- Usar **Azure** para el CRM\n- Migrar en enero\n- Contratar QA\n- Cerrar el piloto\n'
        tasks = '## Tareas\n| Tarea | Responsable | Fecha |\n|---|---|---|\n| Migrar el CRM | Luis | 15/12/2026 |\n'
        last = self._meeting('Daily Zenith', decisions + tasks)
        today = date(2026, 12, 9)
        self.assertEqual('La última Daily Zenith dejó 1 tarea pendiente. Últimas decisiones: Usar Azure para el CRM; '
                         'Migrar en enero; Contratar QA y 1 más.', meeting_recap(self.store, 'Daily Zenith', today))
        set_done(self.store.root / last, task_key('Migrar el CRM', 'Luis'), True)
        (self.store.root / last / 'minutes.md').write_text('## Decisiones\n- Migrar en enero.\n' + tasks, encoding='utf-8')
        self.assertEqual('La última Daily Zenith no dejó tareas pendientes. Últimas decisiones: Migrar en enero.',
                         meeting_recap(self.store, 'Daily Zenith', today))


    def test_recap_of_a_place_says_its_pending_tasks_and_latest_decisions(self):
        cermaq = self.store.create_organization('Cermaq')
        water = self.store.create_project(cermaq, 'Agua')
        table = '## Tareas\n| Tarea | Responsable | Fecha |\n|---|---|---|\n'
        old = self._meeting('Kickoff', '## Decisiones\n- Medir cada semana\n' + table
                            + '| Instalar sensores | Ana | 01/12/2026 |\n| Enviar el acta | Ana | Realizado |\n',
                            organization_id=cermaq, project_id=water)
        self._started(old, '2026-11-20T15:00:00+00:00')
        last = self._meeting('Seguimiento', '## Decisiones\n- Usar **Azure**\n- Migrar en enero\n- Contratar QA\n'
                             + table + '| Revisar informe | Luis | 15/12/2026 |\n',
                             organization_id=cermaq, project_id=water)
        self._started(last, '2026-12-01T15:00:00+00:00')
        self._meeting('Otra', table + '| Ajena | Bea | 01/12/2026 |\n', organization_id=cermaq)  # not in Agua
        today = date(2026, 12, 9)
        self.assertEqual('En Cermaq › Agua hay 2 tareas pendientes, 1 vencida. Últimas decisiones: Usar Azure; '
                         'Migrar en enero; Contratar QA y 1 más.',
                         place_recap(self.store, cermaq, water, 'Cermaq › Agua', today))
        self.assertEqual('En Cermaq hay 3 tareas pendientes, 2 vencidas. Últimas decisiones: Usar Azure; '
                         'Migrar en enero; Contratar QA y 1 más.',
                         place_recap(self.store, cermaq, None, 'Cermaq', today))  # the whole organization
        set_done(self.store.root / old, task_key('Instalar sensores', 'Ana'), True)
        set_done(self.store.root / last, task_key('Revisar informe', 'Luis'), True)
        (self.store.root / last / 'minutes.md').write_text(table + '| Revisar informe | Luis | 15/12/2026 |\n',
                                                           encoding='utf-8')
        self.assertEqual('En Cermaq › Agua no hay tareas pendientes. Últimas decisiones: Medir cada semana.',
                         place_recap(self.store, cermaq, water, 'Cermaq › Agua', today))

    def test_a_task_keeps_its_board_column(self):
        meeting = self._meeting('Daily', '## Tareas\n| Tarea | Responsable | Fecha |\n|---|---|---|\n'
                                '| Migrar el CRM | Luis | viernes |\n| Enviar la propuesta | Ana | viernes |\n'
                                '| Enviar el acta | Bea | Realizado |\n')
        folder = self.store.root / meeting
        migrate, send, minutes = (task_key('Migrar el CRM', 'Luis'), task_key('Enviar la propuesta', 'Ana'),
                                  task_key('Enviar el acta', 'Bea'))

        def columns():
            return {task.text: task.column for task in list_tasks(self.store)}

        self.assertEqual({'Migrar el CRM': 'pending', 'Enviar la propuesta': 'pending', 'Enviar el acta': 'done'},
                         columns())
        set_state(folder, migrate, 'progress')
        set_state(folder, send, 'blocked')
        self.assertEqual({'Migrar el CRM': 'progress', 'Enviar la propuesta': 'blocked', 'Enviar el acta': 'done'},
                         columns())
        self.assertEqual({'state': {migrate: 'progress', send: 'blocked'}, 'reopened': sorted([migrate, send]),
                          'done': []},
                         json.loads((folder / TASKS_FILE).read_text(encoding='utf-8')))

        set_state(folder, send, 'done')  # finished: Hechas, and unchecking brings it back to Bloqueadas
        self.assertTrue(next(task for task in list_tasks(self.store) if task.key == send).done)
        set_done(folder, send, False)
        self.assertEqual('blocked', columns()['Enviar la propuesta'])

        set_state(folder, minutes, 'progress')  # the minutes said "Realizado", but it is not finished
        set_state(folder, migrate, 'pending')
        self.assertEqual({'Migrar el CRM': 'pending', 'Enviar la propuesta': 'blocked', 'Enviar el acta': 'progress'},
                         columns())
        self.assertNotIn(migrate, json.loads((folder / TASKS_FILE).read_text(encoding='utf-8'))['state'])
        with self.assertRaises(ValueError):
            set_state(folder, migrate, 'archived')

    def test_a_task_owner_can_be_changed_and_its_solution_saved(self):
        meeting = self._meeting('Daily', '## Tareas\n| Tarea | Responsable | Fecha |\n|---|---|---|\n'
                                '| Migrar el CRM | Luis | viernes |\n')
        folder = self.store.root / meeting
        key = task_key('Migrar el CRM', 'Luis')
        save_people(self.store.root, [Person('Ana Pérez', ('Ana',))])

        set_owner(folder, key, '  Ana ')
        set_solution(folder, key, '  Se migró con el script de exportación.\n')
        [task] = list_tasks(self.store)
        self.assertEqual(('Ana Pérez', 'Luis', 'Se migró con el script de exportación.'),
                         (task.owner, task.owner_said, task.solution))  # the new owner is a person too
        self.assertEqual(key, task.key)  # still the same task: its status and column follow it

        set_state(folder, key, 'progress')  # moving or finishing it keeps both
        set_done(folder, key, True, on=date(2026, 12, 4))
        self.assertEqual({'done': [key], 'state': {key: 'progress'}, 'owner': {key: 'Ana'},
                          'solution': {key: 'Se migró con el script de exportación.'},
                          'done_on': {key: '2026-12-04'}},
                         json.loads((folder / TASKS_FILE).read_text(encoding='utf-8')))
        [task] = list_tasks(self.store)
        self.assertEqual(('Ana Pérez', 'Se migró con el script de exportación.'), (task.owner, task.solution))

        set_owner(folder, key, ' ')  # blank goes back to the minutes' owner
        set_solution(folder, key, '')
        [task] = list_tasks(self.store)
        self.assertEqual(('Luis', ''), (task.owner, task.solution))
        saved = json.loads((folder / TASKS_FILE).read_text(encoding='utf-8'))
        self.assertNotIn('owner', saved)
        self.assertNotIn('solution', saved)

    def test_a_task_has_a_priority_and_a_description(self):
        meeting = self._meeting('Daily', '## Tareas\n| Tarea | Responsable | Fecha |\n|---|---|---|\n'
                                '| Migrar el CRM | Luis | viernes |\n')
        folder = self.store.root / meeting
        key = task_key('Migrar el CRM', 'Luis')
        self.assertEqual(('normal', ''), (list_tasks(self.store)[0].priority, list_tasks(self.store)[0].description))

        set_priority(folder, key, 'high')
        set_description(folder, key, '  Exportar primero los contactos.\n')
        set_state(folder, key, 'blocked')  # moving it keeps both
        [task] = list_tasks(self.store)
        self.assertEqual(('high', 'Exportar primero los contactos.'), (task.priority, task.description))
        saved = json.loads((folder / TASKS_FILE).read_text(encoding='utf-8'))
        self.assertEqual(({key: 'high'}, {key: 'Exportar primero los contactos.'}),
                         (saved['priority'], saved['description']))

        set_priority(folder, key, 'normal')  # the default is not written down
        set_description(folder, key, ' ')
        saved = json.loads((folder / TASKS_FILE).read_text(encoding='utf-8'))
        self.assertNotIn('priority', saved)
        self.assertNotIn('description', saved)
        with self.assertRaises(ValueError):
            set_priority(folder, key, 'urgent')

        (folder / TASKS_FILE).write_text(json.dumps({'done': [], 'priority': {key: 'urgent'}}), encoding='utf-8')
        self.assertEqual('normal', list_tasks(self.store)[0].priority)  # damaged: the default

    def test_tasks_added_by_hand_live_with_the_meetings_tasks(self):
        zenith = self.store.create_organization('Zenith')
        crm = self.store.create_project(zenith, 'CRM')
        self._meeting('Daily', MINUTES)
        today = date(2026, 12, 3)
        first = add_manual_task(self.store, '  Renovar el dominio ', ' Ana ', date(2026, 12, 10), today=today)
        second = add_manual_task(self.store, 'Preparar la demo', '', date(2026, 12, 4), organization_id=zenith,
                                 project_id=crm, today=today)

        def texts(**placement):
            return [task.text for task in list_tasks(self.store, **placement)]

        # Newest added first, then the meetings' tasks.
        self.assertEqual(['Preparar la demo', 'Renovar el dominio', 'Migrar el CRM', 'Enviar la propuesta'], texts())
        manual = list_tasks(self.store)[1]
        self.assertEqual((True, MANUAL_DIR, first, 'Ana', 'Ana', date(2026, 12, 10), False, today, None, None),
                         (manual.manual, manual.meeting_id, manual.key, manual.owner, manual.owner_said,
                          manual.due_date, manual.due_estimated, manual.meeting_day, manual.organization_id,
                          manual.project_id))
        self.assertEqual(['Preparar la demo'], texts(organization_id=zenith, project_id=crm))
        self.assertEqual(['Renovar el dominio', 'Migrar el CRM', 'Enviar la propuesta'], texts(organization_id=None))
        self.assertEqual(['Preparar la demo'], [task.text for task in overdue_tasks(self.store, date(2026, 12, 5))
                                                if task.manual])

        folder = self.store.root / MANUAL_DIR  # done, owner, solution: as any task
        set_done(folder, first, True, on=date(2026, 12, 5))
        set_solution(folder, first, 'Renovado por dos años.')
        task = next(task for task in list_tasks(self.store) if task.key == first)
        self.assertEqual((True, date(2026, 12, 5), 'Renovado por dos años.'), (task.done, task.done_on, task.solution))

        delete_manual_task(self.store, first)
        self.assertEqual(['Preparar la demo', 'Migrar el CRM', 'Enviar la propuesta'], texts())
        self.assertNotIn(first, (folder / TASKS_FILE).read_text(encoding='utf-8'))  # nothing of it is left
        self.assertIn(second, (folder / 'added.json').read_text(encoding='utf-8'))
        with self.assertRaises(ValueError):
            add_manual_task(self.store, '  ', 'Ana', date(2026, 12, 10), today=today)

        (folder / 'added.json').write_text('{no es json', encoding='utf-8')
        self.assertEqual(['Migrar el CRM', 'Enviar la propuesta'], texts())  # damaged: none

    def test_a_done_task_remembers_the_day_it_was_finished(self):
        meeting = self._meeting('Daily', '## Tareas\n| Tarea | Responsable | Fecha |\n|---|---|---|\n'
                                '| Migrar el CRM | Luis | viernes |\n| Enviar el acta | Bea | Realizado |\n')
        self._started(meeting, '2026-11-10T15:00:00+00:00')
        folder = self.store.root / meeting
        migrate = task_key('Migrar el CRM', 'Luis')

        def finished():
            return {task.text: task.done_on for task in list_tasks(self.store)}

        # Done in the meeting: finished on its day. Not done: no day.
        self.assertEqual({'Migrar el CRM': None, 'Enviar el acta': date(2026, 11, 10)}, finished())
        set_state(folder, migrate, 'done', on=date(2026, 12, 2))
        self.assertEqual(date(2026, 12, 2), finished()['Migrar el CRM'])
        set_done(folder, migrate, False)
        self.assertEqual(None, finished()['Migrar el CRM'])
        self.assertNotIn('done_on', json.loads((folder / TASKS_FILE).read_text(encoding='utf-8')))
        # Done before the day was kept, or with a damaged day: its meeting's day.
        (folder / TASKS_FILE).write_text(json.dumps({'done': [migrate], 'done_on': {migrate: 'ayer'}}),
                                         encoding='utf-8')
        self.assertEqual(date(2026, 11, 10), finished()['Migrar el CRM'])

    def test_a_damaged_board_column_means_pending(self):
        meeting = self._meeting('Daily', '## Tareas\n| Tarea | Responsable | Fecha |\n|---|---|---|\n'
                                '| Migrar el CRM | Luis | viernes |\n')
        key = task_key('Migrar el CRM', 'Luis')
        for state in ({key: 'archived'}, [key], {key: 3}):
            (self.store.root / meeting / TASKS_FILE).write_text(json.dumps({'done': [], 'state': state}),
                                                                 encoding='utf-8')
            self.assertEqual('pending', list_tasks(self.store)[0].column)

class OwnersDueTests(unittest.TestCase):
    TODAY = date(2026, 12, 4)

    @staticmethod
    def _task(owner, due, done=False):
        from teams_lite.tasks import MeetingTask
        return MeetingTask('m', 'Daily', 'Algo', owner, '', owner + str(due), done, due, False)

    def test_who_has_tasks_due_today_or_overdue_most_first(self):
        today, late = self.TODAY, date(2026, 12, 1)
        tasks = [self._task('Luis', today), self._task('Ana', late), self._task('luis', late),
                 self._task('Luis', late), self._task('Bea', date(2026, 12, 9)), self._task('Ana', late, done=True)]
        # Bea is not due yet and a done task does not count; "luis" is Luis.
        self.assertEqual('Luis tiene 1 para hoy y 2 vencidas; Ana, 1 vencida.', owners_due(tasks, today))
        self.assertEqual('', owners_due([self._task('Bea', date(2026, 12, 9))], today))

    def test_more_than_three_owners_are_summed_up(self):
        tasks = [self._task(name, self.TODAY) for name in ('Ana', 'Bea', 'Ciro', 'Dani', 'Eva', '')]
        self.assertEqual('Ana tiene 1 para hoy; Bea, 1 para hoy; Ciro, 1 para hoy; y 3 personas más.',
                         owners_due(tasks, self.TODAY))
        self.assertEqual('Sin responsable tiene 1 para hoy.', owners_due([self._task('', self.TODAY)], self.TODAY))


class TaskContextTests(unittest.TestCase):
    TODAY = date(2026, 12, 4)  # a Friday

    @staticmethod
    def _task(text, owner, due, *, meeting='m1', **fields):
        from teams_lite.tasks import MeetingTask
        return MeetingTask(meeting, 'Daily', text, owner, '', text, fields.pop('done', False), due,
                           fields.pop('estimated', False), **fields)

    def test_astro_sums_up_a_pending_task(self):
        task = self._task('Migrar el CRM', 'Ana', date(2026, 12, 1))
        tasks = [task, self._task('Llamar', 'Ana', date(2026, 12, 2)), self._task('Enviar', 'ana', date(2026, 12, 10)),
                 self._task('Revisar', 'Luis', self.TODAY, meeting='m2'),
                 self._task('Firmar', 'Ana', date(2026, 12, 1), done=True)]
        self.assertEqual(['Venció hace 3 días.', 'Ana tiene 2 pendientes más, 1 vencida.',
                          'Su reunión dejó 2 pendientes más.'], task_context(task, tasks, self.TODAY))
        alone = self._task('Revisar', 'Luis', self.TODAY, meeting='m2', state='blocked')
        self.assertEqual(['Vence hoy.', 'Es la única pendiente de Luis.', 'Es lo único que su reunión dejó pendiente.',
                          'Está bloqueada: anota en la descripción qué la frena.'],
                         task_context(alone, tasks, self.TODAY))

    def test_dates_owners_and_tasks_added_by_hand(self):
        tomorrow = self._task('A', '', date(2026, 12, 5), manual=True)  # no meeting to speak of
        self.assertEqual(['Vence mañana.', 'No tiene responsable: elige uno arriba.'],
                         task_context(tomorrow, [tomorrow], self.TODAY))
        later = self._task('B', 'Bea', date(2026, 12, 10), estimated=True)
        self.assertEqual('Vence en 6 días (fecha estimada).', task_context(later, [later], self.TODAY)[0])
        late = self._task('C', 'Bea', date(2026, 12, 3))
        self.assertEqual('Venció ayer.', task_context(late, [late], self.TODAY)[0])

    def test_a_done_task_says_when_and_asks_for_its_solution(self):
        done = self._task('Migrar', 'Ana', date(2026, 12, 1), done=True, done_on=date(2026, 12, 3))
        self.assertEqual(['Terminada el jue 03/12.', 'Falta anotar cómo se resolvió.'],
                         task_context(done, [done], self.TODAY))
        in_meeting = self._task('Enviar', 'Ana', date(2026, 12, 1), done=True, completed_in_meeting=True,
                                solution='Por correo.', done_on=date(2026, 12, 1))
        self.assertEqual(['Se hizo en la reunión.'], task_context(in_meeting, [in_meeting], self.TODAY))


class DueDateTests(unittest.TestCase):
    MEETING = date(2026, 12, 1)  # a Tuesday

    def test_without_a_date_a_task_is_due_five_business_days_after_its_meeting(self):
        for text in ('No indicado', '', '—', 'próxima semana', 'cuando se pueda'):
            self.assertEqual((date(2026, 12, 8), True), due_date(text, self.MEETING), text)
        self.assertEqual((date(2026, 12, 11), True), due_date('No indicado', date(2026, 12, 4)))  # from a Friday
        self.assertEqual((date(2026, 12, 11), True), due_date('No indicado', date(2026, 12, 5)))  # from a Saturday

    def test_business_days_skip_weekends(self):
        self.assertEqual(date(2026, 12, 8), add_business_days(date(2026, 12, 1), 5))
        self.assertEqual(date(2026, 12, 7), add_business_days(date(2026, 12, 4), 1))
        self.assertEqual(date(2026, 12, 4), add_business_days(date(2026, 12, 4), 0))

    def test_written_dates(self):
        cases = {
            '2026-12-15': date(2026, 12, 15),
            '15/12/2026': date(2026, 12, 15),
            '15-12-26': date(2026, 12, 15),
            '15/12': date(2026, 12, 15),
            '5/1': date(2027, 1, 5),  # earlier than the meeting: next year
            '15 de diciembre': date(2026, 12, 15),
            '3 de enero de 2027': date(2027, 1, 3),
            'Antes del 10 de Diciembre': date(2026, 12, 10),
            'Viernes 11/12': date(2026, 12, 11),  # the full date wins over the weekday
        }
        for text, expected in cases.items():
            self.assertEqual((expected, False), due_date(text, self.MEETING), text)

    def test_relative_days_count_from_the_meeting(self):
        cases = {
            'hoy': date(2026, 12, 1),
            'mañana': date(2026, 12, 2),
            'Pasado mañana': date(2026, 12, 3),
            'viernes': date(2026, 12, 4),
            'el Miércoles': date(2026, 12, 2),
            'martes': date(2026, 12, 8),  # said on a Tuesday: the next one
        }
        for text, expected in cases.items():
            self.assertEqual((expected, False), due_date(text, self.MEETING), text)

    def test_impossible_dates_count_as_no_date(self):
        self.assertEqual((date(2026, 12, 8), True), due_date('31/02', self.MEETING))
        self.assertEqual((date(2026, 12, 8), True), due_date('40 de enero', self.MEETING))


if __name__ == '__main__':
    unittest.main()
