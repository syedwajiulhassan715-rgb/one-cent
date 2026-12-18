import time, json, re, sys
from playwright.sync_api import sync_playwright
U='http://localhost:8050'; VP={'width':1920,'height':1080}; T={}
def ctx(b,name): return b.new_context(viewport=VP, record_video_dir=f'raw/{name}', record_video_size=VP)
def smooth(pg, sel):
    pg.evaluate("s=>document.querySelector(s).scrollIntoView({behavior:'smooth',block:'start'})", sel); pg.wait_for_timeout(1400)
with sync_playwright() as p:
    b=p.chromium.launch()
    # Clip A
    c=ctx(b,'A'); pg=c.new_page(); pg.goto(U+'/project?as=maya'); pg.wait_for_timeout(2500)
    smooth(pg,'#needs-wrap'); pg.wait_for_timeout(3000)
    smooth(pg,'#board'); pg.wait_for_timeout(3000)
    smooth(pg,'#agents-panel'); pg.wait_for_timeout(3000)
    c.close()
    # Clip B
    cm=ctx(b,'Bm'); cj=ctx(b,'Bj'); m=cm.new_page(); j=cj.new_page(); t0=time.time()
    m.goto(U+'/project?as=maya'); j.goto(U+'/project?as=jonas'); m.wait_for_timeout(2500)
    for pg in (m,j): smooth(pg,'#needs-wrap')
    j.wait_for_timeout(2000)
    btn=j.locator('button.opt', has_text='Leave the line out when no credit is applied')
    if btn.count():
        btn.first.hover(); j.wait_for_timeout(600); btn.first.click(); T['click']=time.time()-t0
    else: print('no H-2 button'); T['click']=time.time()-t0
    j.wait_for_timeout(2500)
    for pg in (m,j): pg.evaluate("()=>document.querySelector('article[data-task=\"H-2\"]').scrollIntoView({behavior:'smooth',block:'center'})")
    j.wait_for_timeout(4000); T['wait_start']=time.time()-t0
    ok=False
    for i in range(300):
        if m.locator('article[data-task="H-2"].s-done').count(): ok=True; break
        m.wait_for_timeout(1000)
    T['done']=time.time()-t0; T['ok']=ok
    for pg in (m,j):
        pg.evaluate("()=>document.querySelector('article[data-task=\"H-2\"]').scrollIntoView({block:'start'})")
    m.wait_for_timeout(1500)
    for pg in (m,j):
        s=pg.locator('article[data-task="H-2"] details summary', has_text='Show diff')
        if s.count(): s.first.click()
    m.wait_for_timeout(6000); T['end']=time.time()-t0
    cm.close(); cj.close()
    # Clip C
    c=ctx(b,'C'); pg=c.new_page(); t0=time.time(); pg.goto(U+'/project?as=maya'); pg.wait_for_timeout(2000)
    pg.click('#new-open'); pg.wait_for_timeout(800)
    pg.locator('#new-form input[name=title]').type('Add a free-delivery hint under the total', delay=35)
    pg.evaluate("""()=>{const s=document.getElementById('new-assignee');for(const o of s.options){if(/sara/i.test(o.textContent)){s.value=o.value;s.dispatchEvent(new Event('change',{bubbles:true}));}}}""")
    pg.wait_for_timeout(700)
    pg.evaluate("""()=>{const s=document.getElementById('new-agent');for(const o of s.options){if(/codex/i.test(o.textContent)){s.value=o.value;s.dispatchEvent(new Event('change',{bubbles:true}));}}}""")
    pg.wait_for_timeout(1200); pg.click('#new-form button[value=create]'); pg.wait_for_timeout(2000)
    card=pg.locator('article.tcard', has_text='Add a free-delivery hint under the total').last
    card.scroll_into_view_if_needed(); pg.evaluate("e=>e.scrollIntoView({behavior:'smooth',block:'center'})", card.element_handle()); pg.wait_for_timeout(1500)
    st=card.locator('button[data-act=start]')
    if st.count(): st.hover(); pg.wait_for_timeout(500); st.click(); T['c_start']=time.time()-t0
    else: print('no start btn')
    for i in range(20):
        pg.wait_for_timeout(1000)
        try: pg.evaluate("e=>e.scrollIntoView({block:'center'})", card.element_handle())
        except Exception: pass
    T['c_status']=card.inner_text()[:300]
    c.close()
    # Clip D
    c=ctx(b,'D'); pg=c.new_page(); pg.goto(U+'/client'); pg.wait_for_timeout(7500); c.close()
    b.close()
json.dump(T,open('times.json','w'),indent=1); print(json.dumps(T).encode('ascii','replace').decode())
