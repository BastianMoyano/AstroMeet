import json
import tempfile
import unittest
from datetime import date, datetime, timezone
from pathlib import Path

from teams_lite.storage import Storage
from teams_lite.tasks import list_tasks
from teams_lite.team import (
    TEAM_DIR,
    TEAM_FILE,
    apply_changes,
    leave,
    load_team_settings,
    publish,
    read_members,
    record_change,
    save_team_settings,
    sync,
    team_tasks,
    watched_paths,
)

TABLE = '## Tareas\n| Tarea | Responsable | Fecha |\n|---|---|---|\n'
TUESDAY = '2026-12-01T15:00:00+00:00'


def at(hour, minute=0):
    return datetime(2026, 12, 3, hour, minute, tzinfo=timezone.utc)


class TeamCase(unittest.TestCase):
    def setUp(self):
        self._dirs = [tempfile.TemporaryDirectory() for _ in range(3)]
        self.mine, self.theirs, shared = (Path(d.name) for d in self._dirs)
        self.shared = shared
        self.store = Storage(self.mine)

    def tearDown(self):
        for folder in self._dirs:
            folder.cleanup()

    def meeting(self, store, title, rows, **placement):
        meeting = store.create_meeting(title, **placement)
        store.finish_meeting(meeting)
        with store._connect() as db:
            db.execute('UPDATE meetings SET started_utc=? WHERE id=?', (TUESDAY, meeting))
        (store.root / meeting / 'minutes.md').write_text(TABLE + rows, encoding='utf-8')
        return meeting

    def settings(self, root, organizations=()):
        settings = load_team_settings(root)
        settings.folder = str(self.shared)
        settings.organizations = list(organizations)
        save_team_settings(root, settings)
        return settings


class TeamSettingsTests(TeamCase):
    def test_settings_start_empty_with_a_stable_member_id(self):
        settings = load_team_settings(self.mine)
        self.assertEqual('', settings.folder)
        self.assertEqual([], settings.organizations)
        self.assertRegex(settings.member_id, r'^[0-9a-f]{32}$')
        self.assertEqual(settings.member_id, load_team_settings(self.mine).member_id)  # kept on first load
        self.assertTrue((self.mine / TEAM_FILE).is_file())
        (self.mine / TEAM_FILE).write_text('{roto', encoding='utf-8')
        self.assertEqual('', load_team_settings(self.mine).folder)  # a damaged file starts over

    def test_leaving_the_team_removes_only_this_installs_file(self):
        settings = self.settings(self.mine)
        path = publish(self.store, settings, 'Bastián', at(10))
        other = path.with_name('otro.json')
        other.write_text('{}', encoding='utf-8')
        leave(self.mine, settings)
        self.assertEqual((False, True, ''), (path.exists(), other.exists(), load_team_settings(self.mine).folder))
        leave(self.mine, settings)  # twice is fine

    def test_nothing_is_published_without_a_folder(self):
        self.assertIsNone(publish(self.store, load_team_settings(self.mine), 'Bastián', at(10)))


