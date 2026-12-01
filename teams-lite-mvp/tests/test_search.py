import json
import os
import tempfile
import unittest
from pathlib import Path

os.environ.setdefault('QT_QPA_PLATFORM', 'offscreen')

from teams_lite.search import MeetingSearch, normalize
from teams_lite.storage import Storage


def _write_transcript(meeting_dir: Path, turns):
    data = [{'start': start, 'end': start + 5, 'source': 'remote', 'speaker': speaker, 'text': text}
            for start, speaker, text in turns]
    (meeting_dir / 'transcript.json').write_text(json.dumps(data), encoding='utf-8')


class MeetingSearchTests(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.store = Storage(self._tmp.name)
        self.search = MeetingSearch(self.store)

    def tearDown(self):
        self._tmp.cleanup()

    def _meeting(self, title):
        meeting_id = self.store.create_meeting(title)
        self.store.finish_meeting(meeting_id)
        return meeting_id, self.store.root / meeting_id

    def test_normalize_ignores_case_and_accents(self):
        self.assertEqual('reunion de diseno', normalize('Reunión de DISEÑO'))

    def test_finds_a_transcript_line_ignoring_case_and_accents(self):
        meeting_id, folder = self._meeting('Daily')
        _write_transcript(folder, [(0, 'Ana', 'Buenos días'), (65, 'Luis', 'Revisemos la Migración del CRM')])
        [hit] = self.search.search('migracion crm')
        self.assertEqual((hit.meeting_id, hit.source, hit.seconds, hit.speaker), (meeting_id, 'transcript', 65, 'Luis'))
        self.assertEqual('Revisemos la Migración del CRM', hit.text)
        self.assertEqual('Daily', hit.title)

    def test_every_word_must_appear_somewhere_in_the_meeting(self):
        _, folder = self._meeting('Daily')
        _write_transcript(folder, [(0, 'Ana', 'presupuesto anual')])
        self.assertEqual([], self.search.search('presupuesto marketing'))
        (folder / 'minutes.md').write_text('# Minuta\n\n## Temas tratados\n- Campaña de marketing\n', encoding='utf-8')
        hits = self.search.search('presupuesto marketing')
        self.assertEqual(['transcript', 'minutes'], [hit.source for hit in hits])
        self.assertEqual('Campaña de marketing', hits[1].text)  # Markdown list marker removed
        self.assertIsNone(hits[1].seconds)

    def test_keeps_at_most_three_lines_per_meeting_best_matches_first(self):
        _, folder = self._meeting('Planificación')
        _write_transcript(folder, [(10 * i, 'Ana', f'tema {i}') for i in range(5)]
                          + [(60, 'Ana', 'tema clave del cliente')])
        hits = self.search.search('tema cliente')
        self.assertEqual(3, len(hits))
        self.assertEqual('tema clave del cliente', hits[0].text)  # matches both words

    def test_a_title_only_match_gives_one_row(self):
        meeting_id, _ = self._meeting('Kickoff Proyecto Atlas')
        [hit] = self.search.search('atlas')
        self.assertEqual((hit.meeting_id, hit.source, hit.text), (meeting_id, 'title', 'Kickoff Proyecto Atlas'))

    def test_newest_meetings_come_first_and_short_queries_find_nothing(self):
        older, _ = self._meeting('Atlas uno')
        newer, _ = self._meeting('Atlas dos')
        with self.store._connect() as db:
            db.execute("UPDATE meetings SET started_utc='2020-01-01T00:00:00+00:00' WHERE id=?", (older,))
        self.assertEqual([newer, older], [hit.meeting_id for hit in self.search.search('atlas')])
        self.assertEqual([], self.search.search(' a '))
        self.assertEqual([], self.search.search(''))

    def test_reads_changed_files_again(self):
        _, folder = self._meeting('Daily')
        _write_transcript(folder, [(0, 'Ana', 'hola')])
        self.assertEqual([], self.search.search('roadmap'))
        _write_transcript(folder, [(0, 'Ana', 'hola'), (3, 'Ana', 'el roadmap nuevo')])
        os.utime(folder / 'transcript.json', ns=(1, 1))  # a different mtime, as a real rewrite has
        self.assertEqual(['el roadmap nuevo'], [hit.text for hit in self.search.search('roadmap')])

    def test_a_meeting_without_files_or_with_a_damaged_transcript_is_skipped_quietly(self):
        _, folder = self._meeting('Vacía')
        _, broken = self._meeting('Rota')
        (broken / 'transcript.txt').write_bytes(b'\xff\xfe\x00roadmap')
        self.assertEqual([], self.search.search('roadmap'))


if __name__ == '__main__':
    unittest.main()
