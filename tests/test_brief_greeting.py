"""Section F, defect 83: the morning brief greets by the time of day, from one helper. Fictional data only."""
from studioos.mywork_core import salutation_for_hour


def test_salutation_follows_the_hour():
    assert salutation_for_hour(8) == 'Good morning'
    assert salutation_for_hour(14) == 'Good afternoon'
    assert salutation_for_hour(20) == 'Good evening'


def test_brief_text_uses_the_helper_not_a_fixed_morning_greeting():
    import os
    path = os.path.join(os.path.dirname(__file__), '..', 'studioos', 'rhythm_core.py')
    text = open(path, encoding='utf-8').read()
    assert "hello = salutation_for_hour(" in text
    assert "f'Good morning {name}" not in text
