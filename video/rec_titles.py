from playwright.sync_api import sync_playwright
import pathlib
with sync_playwright() as p:
    b=p.chromium.launch()
    for i,d in enumerate([4000,4000,3500,3500,4500]):
        c=b.new_context(viewport={'width':1920,'height':1080},record_video_dir=f'raw/T{i}',record_video_size={'width':1920,'height':1080})
        pg=c.new_page(); pg.goto(pathlib.Path('titles.html').resolve().as_uri()+f'?c={i}'); pg.wait_for_timeout(d); c.close()
    b.close()
