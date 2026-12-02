"""Chat coverage (CHAT_EVERYTHING_PLAN.md): every route has a label, labels point at real things, chat roles equal the
routes' roles, and the plan's ratchet only goes down. Fictional data only."""
import ast
import json
import re
from pathlib import Path
from types import SimpleNamespace

import pytest
from fastapi import HTTPException

from studioos import chat_coverage as C
from tests import api_surface as S

ROOT = Path(__file__).resolve().parent.parent
BUDGET = ROOT / 'tests' / 'fixtures' / 'chat_coverage_budget.json'
ALL_ROLES = ('admin', 'manager', 'accounts', 'architect', 'site_engineer', 'viewer')


def surface_routes():
    """[(method, path, dependencies)] for every route and method."""
    return [(m, r['path'], r['dependencies']) for r in S.current_surface()['routes'] for m in r['methods']]


def route_roles(deps):
    """Roles named by the route's permit(...) dependency, or None when it only needs a signed-in user."""
    found = None
    for dep in deps:
        m = re.fullmatch(r"permit\.<locals>\.authorize\[(.*)\]", dep)
        if m:
            roles = set(ast.literal_eval(m.group(1)))
            found = roles if found is None else found & roles
    return found


def test_every_route_has_exactly_one_label_and_no_rule_is_stale():
    routes = surface_routes()
    unlabelled = [f'{m} {p}' for m, p, _ in routes if C.classify(m, p) is None]
    assert not unlabelled, ('These routes have no chat label. Add a rule in studioos/chat_coverage.py (ready, link, later or never):\n'
                            + '\n'.join(unlabelled))
    used = set()
    for m, p, _ in routes:
        used.add(C.rules_matching(m, p)[0])
    stale = [C.RULES[i][0] for i in range(len(C.RULES)) if i not in used]
    assert not stale, f'These chat-coverage rules match nothing (remove or fix them): {stale}'


def test_labels_point_at_real_things():
    from studioos.chat_actions import ACTIONS
    keys = {a['key'] for a in ACTIONS}
    nav = (ROOT / 'studioos' / 'static' / 'nav.js').read_text(encoding='utf-8')
    interaction = (ROOT / 'studioos' / 'static' / 'app.js').read_text(encoding='utf-8')
    for pattern, label, detail in C.RULES:
        assert label in (C.READY, C.LINK, C.LATER, C.NEVER), pattern
        if label == C.READY:
            assert detail in keys or (str(detail).startswith('legacy:') and detail.split(':', 1)[1] in C.LEGACY_INTENTS), (pattern, detail)
        elif label == C.LINK:
            assert f"view: '{detail}'" in nav or f"{detail}," in interaction or detail in ('account',), (pattern, detail)
        elif label == C.LATER:
            assert detail in (2, 3, 4, 5, 6, 7), (pattern, detail)
        else:
            assert isinstance(detail, str) and len(detail) > 10, (pattern, 'a never needs its reason')


def test_chat_action_roles_equal_the_routes_they_mirror():
    from studioos.chat_actions import ACTIONS
    by_key = {a['key']: a for a in ACTIONS}
    mirrored = {}
    for m, p, deps in surface_routes():
        label, detail = C.classify(m, p)
        if label == C.READY and detail in by_key:
            mirrored.setdefault(detail, []).append((m, p, route_roles(deps)))
    assert mirrored, 'no chat action is mapped to a route'
    problems = []
    for key, rows in mirrored.items():
        roles = by_key[key]['roles']
        for m, p, route in rows:
            if route is not None and set(roles) != route:
                problems.append(f'{key}: chat allows {sorted(roles)} but {m} {p} allows {sorted(route)}')
    assert not problems, 'Chat and the screen disagree about who may do this:\n' + '\n'.join(problems)


def test_older_chat_intents_follow_the_routes_too(admin):
    from studioos.main import authorize_intent
    problems = []
    for m, p, deps in surface_routes():
        label, detail = C.classify(m, p)
        if label != C.READY or not str(detail).startswith('legacy:'):
            continue
        intent = detail.split(':', 1)[1]
        allowed = set()
        for role in ALL_ROLES:
            try:
                authorize_intent(SimpleNamespace(role=role), intent)
                allowed.add(role)
            except HTTPException:
                pass
        route = route_roles(deps)
        # chat may be stricter than a route that any signed-in user can call, but never looser than a route that names roles
        if route is not None and not allowed <= route:
            problems.append(f'{intent}: chat allows {sorted(allowed - route)} which {m} {p} does not')
    assert not problems, 'Older chat intents are looser than their routes:\n' + '\n'.join(problems)


def test_sensitive_areas_are_never_ready():
    sensitive = (r'^\w+ /api/(settings|users|auth|connector|agents|approval-limits|tickets/policy|system)',)
    for m, p, _ in surface_routes():
        label, _ = C.classify(m, p)
        if any(re.match(s, f'{m} {p}') for s in sensitive):
            assert label in (C.LINK, C.NEVER), f'{m} {p} is a sensitive area but is labelled {label}'


def test_ratchet_only_goes_down():
    counts = C.summarise([(m, p) for m, p, _ in surface_routes()])
    budget = json.loads(BUDGET.read_text(encoding='utf-8'))
    assert counts['unlabelled'] == 0
    assert counts['later'] <= budget['later'], (f'{counts["later"]} routes are still "later" but the budget is {budget["later"]}. '
                                                'A new route needs a label other than later, or its phase must be built.')
    assert counts['later'] == budget['later'], (f'Good: only {counts["later"]} routes are "later" now. Lower "later" to {counts["later"]} in '
                                                'tests/fixtures/chat_coverage_budget.json so it cannot creep back up.')


def test_ontology_coverage_table_is_current():
    text = (ROOT / 'ONTOLOGY.md').read_text(encoding='utf-8')
    a, b = text.index(C.START), text.index(C.END) + len(C.END)
    expected = C.ontology_block([(m, p) for m, p, _ in surface_routes()])
    assert text[a:b] == expected, 'The chat-coverage table in ONTOLOGY.md is out of date. Replace the text between the chat-coverage markers with:\n' + expected
