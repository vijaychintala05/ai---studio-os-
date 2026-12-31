"""A chat lookup can show and filter by the name of a linked record, e.g. a snag's supplier. Fictional data."""
import pytest

from studioos import chat_query
from studioos.db import SessionLocal

from .test_sitework import site  # noqa: F401  (site is a fixture)
from .test_snags_in_reports import _two_snags, _user

NAME = 'ABC Fictional Suppliers'


def test_snags_are_listed_and_narrowed_by_the_suppliers_name(site):  # noqa: F811
    _two_snags(site)
    with SessionLocal() as db:
        result, _ = chat_query.query(db, _user(db, 'mgr.site'), {
            'type': 'work_issue', 'fields': ['title', 'supplier.name'],
            'filters': [{'path': 'supplier.name', 'op': 'contains', 'value': 'ABC Fictional'}]})
        assert result['matched'] == 1 and NAME in str(result['rows']) and 'Shutter gap' in str(result['rows'])


@pytest.mark.parametrize('path', ['supplier.gstin', 'supplier.phone', 'supplier.name.name'])
def test_only_the_linked_name_can_be_read(site, path):  # noqa: F811
    with SessionLocal() as db:
        with pytest.raises(ValueError):
            chat_query.query(db, _user(db, 'mgr.site'), {'type': 'work_issue', 'fields': [path]})
