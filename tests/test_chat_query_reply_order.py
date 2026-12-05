"""Section D, defect 42: a query reply leads with the count and puts the definition last. Fictional data only."""
from studioos import chat_query


def _result(filters=None):
    return {'mode': 'list', 'matched': 2, 'language': 'en', 'column_labels': ['Name', 'Amount'],
            'rows': [{'cells': ['Sand', '1200']}, {'cells': ['Cement', '3400']}], 'filter_summary': filters}


def test_reply_leads_with_the_count():
    lines = chat_query.reply(_result()).split('\n')
    assert lines[0].startswith('Showing 2 of 2')


def test_definition_comes_last_under_how_this_was_counted():
    lines = chat_query.reply(_result('Status is open')).split('\n')
    assert lines[-1].startswith('How this was counted:')
    assert 'Status is open' in lines[-1]
    assert not lines[0].startswith('How this was counted')