class PublishTests(TeamCase):
    def test_only_the_chosen_organizations_are_published_in_this_installs_own_file(self):
        zenith = self.store.create_organization('Zenith')
        crm = self.store.create_project(zenith, 'CRM')
        private = self.store.create_organization('Privada')
        self.meeting(self.store, 'Daily CRM', '| Migrar el CRM | Ana | 04/12/2026 |\n',
                     organization_id=zenith, project_id=crm)
        self.meeting(self.store, 'Secreta', '| Revisar sueldos | Ana | 04/12/2026 |\n', organization_id=private)
        self.meeting(self.store, 'En el Cofre', '| Llamar | Ana | 04/12/2026 |\n')
        settings = self.settings(self.mine, [zenith])

        path = publish(self.store, settings, 'Bastián', at(10))
        self.assertEqual(self.shared / TEAM_DIR / f'{settings.member_id}.json', path)
        data = json.loads(path.read_text(encoding='utf-8'))
        self.assertEqual((1, settings.member_id, 'Bastián'), (data['version'], data['member'], data['name']))
        [task] = data['tasks']
        self.assertEqual({'text': 'Migrar el CRM', 'owner': 'Ana', 'due': '2026-12-04', 'due_estimated': False,
                          'priority': 'normal', 'state': 'pending', 'solution': '', 'description': '',
                          'meeting': 'Daily CRM', 'meeting_day': '2026-12-01', 'place': 'Zenith › CRM',
                          'changed': '2026-12-03T10:00:00+00:00'},
                         {name: value for name, value in task.items() if name != 'id'})
        local = list_tasks(self.store)
        migrar = next(item for item in local if item.text == 'Migrar el CRM')
        self.assertEqual(f'{settings.member_id}/{migrar.meeting_id}/{migrar.key}', task['id'])
        self.assertEqual({}, data['changes'])
        self.assertEqual([path.name], [p.name for p in (self.shared / TEAM_DIR).iterdir()])  # no temporary left

    def test_an_unchanged_file_is_not_rewritten(self):
        zenith = self.store.create_organization('Zenith')
        self.meeting(self.store, 'Daily', '| Migrar el CRM | Ana | 04/12/2026 |\n', organization_id=zenith)
        settings = self.settings(self.mine, [zenith])
        path = publish(self.store, settings, 'Bastián', at(10))
        before = path.read_bytes()
        self.assertEqual(path, publish(self.store, settings, 'Bastián', at(11)))
        self.assertEqual(before, path.read_bytes())  # the sync has nothing new to upload
        self.assertNotEqual(before, publish(self.store, settings, 'Bastián Moyano', at(12)).read_bytes())

    def test_a_task_keeps_when_it_last_changed_until_it_changes_again(self):
        from teams_lite.tasks import set_state
        zenith = self.store.create_organization('Zenith')
        meeting = self.meeting(self.store, 'Daily', '| Migrar el CRM | Ana | 04/12/2026 |\n', organization_id=zenith)
        settings = self.settings(self.mine, [zenith])

        def changed(now):
            path = publish(self.store, settings, 'Bastián', now)
            return json.loads(path.read_text(encoding='utf-8'))['tasks'][0]['changed']

        self.assertEqual('2026-12-03T10:00:00+00:00', changed(at(10)))
        self.assertEqual('2026-12-03T10:00:00+00:00', changed(at(11)))  # nothing changed
        key = list_tasks(self.store)[0].key
        set_state(self.store.root / meeting, key, 'progress')
        self.assertEqual('2026-12-03T12:00:00+00:00', changed(at(12)))


class _Colleagues(TeamCase):
    """Bastián shares Zenith; Ana's Zenith Meet, with its own data folder, sees and marks her tasks."""

    def setUp(self):
        super().setUp()
        self.zenith = self.store.create_organization('Zenith')
        self.meeting(self.store, 'Daily CRM', '| Migrar el CRM | Ana | 04/12/2026 |\n'
                                              '| Llamar al cliente | Luis | 04/12/2026 |\n'
                                              '| Enviar el acta | ana  | 07/12/2026 |\n',
                     organization_id=self.zenith)
        self.bastian = self.settings(self.mine, [self.zenith])
        publish(self.store, self.bastian, 'Bastián', at(10))
        self.ana_store = Storage(self.theirs)
        self.ana = self.settings(self.theirs)

    def ana_tasks(self, name='Ana'):
        return team_tasks(read_members(self.ana), self.ana, name)


