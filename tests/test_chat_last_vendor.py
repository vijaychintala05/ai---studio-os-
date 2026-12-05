"""J4: the supplier used last time is offered first, marked, and never filled in. Fictional data."""
from studioos.books_chat import last_time_first

CHOICES = [{'label': 'Fictional Alpha', 'value': 1}, {'label': 'Fictional Beta', 'value': 2}]


def test_last_time_comes_first_and_is_marked():
    assert last_time_first(CHOICES, 2) == [{'label': 'Fictional Beta (from last time)', 'value': 2}, CHOICES[0]]


def test_a_supplier_the_person_cannot_see_is_never_offered():
    assert last_time_first(CHOICES, 99) == CHOICES
    assert last_time_first(CHOICES, None) == CHOICES
