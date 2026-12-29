import os, sys, json, sqlite3, time, ctypes, threading, queue, datetime as dt
from pathlib import Path
import tkinter as tk
from tkinter import font, messagebox
HOME=Path(os.getenv('CODEX_HOME') or Path.home()/'.codex')
cache={}
def readlog(path):
    p=Path(path)
    try:
        st=p.stat()
        key=(st.st_size,st.st_mtime_ns)
        if cache.get(path,(None,))[0]==key:return cache[path][1]
        context=quota=None
        with p.open('rb') as f:
            end=st.st_size
            fragment=b''
            while end and not (context and quota):
                start=max(0,end-131072)
                f.seek(start)
                lines=(f.read(end-start)+fragment).split(b'\n')
                fragment=lines.pop(0) if start else b''
                end=start
                for line in reversed(lines):
                    if b'"token_count"' not in line or not line.startswith(b'{'):continue
                    try:
                        e=json.loads(line)
                        x=e['payload']
                        if e['type']!='event_msg' or x.get('type')!='token_count':continue
                        stamp=dt.datetime.fromisoformat(e['timestamp'].replace('Z','+00:00')).timestamp()
                        a=x.get('info') or {}
                        cap=a.get('model_context_window')
                        used=(a.get('last_token_usage') or {}).get('input_tokens')
                        if not context and cap and used is not None:context=(stamp,used,cap)
                        r=x.get('rate_limits') or {}
                        if not quota and r.get('limit_id') in (None,'codex'):
                            windows={v['window_minutes']:v for v in [r.get('primary'),r.get('secondary')] if v and v.get('used_percent') is not None and v.get('window_minutes')}
                            if windows:quota=(stamp,windows)
                        if context and quota:break
                    except (KeyError,TypeError,ValueError,AttributeError):pass
        cache[path]=(key,(context,quota))
        return context,quota
    except OSError:return None,None

def snapshot():
    db=max(HOME.glob('state_*.sqlite'),key=lambda p:p.stat().st_mtime)
    con=sqlite3.connect(db.as_uri()+'?mode=ro',uri=True,timeout=2)
    try:
        rows=con.execute("""select id,coalesce(nullif(name,''),title),rollout_path,updated_at from threads
            where archived=0 and source not like '%subagent%' and agent_role is null
            and coalesce(title,'')!='Guardian review' order by updated_at desc limit 8""").fetchall()
    finally:con.close()
    out=[]; quotas={}
    for i,title,p,t in rows:
        c,q=readlog(p) if p else (None,None)
        if q:
            for k,v in q[1].items():
                if k not in quotas or quotas[k][0]<q[0]:quotas[k]=(q[0],v)
        out.append((i,' '.join((title or '未命名对话').split()),t,c))
    return out,quotas

def advice(percent):
    if percent<60:return '继续当前对话','#087864'
    if percent<75:return '阶段结束时小结','#2860a5'
    if percent<85:return '建议整理进度','#a4620a'
    return '考虑交接后新开','#b94235'
def fmt(t):
    d=dt.datetime.fromtimestamp(t)
    return d.strftime('%H:%M' if d.date()==dt.date.today() else '%m/%d %H:%M')

