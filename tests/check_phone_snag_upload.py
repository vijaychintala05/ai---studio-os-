import pytest
from playwright.sync_api import Page,expect
from .check_screens_smoke import Screen,browser
from .test_snag_photos import snag,png
from .test_v018_time_app import staff
from .conftest import write

@pytest.mark.parametrize('width',[360,390])
def test_site_engineer_can_upload_before_and_after(admin,browser,width,monkeypatch,tmp_path):
    monkeypatch.setenv('STUDIOOS_FILES_DIR',str(tmp_path/'files'))
    old=Page.goto
    monkeypatch.setattr(Page,'goto',lambda self,url,**kw:old(self,url,wait_until='domcontentloaded',timeout=30000))
    name='Fictional terrace works'
    project,snag_id=snag(admin,name)
    site,uid=staff(admin,'fic.snag','site_engineer')
    assigned=write(admin,'put',f'/api/projects/{project}/members',{'user_ids':[uid]})
    assert assigned.status_code==200,assigned.text
    with browser.new_context(viewport={'width':width,'height':820},has_touch=True,is_mobile=True,service_workers='block') as ctx:
        screen=Screen(ctx,site); page=screen.page
        page.get_by_role('navigation',name='Main tabs').get_by_role('button',name='Projects',exact=True).tap()
        page.locator('#mainContent [data-project-open]').filter(has_text=name).first.tap()
        page.locator('.ops-menu > summary').tap()   # on a phone the project pages sit in one menu
        page.get_by_role('tab',name=__import__('re').compile('Site & Snags')).tap()
        for slot in ['before','after']:
            with page.expect_file_chooser() as curr:
                page.get_by_role('button',name=f'Photo {slot}',exact=True).tap()
            with page.expect_response(lambda r:r.request.method=='POST' and r.url.endswith(f'/api/snags/{snag_id}/photos')) as put:
                curr.value.set_files({'name':f'fictional-{slot}.png','mimeType':'image/png','buffer':png(1 if slot=='before' else 2)})
            assert put.value.ok,put.value.text()
            expect(page.get_by_role('img',name=f'{slot} photo of Crack in wall')).to_be_visible()
        assert [x['slot'] for x in site.get(f'/api/snags/{snag_id}/photos').json()]==['before','after']
        assert not screen.errors,sorted(screen.errors)
    site.close()
