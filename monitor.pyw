import os, sys, json, sqlite3, time, ctypes, threading, queue, datetime as dt
from pathlib import Path
import tkinter as tk
from tkinter import font
from dataclasses import dataclass

@dataclass(frozen=True)
class Request:
    stamp: float
    used: int
    cap: int | None
    hit: int | None
    reset: int | None

    @property
    def missed(self):
        return None if self.hit is None else self.used-self.hit

    @property
    def percent(self):
        return self.hit*100/self.used if self.used and self.hit is not None else None

def number(n):
    return '—' if n is None else f'{n:,}'

def rate(n):
    return '—' if n is None else f'{n:.2f}%'

def summary(history):
    valid=[r for r in history if r.hit is not None]
    total=sum(r.used for r in valid)
    missed=sum(r.missed for r in valid) if valid else None
    return len(valid),missed,100*(total-missed)/total if total else None

def crossed(older,newer):
    return bool(older.reset and newer.reset and older.stamp < older.reset <= newer.stamp < newer.reset)

def cache_label(r,now):
    age=max(0,int(now-r.stamp))
    when=('刚刚' if age<60 else f'{age//60} 分钟前' if age<3600 else
          f'{age//3600} 小时前' if age<86400 else fmt(r.stamp))
    p=r.percent
    color=('#506779' if p is None or age>=3600 else '#087864' if p>=90 else
           '#a4620a' if p>=50 else '#b94235')
    return '上次缓存命中 '+rate(p),color,when
HOME=Path(os.getenv('CODEX_HOME') or Path.home()/'.codex')
cache={}
def readlog(path):
    p=Path(path)
    try:
        st=p.stat()
        key=(st.st_size,st.st_mtime_ns)
        if cache.get(path,(None,))[0]==key:return cache[path][1]
        history=[]
        quota=previous=None
        with p.open('rb') as f:
            end=st.st_size
            fragment=b''
            while end:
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
                        r=x.get('rate_limits') or {}
                        windows={}
                        if r.get('limit_id') in (None,'codex'):
                            windows={v['window_minutes']:v for v in [r.get('primary'),r.get('secondary')] if v and v.get('used_percent') is not None and v.get('window_minutes')}
                            if windows and not quota:quota=(stamp,windows)
                        last=a.get('last_token_usage') or {}
                        used=last.get('input_tokens')
                        if type(used)!=int or used<0:continue
                        hit=last.get('cached_input_tokens')
                        if type(hit)!=int or not 0<=hit<=used:hit=None
                        if type(cap)!=int or cap<=0:cap=None
                        reset=windows.get(300,{}).get('resets_at')
                        if type(reset) not in (int,float):reset=None
                        sample=Request(stamp,used,cap,hit,reset)
                        total=a.get('total_token_usage')
                        identity=(total,last) if total else (stamp,last)
                        # Reverse scan: keep the earliest timestamp of a repeated usage event.
                        if previous==identity:
                            history[-1]=sample
                        elif len(history)<10:
                            history.append(sample)
                        elif quota:
                            end=0
                            break
                        else:continue
                        previous=identity
                    except (KeyError,TypeError,ValueError,AttributeError,OverflowError):pass
        cache[path]=(key,(history,quota))
        return history,quota
    except OSError:return [],None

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
        c,q=readlog(p) if p else ([],None)
        if q:
            for k,v in q[1].items():
                if k not in quotas or quotas[k][0]<q[0]:quotas[k]=(q[0],v)
        out.append((i,' '.join((title or '未命名对话').split()),t,c))
    return out,quotas

def advice(percent):
    if percent<60:return '空间充足','#087864'
    if percent<75:return '阶段结束时小结','#2860a5'
    if percent<85:return '建议整理进度','#a4620a'
    return '考虑交接后新开','#b94235'
def fmt(t):
    d=dt.datetime.fromtimestamp(t)
    return d.strftime('%H:%M' if d.date()==dt.date.today() else '%m/%d %H:%M')