class ColleagueTests(_Colleagues):

    def test_a_colleague_sees_only_the_shared_tasks_she_owns(self):
        tasks = self.ana_tasks('ÁNA')  # names match like people: case, accents and spacing aside
        self.assertEqual(['Migrar el CRM', 'Enviar el acta'], [task.text for task in tasks])
        task = tasks[0]
        self.assertEqual(('Bastián', 'Zenith', 'Daily CRM'), (task.team_from, task.team_place, task.title))
        self.assertTrue(task.team_id.startswith(self.bastian.member_id + '/'))
        self.assertEqual((date(2026, 12, 4), 'pending', False), (task.due_date, task.state, task.done))
        self.assertEqual([], self.ana_tasks(''))  # no name set: nothing is hers
        self.assertEqual([], team_tasks(read_members(self.bastian), self.bastian, 'Ana'))  # never your own file

    def test_a_pick_inside_the_team_files_folder_still_meets_the_team(self):
        for picked in (self.shared / TEAM_DIR, self.shared / TEAM_DIR / TEAM_DIR):  # one level too far, or two
            picked.mkdir(parents=True, exist_ok=True)
            self.ana.folder = str(picked)
            self.assertEqual(['Migrar el CRM', 'Enviar el acta'], [task.text for task in self.ana_tasks()])
            path = publish(self.ana_store, self.ana, 'Ana', at(11))
            self.assertEqual(self.shared / TEAM_DIR / f'{self.ana.member_id}.json', path)  # next to Bastián's
        self.assertFalse((self.shared / TEAM_DIR / TEAM_DIR / TEAM_DIR).exists())  # no folder nested again
        save_team_settings(self.theirs, self.ana)
        self.assertEqual(str(self.shared), load_team_settings(self.theirs).folder)  # what she is shown

    def test_a_pick_one_level_off_finds_the_team_above_or_below(self):
        team = self.shared / 'OneDrive' / 'Proyecto'  # the folder Bastián shared, inside a synced root
        team.mkdir(parents=True)
        (self.shared / TEAM_DIR / f'{self.bastian.member_id}.json').unlink()  # his only file is in `team`
        self.bastian.folder = str(team)
        publish(self.store, self.bastian, 'Bastián', at(10))
        (team.parent / 'Otro').mkdir()  # a sibling without the team
        for picked in (team.parent, team / 'Actas'):  # the root above it, or a folder inside it
            picked.mkdir(exist_ok=True)
            self.ana.folder = str(picked)
            members, _applied = sync(self.ana_store, self.ana, 'Ana', at(11))
            self.assertEqual(['Bastián'], [member['name'] for member in members])
            self.assertEqual(str(team), self.ana.folder)
            self.assertEqual(str(team), load_team_settings(self.theirs).folder)  # kept, and what she is shown
            self.assertTrue((team / TEAM_DIR / f'{self.ana.member_id}.json').exists())  # next to Bastián's
        self.assertFalse((team.parent / TEAM_DIR).exists())
        self.assertFalse((team / 'Actas' / TEAM_DIR).exists())

    def test_a_pick_where_only_her_own_file_is_moves_to_the_team_next_to_it(self):
        picked = self.shared / 'Equipo'
        picked.mkdir()
        self.ana.folder = str(picked)
        publish(self.ana_store, self.ana, 'Ana', at(10))  # she picked a folder inside the shared one before this fix
        members, _applied = sync(self.ana_store, self.ana, 'Ana', at(11))
        self.assertEqual(['Bastián'], [member['name'] for member in members])
        self.assertEqual(str(self.shared), self.ana.folder)

    def test_a_pick_with_no_team_near_it_is_kept_as_chosen(self):
        picked = self.shared / 'Nuevo'
        (picked / 'Actas').mkdir(parents=True)
        (self.shared / TEAM_DIR / f'{self.bastian.member_id}.json').unlink()  # nobody else has written yet
        self.ana.folder = str(picked)
        sync(self.ana_store, self.ana, 'Ana', at(11))
        self.assertEqual(str(picked), self.ana.folder)
        self.assertTrue((picked / TEAM_DIR / f'{self.ana.member_id}.json').exists())

    def test_what_to_watch_is_the_team_folder_and_each_colleagues_file(self):
        publish(self.ana_store, self.ana, 'Ana', at(10))
        team = self.shared / TEAM_DIR
        self.assertEqual([team, team / f'{self.bastian.member_id}.json'], watched_paths(self.ana))
        self.ana.folder = ''
        self.assertEqual([], watched_paths(self.ana))  # no team: nothing to watch

    def test_her_change_shows_at_once_for_her_and_reaches_the_owner_once(self):
        task = self.ana_tasks()[0]
        record_change(self.theirs, self.ana, task, state='done', solution='Migrado con el script', now=at(11))
        self.assertEqual({task.team_id: {'state': 'done', 'solution': 'Migrado con el script',
                                        'at': '2026-12-03T11:00:00+00:00'}},
                         load_team_settings(self.theirs).changes)
        publish(self.ana_store, self.ana, 'Ana', at(11))
        mine = self.ana_tasks()[0]
        self.assertEqual((True, 'Migrado con el script', date(2026, 12, 3)), (mine.done, mine.solution, mine.done_on))

        applied = apply_changes(self.store, self.bastian, read_members(self.bastian))
        self.assertEqual([('Ana', 'Migrar el CRM', 'done')], applied)
        local = next(item for item in list_tasks(self.store) if item.text == 'Migrar el CRM')
        self.assertEqual((True, 'Migrado con el script', date(2026, 12, 3)), (local.done, local.solution, local.done_on))
        self.assertEqual([], apply_changes(self.store, self.bastian, read_members(self.bastian)))  # only once

    def test_the_latest_change_wins(self):
        from teams_lite.tasks import set_state
        task = self.ana_tasks()[0]
        record_change(self.theirs, self.ana, task, state='progress', solution='', now=at(11))
        publish(self.ana_store, self.ana, 'Ana', at(11))
        meeting_dir = self.store.root / task.team_id.split('/')[1]
        set_state(meeting_dir, task.key, 'blocked')  # the owner moved it after her change reached his folder
        publish(self.store, self.bastian, 'Bastián', at(12))
        self.assertEqual([], apply_changes(self.store, self.bastian, read_members(self.bastian)))  # hers is older
        self.assertEqual('blocked', self.ana_tasks()[0].state)  # and she sees his newer one

        record_change(self.theirs, self.ana, self.ana_tasks()[0], state='done', solution='', now=at(13))
        publish(self.ana_store, self.ana, 'Ana', at(13))
        self.assertEqual([('Ana', 'Migrar el CRM', 'done')],
                         apply_changes(self.store, self.bastian, read_members(self.bastian)))

    def test_a_newer_change_made_while_the_owner_applied_hers_still_wins(self):
        record_change(self.theirs, self.ana, self.ana_tasks()[0], state='done', solution='', now=at(11))
        publish(self.ana_store, self.ana, 'Ana', at(11))
        apply_changes(self.store, self.bastian, read_members(self.bastian))
        path = publish(self.store, self.bastian, 'Bastián', at(11, 5))
        [published] = [task for task in json.loads(path.read_text(encoding='utf-8'))['tasks']
                       if task['text'] == 'Migrar el CRM']
        self.assertEqual(('done', '2026-12-03T11:00:00+00:00'), (published['state'], published['changed']))

        record_change(self.theirs, self.ana, self.ana_tasks()[0], state='progress', solution='', now=at(11, 3))
        publish(self.ana_store, self.ana, 'Ana', at(11, 3))
        self.assertEqual([('Ana', 'Migrar el CRM', 'progress')],
                         apply_changes(self.store, self.bastian, read_members(self.bastian)))

    def test_the_owner_redoing_an_applied_change_counts_as_his_newer_change(self):
        from teams_lite.tasks import set_state
        self.ana_marks = lambda state, now: record_change(self.theirs, self.ana, self.ana_tasks()[0], state=state,
                                                          solution='', now=now)
        self.ana_marks('done', at(11))
        publish(self.ana_store, self.ana, 'Ana', at(11))
        sync(self.store, self.bastian, 'Bastián', at(11, 1))  # applied: done since 11:00
        task = next(item for item in list_tasks(self.store) if item.text == 'Migrar el CRM')
        set_state(self.store.root / task.meeting_id, task.key, 'pending')  # he reopens it
        sync(self.store, self.bastian, 'Bastián', at(12))
        self.ana_marks('progress', at(12, 30))  # OneDrive will deliver it late
        set_state(self.store.root / task.meeting_id, task.key, 'done')  # he finishes it again
        path = publish(self.store, self.bastian, 'Bastián', at(13))
        [published] = [item for item in json.loads(path.read_text(encoding='utf-8'))['tasks']
                       if item['text'] == 'Migrar el CRM']
        self.assertEqual(('done', '2026-12-03T13:00:00+00:00'), (published['state'], published['changed']))
        publish(self.ana_store, self.ana, 'Ana', at(13, 5))
        self.assertEqual([], apply_changes(self.store, self.bastian, read_members(self.bastian)))  # hers is older
        self.assertEqual('done', self.ana_tasks()[0].column)

    def test_only_the_owner_of_a_task_can_change_it(self):
        with tempfile.TemporaryDirectory() as folder:
            luis_root = Path(folder)
            luis = self.settings(luis_root)
            record_change(luis_root, luis, self.ana_tasks()[0], state='done', solution='', now=at(11))
            publish(Storage(luis_root), luis, 'Luis', at(11))
            self.assertEqual([], apply_changes(self.store, self.bastian, read_members(self.bastian)))
            self.assertEqual('pending', self.ana_tasks()[0].column)  # nor does she

    def test_sync_publishes_applies_and_publishes_what_it_applied(self):
        record_change(self.theirs, self.ana, self.ana_tasks()[0], state='done', solution='', now=at(11))
        publish(self.ana_store, self.ana, 'Ana', at(11))
        members, applied = sync(self.store, self.bastian, 'Bastián', at(12))
        self.assertEqual((['Ana'], [('Ana', 'Migrar el CRM', 'done')]), ([m['name'] for m in members], applied))
        published = json.loads((self.shared / TEAM_DIR / f'{self.bastian.member_id}.json').read_text(encoding='utf-8'))
        self.assertEqual('done', published['tasks'][0]['state'])
        with tempfile.TemporaryDirectory() as folder:
            settings = load_team_settings(Path(folder))
            self.assertEqual(([], []), sync(Storage(Path(folder)), settings, 'X', at(12)))  # no folder chosen

    def test_unreadable_or_foreign_files_are_skipped(self):
        folder = self.shared / TEAM_DIR
        (folder / 'medio.json').write_text('{"version": 1, "tasks": [', encoding='utf-8')  # still syncing
        (folder / 'otro.json').write_text('{"version": 9, "member": "x", "name": "X", "tasks": []}',
                                          encoding='utf-8')
        (folder / 'lista.json').write_text('[]', encoding='utf-8')
        (folder / 'notas.txt').write_text('hola', encoding='utf-8')
        self.assertEqual(['Bastián'], [member['name'] for member in read_members(self.ana)])
        self.assertEqual(2, len(self.ana_tasks()))



