"""PR C: the invented-amount guard must still block every reply that states an amount, but must stop blocking ordinary
answers that merely contain a digit and a money word somewhere. Fictional text only."""
import pytest

from studioos.chat_figures import unverified_numbers

BLOCK = [
    ('What is the approved budget for Lake House?', 'It is 500000.'),                      # money question, bare digits
    ('How is Lake House going?', 'The budget is ₹5,00,000 and 3 tasks are open.'),         # a currency amount, any question
    ('How is Lake House going?', 'About 5 lakh has been spent so far.'),                   # lakh amount
    ('How is Lake House going?', 'Costs so far are 450000.'),                              # money word next to bare digits
    ('How is Lake House going?', 'You have spent 450000 on tiles.'),
    ('How is Lake House going?', 'Budget 450000, one open task.'),
    ('Project update?', 'Total: $500.'),
    ('Project update?', 'Paid 1200 to the vendor.'),
    ('बजट कितना है?', 'बजट 500000 है।'),
    ('How is Lake House going?', 'The cost across the whole project is 450000.'),   # a few words between
]
ALLOW = [
    ('How is the design work going overall?', 'One open task: order tiles by 20 Dec. Please pay attention to site safety.'),
    ('Help me write a meeting agenda', '1. Review the drawings\n2. Budget review\n3. Next steps and owners'),
    ('Which projects do I have?', 'You have 2 projects: Fictional Lake House and Fictional Hill Office. Costs are on the Projects screen.'),
    ('Lake House status?', 'Stage: Enquiry. 3 open tasks. The payment schedule is on the Projects screen.'),
    ('Mere assigned projects kaun se hain?', 'Aapke records mein 1 project hai: Fictional Lake House.'),
]


@pytest.mark.parametrize('message,reply', BLOCK)
def test_replies_that_state_an_amount_are_still_blocked(message, reply):
    assert unverified_numbers(message, reply)


@pytest.mark.parametrize('message,reply', ALLOW)
def test_ordinary_answers_with_a_digit_and_a_money_word_are_not_blocked(message, reply):
    assert not unverified_numbers(message, reply)
