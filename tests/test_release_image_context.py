"""Every file the Dockerfile copies from the build folder must be let through by .dockerignore, or a clean build (the GitHub
release build included) fails. Reads the two files only; no Docker needed."""
import re
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


def copied_sources():
    names = []
    for line in (ROOT / 'Dockerfile').read_text().splitlines():
        m = re.match(r'^COPY\s+(?:--\S+\s+)*(.+?)\s+\S+\s*$', line.strip())
        if m and 'from=' not in line:
            names += m.group(1).split()
    return names


def test_every_copied_file_is_allowed_through_dockerignore():
    allowed = {l[1:].strip().rstrip('/') for l in (ROOT / '.dockerignore').read_text().splitlines() if l.startswith('!')}
    sources = copied_sources()
    assert {'requirements.txt', 'constraints.txt', 'VERSION', 'studioos', 'agents'} <= {s.rstrip('/').lstrip('./') for s in sources}
    for source in sources:
        assert source.rstrip('/').lstrip('./') in allowed, f'{source} is copied by the Dockerfile but .dockerignore hides it'


def test_the_image_still_leaves_out_secrets_and_data():
    text = (ROOT / '.dockerignore').read_text()
    assert text.splitlines()[1] == '**'                       # everything is hidden unless listed
    assert '**/.env*' in text
    for never in ('!data', '!backups', '!.env', '!tests', '!ops', '!.git'):
        assert never not in text