class SyncRobustnessTests(_Colleagues):
    """The shared folder is synced by OneDrive or SharePoint: files go missing, arrive half written, get locked
    or are duplicated as conflict copies."""

    def own_file(self):
        return self.shared / TEAM_DIR / f'{self.bastian.member_id}.json'

    def ana_marks_done(self, now):
        record_change(self.theirs, self.ana, self.ana_tasks()[0], state='done', solution='', now=now)
        publish(self.ana_store, self.ana, 'Ana', now)

    def check_applied_after(self, damage):
        self.ana_marks_done(at(11))
        damage(self.own_file())  # e.g. restored from a backup before OneDrive brought the folder back
        _members, applied = sync(self.store, self.bastian, 'Bastián', at(11, 1))
        self.assertEqual([('Ana', 'Migrar el CRM', 'done')], applied)
        self.assertEqual('done', self.ana_tasks()[0].column)

    def test_a_change_is_applied_even_if_the_owners_own_file_went_missing(self):
        self.check_applied_after(lambda path: path.unlink())

    def test_a_change_is_applied_even_if_the_owners_own_file_is_half_synced(self):
        self.check_applied_after(lambda path: path.write_text('{"version": 1, "ta', encoding='utf-8'))

    def test_the_owners_move_counts_from_when_it_was_seen_even_while_the_folder_was_away(self):
        from teams_lite.tasks import set_state
        task = self.ana_tasks()[0]
        set_state(self.store.root / task.team_id.split('/')[1], task.key, 'blocked')
        folder = self.bastian.folder
        self.bastian.folder = str(self.shared / 'desconectada')  # not synced right now
        with self.assertRaises(OSError):
            sync(self.store, self.bastian, 'Bastián', at(11))
        self.bastian.folder = folder
        self.ana_marks_done(at(11, 30))
        _members, applied = sync(self.store, self.bastian, 'Bastián', at(12))
        self.assertEqual([('Ana', 'Migrar el CRM', 'done')], applied)  # hers is newer than his 11:00 move

    def test_a_conflict_copy_does_not_duplicate_a_colleague(self):
        from teams_lite.tasks import set_state
        copy = self.own_file().with_name(f'{self.bastian.member_id}-LAPTOP.json')
        copy.write_bytes(self.own_file().read_bytes())  # the older version, as OneDrive keeps it
        task = self.ana_tasks()[0]
        set_state(self.store.root / task.team_id.split('/')[1], task.key, 'blocked')
        publish(self.store, self.bastian, 'Bastián', at(12))
        self.assertEqual(['Bastián'], [member['name'] for member in read_members(self.ana)])
        self.assertEqual(['blocked', 'pending'], [task.column for task in self.ana_tasks()])  # the newest file

    def test_damaged_files_are_skipped_without_breaking_anything(self):
        folder = self.shared / TEAM_DIR
        (folder / 'anidado.json').write_text('[' * 100000, encoding='utf-8')
        data = json.loads(self.own_file().read_text(encoding='utf-8'))
        data['member'], data['name'] = 'otro', 'Luis'
        data['tasks'][0]['changed'] = '0001-01-01T00:00:00+14:00'  # no local time: this task is skipped
        data['tasks'][0]['state'] = 'done'
        (folder / 'otro.json').write_text(json.dumps(data), encoding='utf-8')
        self.assertEqual(['Bastián', 'Luis'], [member['name'] for member in read_members(self.ana)])
        self.assertEqual([('Bastián', 'Migrar el CRM'), ('Bastián', 'Enviar el acta'), ('Luis', 'Enviar el acta')],
                         [(task.team_from, task.text) for task in self.ana_tasks()])

    def test_a_locked_file_is_retried_and_never_leaves_a_temporary_behind(self):
        from unittest import mock
        import os
        import teams_lite.team as team
        real_replace, calls = os.replace, []

        def busy_once(source, target):
            calls.append(target)
            if len(calls) == 1:
                raise PermissionError('OneDrive is uploading it')
            real_replace(source, target)

        record_change(self.theirs, self.ana, self.ana_tasks()[0], state='done', solution='', now=at(11))
        with mock.patch.object(team, 'RETRY_SECONDS', 0), mock.patch.object(team.os, 'replace', busy_once):
            self.assertIsNotNone(publish(self.ana_store, self.ana, 'Ana', at(11)))
        self.assertEqual(2, len(calls))
        record_change(self.theirs, self.ana, self.ana_tasks()[0], state='progress', solution='', now=at(12))
        with mock.patch.object(team, 'RETRY_SECONDS', 0), \
                mock.patch.object(team.os, 'replace', side_effect=PermissionError('locked')):
            with self.assertRaises(PermissionError):
                publish(self.ana_store, self.ana, 'Ana', at(12))
        self.assertEqual([], list((self.shared / TEAM_DIR).glob('*.tmp')))
        (self.shared / TEAM_DIR / f'{self.ana.member_id}.json.tmp').write_text('{}', encoding='utf-8')
        leave(self.theirs, self.ana)
        self.assertEqual([], list((self.shared / TEAM_DIR).glob(f'{self.ana.member_id}*')))


if __name__ == '__main__':
    unittest.main()
