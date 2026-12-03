import json
import tempfile
import unittest
from pathlib import Path

from teams_lite.minutes_templates import DEFAULT_SECTIONS, TEMPLATES_FILE, load_sections, save_sections


class MinutesTemplatesTests(unittest.TestCase):
    def test_an_organization_without_a_list_uses_the_usual_sections(self):
        with tempfile.TemporaryDirectory() as root:
            self.assertEqual([], load_sections(root, 'org-a'))
            self.assertEqual([], load_sections(root, None))  # a meeting in the Cofre
            self.assertEqual(('Objetivo', 'Asistentes', 'Temas tratados', 'Decisiones', 'Tareas', 'Pendientes'),
                             DEFAULT_SECTIONS)

    def test_each_organization_keeps_its_own_sections_with_decisiones_and_tareas_always_in(self):
        with tempfile.TemporaryDirectory() as root:
            saved = save_sections(root, 'org-a', ['  Objetivo ', '', '- Riesgos: riesgos y su mitigación',
                                                  '## Próxima reunión', 'riesgos', 'Decisiones'])
            # blanks and list or heading marks go, a repeated name keeps the first, and Tareas is added
            self.assertEqual(['Objetivo', 'Riesgos: riesgos y su mitigación', 'Próxima reunión', 'Decisiones',
                              'Tareas'], saved)
            self.assertEqual(saved, load_sections(root, 'org-a'))
            self.assertEqual([], load_sections(root, 'org-b'))
            self.assertEqual({'org-a': saved},
                             json.loads((Path(root) / TEMPLATES_FILE).read_text(encoding='utf-8')))

    def test_saving_the_usual_sections_or_nothing_forgets_the_list(self):
        with tempfile.TemporaryDirectory() as root:
            save_sections(root, 'org-a', ['Riesgos'])
            self.assertEqual(['Riesgos', 'Decisiones', 'Tareas'], load_sections(root, 'org-a'))
            self.assertEqual([], save_sections(root, 'org-a', list(DEFAULT_SECTIONS)))
            self.assertEqual([], load_sections(root, 'org-a'))
            save_sections(root, 'org-a', ['Riesgos'])
            self.assertEqual([], save_sections(root, 'org-a', ['  ', '']))
            self.assertEqual([], load_sections(root, 'org-a'))

    def test_a_damaged_file_means_the_usual_sections(self):
        with tempfile.TemporaryDirectory() as root:
            (Path(root) / TEMPLATES_FILE).write_text('{roto', encoding='utf-8')
            self.assertEqual([], load_sections(root, 'org-a'))
            (Path(root) / TEMPLATES_FILE).write_text('{"org-a": "Riesgos"}', encoding='utf-8')
            self.assertEqual([], load_sections(root, 'org-a'))


if __name__ == '__main__':
    unittest.main()
