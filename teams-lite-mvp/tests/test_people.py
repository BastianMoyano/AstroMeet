import json
import tempfile
import unittest
from pathlib import Path

from teams_lite.people import (
    PEOPLE_FILE,
    Person,
    canonical_owner,
    known_attendees,
    load_people,
    merge_people,
    remove_person,
    save_people,
    suggest_name,
)
from teams_lite.storage import Storage
from teams_lite.tasks import list_tasks, load_done, set_done, task_key


class PeopleTests(unittest.TestCase):
    def test_aliases_name_one_person_ignoring_case_and_accents(self):
        people = [Person("Luis Pérez", ("luis", "Luis P."))]
        for said in ("Luis", "LUIS", "luis p.", "Luis Perez", "Luis  Pérez"):
            self.assertEqual("Luis Pérez", canonical_owner(said, people), said)
        self.assertEqual("Ana", canonical_owner("Ana", people))  # someone else stays as written

    def test_merging_moves_spellings_between_people(self):
        people = merge_people([], "Luis Pérez", ["luis", "Luis P.", "Luis Pérez"])
        self.assertEqual([Person("Luis Pérez", ("luis", "Luis P."))], people)  # the name is not its own alias
        people = merge_people(people, "Ana Gómez", ["ana", "luis"])  # "luis" was a mistake: it moves
        self.assertEqual([Person("Luis Pérez", ("Luis P.",)), Person("Ana Gómez", ("ana", "luis"))], people)
        people = merge_people(people, "luis perez", ["Lucho"])  # same person, other spelling of the name
        self.assertEqual(Person("Luis Pérez", ("Luis P.", "Lucho")), people[0])
        self.assertEqual([Person("Ana Gómez", ("ana", "luis"))], remove_person(people, "LUIS PÉREZ"))

    def test_people_survive_a_save_and_a_damaged_file_means_none(self):
        with tempfile.TemporaryDirectory() as tmp:
            people = [Person("Luis Pérez", ("luis",)), Person("Ana Gómez", ())]
            save_people(tmp, people)
            self.assertEqual(people, load_people(tmp))
            self.assertEqual([PEOPLE_FILE], [p.name for p in Path(tmp).iterdir()])  # no temporary file left
            (Path(tmp) / PEOPLE_FILE).write_text("{roto", encoding="utf-8")
            self.assertEqual([], load_people(tmp))

    def test_the_suggested_name_comes_from_the_attendees_seen_by_ocr(self):
        attendees = ["Ana Gómez", "Luis Pérez Soto", "Bastián Moyano"]
        self.assertEqual("Luis Pérez Soto", suggest_name(["luis", "Luis P."], attendees))
        self.assertEqual("Carla Díaz", suggest_name(["carla", "Carla Díaz"], attendees))  # the fullest spelling
        self.assertEqual("", suggest_name([], attendees))


class PeopleInTasksTests(unittest.TestCase):
    def test_tasks_show_the_person_and_keep_their_done_state(self):
        with tempfile.TemporaryDirectory() as tmp:
            store = Storage(tmp)
            meeting = store.create_meeting("Daily")
            store.finish_meeting(meeting)
            folder = store.root / meeting
            (folder / "minutes.md").write_text(
                "## Tareas\n| Tarea | Responsable | Fecha |\n|---|---|---|\n"
                "| Migrar el CRM | luis | No indicado |\n| Enviar la propuesta | Luis P. | No indicado |\n",
                encoding="utf-8")
            (folder / "participants.json").write_text(json.dumps({"participants": ["Luis Pérez"]}), encoding="utf-8")
            set_done(folder, task_key("Migrar el CRM", "luis"), True)
            save_people(store.root, [Person("Luis Pérez", ("luis", "Luis P."))])

            tasks = list_tasks(store)
            self.assertEqual(["Luis Pérez", "Luis Pérez"], [task.owner for task in tasks])
            self.assertEqual(["luis", "Luis P."], [task.owner_said for task in tasks])
            self.assertEqual([True, False], [task.done for task in tasks])  # done state keyed by what was said
            self.assertEqual({task_key("Migrar el CRM", "luis")}, load_done(folder))
            self.assertEqual(["Luis Pérez"], known_attendees(store))


if __name__ == "__main__":
    unittest.main()
