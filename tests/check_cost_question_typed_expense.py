import pytest
from sqlalchemy import select
from playwright.sync_api import expect
from studioos.db import SessionLocal, FinanceTextEntry, FinanceExpense, Party, GLPostingRecipe
from .check_screens_smoke import Screen, browser
from .test_chat_everyday_money import spend
from .test_v0914_chart_of_accounts import books, lines_of

@pytest.mark.parametrize('width',[360,390])
def test_chat_counts_form_and_typed_supplier_expense(admin,browser,width):
    project,_=books(admin)
    spend(admin,project,'Fictional timber',120000)
    with browser.new_context(service_workers='block',viewport={'width':width,'height':844},is_mobile=True,has_touch=True) as ctx:
        screen=Screen(ctx,admin,timeout=20000,wait_until='domcontentloaded')
        page=screen.page
        def say(text):
            page.locator('#chatInput').fill(text)
            page.locator('#chatSend').click()
        question='How much did we pay ABC Fictional Suppliers?'
        say(question)
        expect(page.locator('.cx-msg.ai').last).to_contain_text('₹1,200 paid to ABC Fictional Suppliers',timeout=20000)
        say('spent 5000 cash on cement for Fictional Project A')
        card=page.locator('.cx-card').last
        expect(card).to_contain_text('₹5,000',timeout=20000)
        card.get_by_role('button',name='Open form').tap()
        dialog=page.get_by_role('dialog')
        dialog.get_by_label('Supplier').select_option('ABC Fictional Suppliers')
        dialog.get_by_role('button',name='OK').tap()
        expect(dialog).to_have_count(0)
        approve=card.get_by_role('button',name='Approve and save')
        expect(approve).to_be_visible(timeout=20000)
        with SessionLocal() as db:
            assert list(db.scalars(select(FinanceTextEntry)))==[]
        for box in card.get_by_role('checkbox').all():
            box.check()
        approve.tap()
        expect(page.get_by_text('Saved.',exact=False).last).to_be_visible(timeout=20000)
        with SessionLocal() as db:
            typed=db.scalars(select(FinanceTextEntry)).one()
            expense=db.scalars(select(FinanceExpense)).one()
            supplier=db.get(Party,typed.party_id)
            assert supplier.name=='ABC Fictional Suppliers' and expense.vendor_id==supplier.id
            assert (typed.total_paise,expense.amount_paise)==(500000,120000)
            assert db.get(GLPostingRecipe,typed.recipe_id).key=='expense'
            assert ('Cash in Hand','credit',500000) in lines_of(typed.journal_id)
        say(question)
        expect(page.locator('.cx-msg.ai').last).to_contain_text('₹6,200 paid to ABC Fictional Suppliers',timeout=20000)
        from .test_v0914_chart_of_accounts import chat
        assert '₹6,200 paid to ABC Fictional Suppliers' in chat(admin,question)['reply']
        assert not screen.errors,sorted(screen.errors)
