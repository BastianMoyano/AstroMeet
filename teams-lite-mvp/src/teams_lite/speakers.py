"""Conservative source-based speaker labels, not voice identification."""
from collections.abc import Mapping
import json
from pathlib import Path

PROFILE_FILE = "profile.json"  # in the data folder: each person using the app keeps their own name


def speaker_for_source(source: str, manual_mapping: Mapping[str, str] | None = None) -> str:
    if manual_mapping and manual_mapping.get(source, '').strip():
        return manual_mapping[source].strip()
    return {'local': 'Local', 'remote': 'Remoto/Desconocido'}.get(source, 'Desconocido')


def load_local_name(data_root: str | Path) -> str:
    """The name of who records, for the microphone's lines; empty (so "Local") when unset or unreadable."""
    try:
        data = json.loads((Path(data_root) / PROFILE_FILE).read_text(encoding='utf-8'))
    except (OSError, ValueError):
        return ''
    name = data.get('name') if isinstance(data, dict) else None
    return ' '.join(name.split()) if isinstance(name, str) else ''


def save_local_name(data_root: str | Path, name: str) -> None:
    """Keep the name of who records; a blank one goes back to "Local"."""
    path = Path(data_root) / PROFILE_FILE
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary = path.with_suffix('.json.tmp')
    temporary.write_text(json.dumps({'name': ' '.join(name.split())}, ensure_ascii=False, indent=2) + '\n',
                         encoding='utf-8')
    temporary.replace(path)
