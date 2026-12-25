import pytest
from sqlalchemy import select
from playwright.sync_api import expect
from .check_screens_smoke import Screen,browser
from .test_m3_ui_reports import post_example_invoice
from studioos.db import SessionLocal,SalesReceipt,SalesInvoice,GLAccount,RegisteredBank,GLLine
from studioos.sales_receipts import invoice_outstanding

@pytest.mark.parametrize('width',[360,390])
def test_short_invoice_reply_keeps_receipt(admin,browser,width,monkeypatch):
    monkeypatch.setenv("STUDIOOS_TURN_WORKER", "inline")
    entity=post_example_invoice(admin)
    with SessionLocal() as db:
        inv=db.scalar(select(SalesInvoice).where(SalesInvoice.entity_id==entity)); iid=inv.id
        bank=db.scalar(select(GLAccount).join(RegisteredBank,RegisteredBank.gl_account_id==GLAccount.id).where(GLAccount.entity_id==entity)); bid=bank.id; bankname=bank.name
        assert invoice_outstanding(db,iid)==11800
    with browser.new_context(viewport={'width':width,'height':844},is_mobile=True,has_touch=True,service_workers='block') as ctx:
        s=Screen(ctx,admin,timeout=20000,wait_until='domcontentloaded');p=s.page
        def ask(msg):
            n=p.locator('.cx-msg.ai').count();p.locator('#chatInput').fill(msg);p.locator('#chatSend').tap();expect(p.locator('.cx-msg.ai')).to_have_count(n+1,timeout=20000)
            return p.locator('.cx-msg.ai').last
        initial=ask(f'Record a client payment of 100 into {bankname} ref UTR778899')
        expect(initial).to_contain_text('Which invoice',timeout=20000)
        print(width,bankname,initial.inner_text())
        second=ask('FICT-EXPORT-1'); expect(second).to_contain_text('Receipt drafted for review',timeout=20000)
        print(width,second.inner_text())
        card=p.locator('.cx-card').last
        expect(card).to_be_visible(timeout=20000);print(width,card.inner_text())
        with SessionLocal() as db:
            assert not db.scalars(select(SalesReceipt)).all() and invoice_outstanding(db,iid)==11800
        for box in card.get_by_role('checkbox').all():box.check()
        card.get_by_role('button',name='Approve and save').tap()
        expect(p.get_by_text('Saved.',exact=False).last).to_be_visible(timeout=20000)
        with SessionLocal() as db:
            receipt=db.scalars(select(SalesReceipt)).one();assert (receipt.invoice_id,receipt.deposit_account_id,receipt.amount_paise,receipt.reference)==(iid,bid,10000,'UTR778899')
            assert invoice_outstanding(db,iid)==1800
            lines=list(db.scalars(select(GLLine).where(GLLine.journal_id==receipt.journal_id)))
            assert sum(l.amount_paise for l in lines if l.side=='debit')==sum(l.amount_paise for l in lines if l.side=='credit')==10000
        assert not s.errors,s.errors
