"""Section D, defect 44: each task in a chat task list opens its own record. Fictional data only."""
from studioos.chat_actions import _task_links


def test_each_listed_task_links_to_its_record():
    rows = [{'id': 7, 'project_id': 3, 'title': 'Fix gate'}, {'id': 9, 'project_id': 3, 'title': 'Pour slab'}]
    links = _task_links(rows)
    assert [(l['kind'], l['record_kind'], l['id'], l['project_id']) for l in links] == [
        ('source', 'task', 7, 3), ('source', 'task', 9, 3)]


def test_task_without_ids_gets_no_link():
    assert _task_links([{'title': 'No ids'}]) == []
