import json
import tempfile
import unittest
from pathlib import Path

from teams_lite.speakers import PROFILE_FILE, load_local_name, save_local_name, speaker_for_source

class SpeakerTests(unittest.TestCase):
    def test_cautious_association(self):
        self.assertEqual(speaker_for_source('local'), 'Local')
        self.assertEqual(speaker_for_source('remote'), 'Remoto/Desconocido')
        self.assertEqual(speaker_for_source('remote', {'remote': 'Ana'}), 'Ana')
        self.assertEqual(speaker_for_source('other'), 'Desconocido')


class LocalNameTests(unittest.TestCase):
    def test_the_name_of_who_records_is_kept_in_the_data_folder(self):
        with tempfile.TemporaryDirectory() as root:
            self.assertEqual('', load_local_name(root))  # nobody set it: transcripts say "Local"
            save_local_name(root, '  Bastián   Moyano ')
            self.assertEqual('Bastián Moyano', load_local_name(root))
            self.assertEqual({'name': 'Bastián Moyano'},
                             json.loads((Path(root) / PROFILE_FILE).read_text(encoding='utf-8')))
            self.assertEqual('Bastián Moyano', speaker_for_source('local', {'local': load_local_name(root)}))
            save_local_name(root, '   ')  # blank goes back to "Local"
            self.assertEqual('', load_local_name(root))
            (Path(root) / PROFILE_FILE).write_text('{roto', encoding='utf-8')
            self.assertEqual('', load_local_name(root))  # a damaged file means no name
