"""Optional desktop test: run the server, install Playwright separately, then
python tools/browser_smoke.py. Creates a disposable local demo account.
"""
import argparse
import uuid
from pathlib import Path
from playwright.sync_api import sync_playwright,expect

def main():
    parser=argparse.ArgumentParser()
    parser.add_argument('--base',default='http://127.0.0.1:8000')
    parser.add_argument('--headful',action='store_true')
    args=parser.parse_args()
    clip=Path(__file__).resolve().parents[2]/'demo'/'traceory-demo-input.mp4'
    with sync_playwright() as p:
        browser=p.chromium.launch(headless=not args.headful)
        page=browser.new_page(viewport={'width':1440,'height':900},accept_downloads=True)
        errors=[]
        page.on('pageerror',lambda e: errors.append(str(e)))
        page.goto(args.base)
        page.get_by_role('button',name='Create an account').click()
        page.locator('#username').fill('demo-'+uuid.uuid4().hex[:10])
        page.locator('#password').fill('Local-demo-'+uuid.uuid4().hex)
        page.locator('#auth-submit').click()
        expect(page.locator('#stat-copies')).to_have_text('0',timeout=15000)
        page.get_by_role('button',name='+ Protect video').click()
        page.locator('#copy-label').fill('Demo Partner A')
        page.locator('#protect-file').set_input_files(str(clip))
        page.get_by_role('button',name='Queue protection job').click()
        expect(page.locator('#protect-job')).to_contain_text('succeeded',timeout=120000)
        with page.expect_download() as download:
            page.locator('#download').click()
        import tempfile
        with tempfile.TemporaryDirectory() as tmp:
            out=Path(tmp)/'protected.mp4'
            download.value.save_as(str(out))
            page.locator('[data-view=verify]').click()
            page.locator('#verify-file').set_input_files(str(out))
            page.get_by_role('button',name='Queue verification job').click()
            expect(page.locator('#verify-job')).to_contain_text('verified',timeout=120000)
        page.set_viewport_size({'width':390,'height':844})
        assert page.evaluate('document.documentElement.scrollWidth <= innerWidth'), 'Mobile overflow'
        assert not errors, errors
        browser.close()
        print('PASS: local browser upload, download, verification and mobile width. Camera recording requires separate manual testing.')
if __name__=='__main__': main()
