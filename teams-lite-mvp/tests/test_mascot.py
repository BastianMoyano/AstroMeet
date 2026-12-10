import json
import tempfile
import unittest
from pathlib import Path

from teams_lite.mascot import (
    DEFAULT_TITLE,
    MascotSettings,
    load_mascot_settings,
    resolve_placement,
    save_mascot_settings,
)
from teams_lite.storage import Storage


class MascotSettingsTests(unittest.TestCase):
    def test_missing_file_gives_the_defaults(self):
        with tempfile.TemporaryDirectory() as d:
            settings = load_mascot_settings(d)
            self.assertEqual(settings, MascotSettings())
            self.assertTrue(settings.enabled)
            self.assertEqual(settings.title, DEFAULT_TITLE)
            self.assertIsNone(settings.organization_id)
            self.assertIsNone(settings.position)
            self.assertTrue(settings.ask_on_call)  # asking whether to record a call is on by default
            self.assertTrue(settings.ask_on_call_end)  # and whether to stop when it ends
            self.assertTrue(settings.recap_on_call)  # and recaps the last meeting with the same title

    def test_settings_survive_a_save_and_load(self):
        with tempfile.TemporaryDirectory() as d:
            (Path(d) / 'mascots' / 'nube').mkdir(parents=True)  # the user's own character
            (Path(d) / 'mascots' / 'nube' / 'idle.png').write_bytes(b'png')
            saved = MascotSettings(enabled=False, title='Daily ventas', organization_id='org',
                                   project_id='proj', position=(120, 640), sound=False, motion=False,
                                   scale=4, character='nube', ask_on_call=False, ask_on_call_end=False,
                                   recap_on_call=False)
            save_mascot_settings(d, saved)

            self.assertEqual(load_mascot_settings(d), saved)
            self.assertEqual(sorted(p.name for p in Path(d).iterdir()), ['mascot.json', 'mascots'])  # no .part left

    def test_damaged_or_odd_values_fall_back_field_by_field(self):
        with tempfile.TemporaryDirectory() as d:
            (Path(d) / 'mascot.json').write_text('not json', encoding='utf-8')
            self.assertEqual(load_mascot_settings(d), MascotSettings())

            (Path(d) / 'mascot.json').write_text(json.dumps({
                'enabled': 'yes', 'title': '   ', 'organization_id': 7, 'project_id': 'proj',
                'position': ['a', 2],
            }), encoding='utf-8')
            settings = load_mascot_settings(d)
            self.assertTrue(settings.enabled)
            self.assertEqual(settings.title, DEFAULT_TITLE)
            self.assertIsNone(settings.organization_id)
            self.assertIsNone(settings.project_id)  # a project only makes sense inside its organization
            self.assertIsNone(settings.position)

    def test_mascot_options_default_to_sound_motion_medium_size_and_geko(self):
        with tempfile.TemporaryDirectory() as d:
            settings = load_mascot_settings(d)
            self.assertEqual((settings.sound, settings.motion, settings.scale, settings.character),
                             (True, True, 3, 'geko'))
            (Path(d) / 'mascot.json').write_text(json.dumps({
                'sound': 0, 'motion': 'no', 'scale': 40, 'character': '../../evil',
            }), encoding='utf-8')
            settings = load_mascot_settings(d)
            self.assertEqual((settings.sound, settings.motion, settings.scale, settings.character),
                             (True, True, 3, 'geko'))

    def test_old_settings_with_a_retired_character_still_load_as_geko(self):
        for retired in ('astro', 'aster', 'brasa'):
            with self.subTest(character=retired), tempfile.TemporaryDirectory() as d:
                (Path(d) / 'mascot.json').write_text(json.dumps({
                    'enabled': False, 'title': 'Daily', 'scale': 5, 'character': retired,
                }), encoding='utf-8')
                settings = load_mascot_settings(d)
                self.assertEqual((settings.enabled, settings.title, settings.scale, settings.character),
                                 (False, 'Daily', 5, 'geko'))

    def test_a_character_keeps_its_name_while_its_folder_exists(self):
        with tempfile.TemporaryDirectory() as d:
            (Path(d) / 'mascot.json').write_text(json.dumps({'character': 'brasa'}), encoding='utf-8')
            (Path(d) / 'mascots' / 'brasa').mkdir(parents=True)  # the user drew their own Brasa
            (Path(d) / 'mascots' / 'brasa' / 'idle.png').write_bytes(b'png')
            self.assertEqual(load_mascot_settings(d).character, 'brasa')


class ResolvePlacementTests(unittest.TestCase):
    def test_existing_defaults_are_used_and_missing_ones_degrade_with_a_reason(self):
        with tempfile.TemporaryDirectory() as d:
            store = Storage(d)
            zenith = store.create_organization('Zenith')
            crm = store.create_project(zenith, 'CRM')

            self.assertEqual(resolve_placement(store, MascotSettings()), (None, None, None))
            self.assertEqual(resolve_placement(store, MascotSettings(organization_id=zenith, project_id=crm)),
                             (zenith, crm, None))
            self.assertEqual(resolve_placement(store, MascotSettings(organization_id=zenith)), (zenith, None, None))

            org, project, problem = resolve_placement(store, MascotSettings(organization_id=zenith, project_id='gone'))
            self.assertEqual((org, project), (zenith, None))
            self.assertIn('proyecto por defecto ya no existe', problem)

            org, project, problem = resolve_placement(store, MascotSettings(organization_id='gone', project_id=crm))
            self.assertEqual((org, project), (None, None))
            self.assertIn('Cofre de reuniones', problem)


if __name__ == '__main__':
    unittest.main()
