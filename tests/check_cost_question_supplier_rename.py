import pytest
from sqlalchemy import select
from playwright.sync_api import expect
from studioos.db import SessionLocal, FinanceTextEntry, Party, GLPostingRecipe
from .check_screens_smoke import Screen, browser
from .conftest import write
from .test_v0914_chart_of_accounts import books, chat, approve, CEMENT, lines_of
from .test_v098_universal_accounting import save

OLD='Fictional Redwood Suppliers'
NEW='Fictional Redwood Materials'

@pytest.mark.parametrize('width',[360,390])
def test_supplier_payment_survives_contact_rename(admin,browser,width):
    books(admin)
    purchase=chat(admin,CEMENT.replace('Sri Ram Traders',OLD))
    assert approve(admin,purchase).is_success
    pay=chat(admin,f'Paid 24,780 to {OLD} by bank transfer')
    assert approve(admin,pay).is_success
    with SessionLocal() as db:
        party=db.scalar(select(Party).where(Party.name==OLD))
        pid=party.id
        paid=db.scalar(select(FinanceTextEntry).join(GLPostingRecipe,GLPostingRecipe.id==FinanceTextEntry.recipe_id).where(GLPostingRecipe.key=='vendor_payment'))
        assert paid.party_id==pid and paid.total_paise==2478000
        assert ('ICICI Current - Fictional','credit',2478000) in lines_of(paid.journal_id)
    def ask_in_ui(screen, name):
        page=screen.page
        page.locator('#chatInput').fill(f'How much did we pay {name}?')
        page.locator('#chatSend').tap()
        expect(page.locator('.cx-msg.ai').last).to_contain_text(name,timeout=20000)
        return page.locator('.cx-msg.ai').last.inner_text()
    phone=dict(viewport={'width':width,'height':844},is_mobile=True,has_touch=True,service_workers='block')
    with browser.new_context(**phone) as ctx:
        screen=Screen(ctx,admin,timeout=20000,wait_until='domcontentloaded')
        assert f'₹24,780 paid to {OLD}' in ask_in_ui(screen,OLD)
        screen.open_view('contacts')
        page=screen.page
        page.get_by_role('button',name=OLD,exact=True).tap()
        page.get_by_role('button',name='Edit details',exact=True).tap()
        form=page.locator('#bkPartyEditForm')
        expect(form).to_be_visible()
        form.locator('[name=name]').fill(NEW)
        with page.expect_response(lambda r:r.request.method=='POST' and r.url.endswith(f'/api/books/parties/{pid}/edit')) as drafted:
            form.get_by_role('button',name='Send for approval').tap()
        assert drafted.value.ok,drafted.value.text()
        tid=drafted.value.json()['ticket_id']
        assert admin.get(f'/api/books/parties/{pid}').json()['party']['name']==OLD
        approved=write(admin,'post',f'/api/tickets/{tid}/approve-and-save')
        assert approved.is_success,approved.text
        assert admin.get(f'/api/books/parties/{pid}').json()['party']['name']==NEW
        assert not screen.errors,sorted(screen.errors)
    with browser.new_context(**phone) as ctx:
        screen=Screen(ctx,admin,timeout=20000,wait_until='domcontentloaded')
        result=ask_in_ui(screen,NEW)
        direct=chat(admin,f'How much did we pay {NEW}?')['reply']
        assert f'₹24,780 paid to {NEW}' in direct
        assert f'₹24,780 paid to {NEW}' in result
        assert not screen.errors,sorted(screen.errors)