if __name__=='__main__':
    if '--check' in sys.argv:
        rows,q=snapshot()
        print(len(rows),list(q),[len(c) for *_,c in rows])
        assert rows and 300 in q and 10080 in q and any(c for *_,c in rows)
        sys.exit()
    win=ctypes.windll.user32
    win.SetProcessDPIAware()
    name='Codex 会话监控'
    old=win.FindWindowW(None,name)
    if old and '--smoke' not in sys.argv:
        win.ShowWindow(old,9);win.SetForegroundWindow(old);sys.exit()
    root=tk.Tk();root.title(name)
    s=max(1,root.winfo_fpixels('1i')/96)
    def u(n):return round(n*s)
    root.geometry(f'{min(u(685),root.winfo_screenwidth()-48)}x{min(u(715),root.winfo_screenheight()-110)}')
    root.minsize(u(510),u(425))
    bg='#f1f4f7'; ink='#152b39'; sub='#506779'; green='#087864'
    root.configure(bg=bg)
    top=tk.Canvas(root,height=u(200),bg=bg,highlightthickness=0);top.pack(fill='x')
    foot=tk.Label(root,text='v1.1  ·  本地只读  ·  每 10 秒刷新  ·  点击对话查看最近 10 次请求',fg=sub,bg=bg,font=('Microsoft YaHei UI',-u(12)),pady=u(9));foot.pack(side='bottom',fill='x')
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
            y=136*j;x=20;right=bw-16
            rect(body,x,y,right-x,126,'white')
            text(body,x+14,y+21,clipped(title,right-x-147),15,ink,True)
            text(body,right-14,y+21,fmt(t),12,sub,False,'e')
            if c and c[0].cap:
                n,m=c[0].used,c[0].cap;pc=n*100/m;msg,color=advice(pc)
                bar(body,x+14,y+48,right-x-104,pc,color)
                text(body,right-14,y+50,f'{pc:.1f}%',16,color,True,'e')
                text(body,x+14,y+77,f'已用 {n:,} / {m:,}  ·  剩余 {max(0,100-pc):.1f}%',12,sub)
                text(body,right-14,y+77,msg,13,color,True,'e')
            else:text(body,x+14,y+63,'暂无上下文记录',13,sub)
            if c:
                label,color,when=cache_label(c[0],time.time())
                text(body,x+14,y+104,label,13,color,True)
                text(body,x+173,y+104,'未缓存输入  '+number(c[0].missed),13,ink,True)
                text(body,right-14,y+104,when,12,sub,False,'e')
            else:text(body,x+14,y+104,'等待首次用量采样',12,sub)
        body.configure(scrollregion=(0,0,u(bw),max(body.winfo_height(),u(136*len(rows)))))
        if not rows:text(body,20,32,'暂未读取到普通对话',14,sub)
    def detail(e):
        y=body.canvasy(e.y)/s
        j=int(y//136)
        if 0<=j<len(data[0]) and y%136<126:
            show_history(data[0][j])

    def show_history(row):
        i,title,t,history=row
        dialog=tk.Toplevel(root)
        dialog.title('对话详情 · 打开时的记录')
        dialog.transient(root)
        dialog.bind('<Escape>',lambda e:dialog.destroy())
        scrollbar=tk.Scrollbar(dialog)
        scrollbar.pack(side='right',fill='y')
        panel=tk.Canvas(dialog,width=min(u(594),root.winfo_screenwidth()-60),
                        height=min(u(635),root.winfo_screenheight()-120),
                        bg='white',highlightthickness=0,yscrollcommand=scrollbar.set)
        panel.pack(fill='both',expand=True)
        scrollbar.config(command=panel.yview)
        dialog.bind('<MouseWheel>',lambda e:panel.yview_scroll(-int(e.delta/120),'units'))
        text(panel,18,23,clipped(title,554),15,ink,True)
        text(panel,18,49,'最后活动  '+fmt(t)+'    ·    对话编号  '+i,12,sub)
        rect(panel,16,70,560,74,'#edf6f5')
        if history:
            last=history[0]
            text(panel,29,92,'上次未缓存输入  '+number(last.missed)+'      若同样的输入完全未命中  '+number(last.used),14,ink,True)
            text(panel,29,121,'这是相同输入量下的对比，无法预测下一次命中率或五小时额度消耗。',12,sub)
        else:text(panel,29,105,'暂无请求记录',14,sub)
        def values(y,items,header=False):
            for x,item in zip((18,297,425,558),items):
                text(panel,x,y,item,13,sub if header else ink,header,'w' if x==18 else 'e')
        values(169,('用量采样（最新在前）','输入量','缓存命中率','未缓存输入'),True)
        y=197
        for k,r in enumerate(history):
            if k and crossed(r,history[k-1]):
                rect(panel,16,y-12,560,24,'#fff4dc')
                text(panel,25,y,'五小时额度重置时间  '+fmt(r.reset)+'（按当时记录）',12,'#895300')
                y+=27
            if k%2==0:rect(panel,16,y-12,560,25,'#f4f7f9')
            values(y,(time.strftime('%m/%d %H:%M:%S',time.localtime(r.stamp)),number(r.used),rate(r.percent),number(r.missed)))
            y+=27
        count,missed,pct=summary(history)
        text(panel,18,y+11,f'有效记录 {count}/{len(history)}     累计未缓存 {number(missed)}     整体命中率 {rate(pct)}',14,green,True)
        for k,line in enumerate((
            '未缓存输入 = 输入量 − 缓存命中量。整体命中率按输入量加权。',
            '“—”表示缺数据或比例无法计算。缺少缓存数据的记录不参与汇总。',
            '一次提问可能包含多次请求。额度由所有对话共享，分界线仅在记录可核对时显示。',
            '上次命中率 ≥90% 为绿，≥50% 且低于 90% 为橙，低于 50% 为红。',
            '超过一小时的记录显示为灰色，仅提醒数据较旧。缓存是否仍有效要等新请求确认。')):
            text(panel,18,y+43+k*22,line,12,sub)
        panel.create_text(u(18),u(y+155),text='对话标题  '+title[:420]+('…' if len(title)>420 else ''),
                          width=u(552),font=face(12),fill=sub,anchor='nw')
        panel.configure(scrollregion=(0,0,u(594),panel.bbox('all')[3]+u(18)))
        return panel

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
    def refresh(schedule=True):
        global busy
        if not busy:
            busy=True;threading.Thread(target=fetch,daemon=True).start()
        if schedule:root.after(10000,refresh)
    body.bind('<Configure>',draw);body.bind('<Button-1>',detail)
    root.bind('<MouseWheel>',lambda e:body.yview_scroll(-int(e.delta/120),'units'))
    root.bind('<F5>',lambda e:refresh(False))
    if '--smoke' in sys.argv:
        root.attributes('-alpha',0.0)
        root.update()
        now=int(time.time())
        samples=[Request(now-k*100,140000,260000,139010 if k else None,
                         now+17650 if k<4 else now-350) for k in range(10)]
        data=([('0'*36,'测试项目'*100,now,samples) for _ in range(8)],
              {m:(now,dict(used_percent=50,resets_at=now+m*60)) for m in (300,10080)})
        for width in (510,685,900):
            root.geometry(f'{u(width)}x{u(500)}')
            root.update();draw();root.update()
            print(width,len(body.find_all()),len(top.find_all()),body.bbox('all'))
            assert len(body.find_all())>=40 and len(top.find_all())>=14
            for canvas in (body,top):
                boxes=[]
                for i in canvas.find_all():
                    a,b,c,d=canvas.bbox(i)
                    assert a>=0 and c<=canvas.winfo_width()+2
                    if canvas.type(i)=='text':
                        assert all(c<=left or a>=right or d<=t or b>=bottom for left,t,right,bottom in boxes)
                        boxes.append((a,b,c,d))
        panel=show_history(data[0][0])
        root.update()
        assert panel.bbox('all')[2]<=u(594)
        root.destroy()
    else:
        refresh();poll();root.mainloop()