if __name__=='__main__':
    if '--check' in sys.argv:
        rows,q=snapshot()
        print(len(rows),list(q),[(i[:8],round(c[1]/c[2]*100,1) if c else None) for i,_,_,c in rows])
        assert rows and 300 in q and 10080 in q and any(c for *_,c in rows)
        sys.exit()
    win=ctypes.windll.user32
    win.SetProcessDPIAware()
    name='Codex 会话监控'
    old=win.FindWindowW(None,name)
    if old:
        win.ShowWindow(old,9);win.SetForegroundWindow(old);sys.exit()
    root=tk.Tk();root.title(name)
    s=max(1,root.winfo_fpixels('1i')/96)
    def u(n):return round(n*s)
    root.geometry(f'{min(u(685),root.winfo_screenwidth()-48)}x{min(u(715),root.winfo_screenheight()-110)}')
    root.minsize(u(510),u(425))
    bg='#f1f4f7'; ink='#152b39'; sub='#506779'; green='#087864'
    root.configure(bg=bg)
    top=tk.Canvas(root,height=u(200),bg=bg,highlightthickness=0);top.pack(fill='x')
    foot=tk.Label(root,text='本地只读  ·  每 10 秒刷新  ·  点击对话查看详情',fg=sub,bg=bg,font=('Microsoft YaHei UI',-u(12)),pady=u(9));foot.pack(side='bottom',fill='x')
    scroll=tk.Scrollbar(root);scroll.pack(side='right',fill='y')
    body=tk.Canvas(root,bg=bg,highlightthickness=0,yscrollcommand=scroll.set);body.pack(fill='both',expand=True);scroll.config(command=body.yview)
    fonts={}
    def face(size,bold=False):
        if (size,bold) not in fonts:fonts[size,bold]=font.Font(family='Microsoft YaHei UI',size=-u(size),weight='bold' if bold else 'normal')
        return fonts[size,bold]
    def text(c,x,y,t,size=13,col=ink,b=False,anchor='w'):
        c.create_text(u(x),u(y),text=t,font=face(size,b),fill=col,anchor=anchor)
    def rect(c,x,y,w,h,col):
        c.create_rectangle(u(x),u(y),u(x+w),u(y+h),width=0,fill=col)
    def bar(c,x,y,w,p,color,track='#e5ebf0'):
        rect(c,x,y,w,6,track)
        if p:rect(c,x,y,w*min(100,max(0,p))/100,6,color)
    def clipped(t,w):
        f=face(15,True);a=t[:110]
        while a and f.measure(a+'…')>u(w):a=a[:-1]
        return a+('…' if a!=t else '')
    data=([],{});status='正在读取本地记录';jobs=queue.Queue();busy=False
    def draw(*_):
        rows,qs=data
        w=top.winfo_width()/s;bw=body.winfo_width()/s
        if w<100:return
        top.delete('all');body.delete('all')
        text(top,20,25,'账户额度',20,ink,True)
        text(top,w-20,25,status,12,sub,False,'e')
        cw=(w-52)/2
        for k,(mins,label) in enumerate([(300,'五小时'),(10080,'每周')]):
            x=20+k*(cw+12);rect(top,x,49,cw,103,'#143344')
            q=qs.get(mins);percent=None;hint='等待新的用量记录'
            if q:
                stamp,v=q;reset=v.get('resets_at')
                if not reset or reset>time.time():
                    percent=v['used_percent']
                    hint=('重置 '+fmt(reset)+'   ·   ' if reset else '')+'采样 '+fmt(stamp)
                else:hint='已过重置时间，等待新记录'
            text(top,x+15,74,label+'已用',14,'#eef6f9',True)
            text(top,x+cw-15,74,f'{percent:g}%' if percent!=None else '—',21,'white',True,'e')
            bar(top,x+15,96,cw-30,percent,'#72e1c6' if (percent or 0)<80 else '#ffbd72','#365566')
            text(top,x+15,128,hint,12,'#d3e2ec')
        text(top,20,179,'最近对话',17,ink,True)
        text(top,w-20,179,'上下文占用估算  ·  仅按容量建议',12,sub,False,'e')
        for j,(i,title,t,c) in enumerate(rows):
            y=110*j;x=20;right=bw-16
            rect(body,x,y,right-x,100,'white')
            text(body,x+14,y+21,clipped(title,right-x-147),15,ink,True)
            text(body,right-14,y+21,fmt(t),12,sub,False,'e')
            if c:
                stamp,n,m=c;pc=n*100/m;msg,color=advice(pc)
                bar(body,x+14,y+48,right-x-104,pc,color)
                text(body,right-14,y+50,f'{pc:.1f}%',16,color,True,'e')
                text(body,x+14,y+77,f'已用 {n:,} / {m:,}  ·  剩余 {max(0,100-pc):.1f}%',12,sub)
                text(body,right-14,y+77,msg,13,color,True,'e')
            else:text(body,x+14,y+63,'暂无上下文记录',13,sub)
        body.configure(scrollregion=(0,0,u(bw),max(body.winfo_height(),u(110*len(rows)))))
        if not rows:text(body,20,32,'暂未读取到普通对话',14,sub)
    def detail(e):
        j=int(body.canvasy(e.y)/u(110))
        if 0<=j<len(data[0]):
            i,title,t,c=data[0][j]
            messagebox.showinfo('对话详情',title[:420]+('…' if len(title)>420 else '')+'\n\n对话编号  '+i+'\n最后活动  '+fmt(t)+('\n用量采样  '+fmt(c[0]) if c else '')+'\n\n上下文按最近一次请求的输入量估算。账户额度由多条对话共享。容量建议无法衡量理解质量。',parent=root)
    def fetch():
        try:jobs.put(snapshot())
        except Exception as e:jobs.put(type(e).__name__)
    def poll():
        global busy,status,data
        if not jobs.empty():
            result=jobs.get();busy=False
            if isinstance(result,str):status='读取失败  '+result
            else:data=result;status=time.strftime('%H:%M:%S')+' 已刷新'
            draw()
        root.after(350,poll)
    def refresh():
        global busy
        if not busy:
            busy=True;threading.Thread(target=fetch,daemon=True).start()
        root.after(10000,refresh)
    body.bind('<Configure>',draw);body.bind('<Button-1>',detail)
    root.bind('<MouseWheel>',lambda e:body.yview_scroll(-int(e.delta/120),'units'))
    root.bind('<F5>',lambda e:threading.Thread(target=fetch,daemon=True).start() if not busy else None)
    if '--smoke' in sys.argv:
        root.attributes('-alpha',0.0)
        root.update()
        data=snapshot()
        for width in (510,685,900):
            root.geometry(f'{u(width)}x{u(500)}')
            root.update();draw();root.update()
            print(width,len(body.find_all()),len(top.find_all()),body.bbox('all'))
            assert len(body.find_all())>=40 and len(top.find_all())>=14
            for canvas in (body,top):
                for i in canvas.find_all():
                    a,b,c,d=canvas.bbox(i)
                    assert a>=0 and c<=canvas.winfo_width()+2
        root.destroy()
    else:
        refresh();poll();root.mainloop()

