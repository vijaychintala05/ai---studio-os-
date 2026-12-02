"""Provider default models: no retired model is a default, and Settings gets a short list of suggestions."""
import re

from studioos import providers
from studioos.providers import DEFAULT_MODELS, SUGGESTED_MODELS, provider_status

RETIRED_PREFIXES = ('gemini-2.0', 'gemini-1.', 'claude-3-5', 'claude-3-', 'claude-2')


def test_no_default_or_suggestion_is_a_retired_model():
    for provider, model in DEFAULT_MODELS.items():
        assert not model.startswith(RETIRED_PREFIXES), f'{provider} default {model} is retired'
    for provider, models in SUGGESTED_MODELS.items():
        assert not any(model.startswith(RETIRED_PREFIXES) for model in models), provider


def test_every_default_is_one_of_the_suggestions_and_names_are_plain():
    assert set(SUGGESTED_MODELS) == set(DEFAULT_MODELS)
    for provider, models in SUGGESTED_MODELS.items():
        assert DEFAULT_MODELS[provider] in models
        assert len(models) == len(set(models))
        assert all(re.fullmatch(r'[A-Za-z0-9][A-Za-z0-9._/:-]{1,119}', model) for model in models)


def test_gemini_and_claude_defaults_are_current():
    assert DEFAULT_MODELS['gemini'] == 'gemini-3.5-flash'
    assert DEFAULT_MODELS['claude'] == 'claude-haiku-5-5'      # the cheapest current model; the owner chose Haiku only
    assert {'claude-haiku-5-5', 'claude-sonnet-5-5', 'claude-opus-5-5'} <= set(SUGGESTED_MODELS['claude'])


def test_settings_screen_data_carries_the_suggestions_without_the_key(admin, monkeypatch):
    monkeypatch.setenv('GEMINI_API_KEY', 'AIza-fictional-suggestion-key')
    monkeypatch.delenv('GEMINI_MODEL', raising=False)
    data = admin.get('/api/settings').json()
    rows = {row['id']: row for row in data['providers']}
    assert rows['gemini']['model'] == 'gemini-3.5-flash'
    assert rows['gemini']['suggested_models'] == list(SUGGESTED_MODELS['gemini'])
    assert rows['demo']['suggested_models'] == []
    assert 'AIza-fictional-suggestion-key' not in str(data)


def test_a_saved_model_still_wins_over_the_default(admin, monkeypatch):
    """Someone who already saved a model keeps it; only people with no saved model get the new default."""
    monkeypatch.setenv('GEMINI_MODEL', 'gemini-fictional-saved')
    assert provider_status('gemini')['model'] == 'gemini-fictional-saved'
    assert providers.DEFAULT_MODELS['gemini'] != 'gemini-fictional-saved'
