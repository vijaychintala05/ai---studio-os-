"""A travel claim can be worked out as kilometres times a rate. Fictional figures only."""
from tests.gk_harness import needs_node, run


@needs_node
def test_distance_times_rate_fills_the_amount_and_note():
    out = run(['money_form.js'], r"""
      console.log(JSON.stringify([zxMileage('42.5', '10'), zxMileage('3', '9.33'), zxMileage('', '10'), zxMileage('5', '-1')]));
    """)
    assert out == [{'amount': '425.00', 'note': 'Mileage: 42.5 km at ₹10 per km'},
                   {'amount': '27.99', 'note': 'Mileage: 3 km at ₹9.33 per km'}, None, None]
