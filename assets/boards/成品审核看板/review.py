"""Review decisions, knowledge intake and recoverable local delivery cleanup."""
from collections import Counter
from contextlib import contextmanager
from datetime import datetime
import hashlib
import json
from pathlib import Path, PurePosixPath
import sqlite3
import stat
from threading import RLock

def dump(value):
    return json.dumps(value,ensure_ascii=False,separators=(',',':'))

def digest(path):
    with path.open('rb') as f:
        return hashlib.file_digest(f,'sha256').hexdigest()

def safe(root,rel):
    q=PurePosixPath(rel)
    if not q.parts or q.is_absolute() or '..' in q.parts or '\\' in rel or ':' in rel:
        raise ValueError('无效的项目相对路径')
    p=root.joinpath(*q.parts)
    for node in [p,*p.parents]:
        if node==root:break
        if node.exists() and getattr(node.lstat(),'st_file_attributes',0)&getattr(stat,'FILE_ATTRIBUTE_REPARSE_POINT',0x400):
            raise ValueError('文件路径指向项目以外或经过链接：'+rel)
    if p.resolve()!=p.absolute() or not p.resolve().is_relative_to(root):
        raise ValueError('素材路径已变化：'+rel)
    return p

def stamp():
    return datetime.now().astimezone().isoformat(timespec='seconds')

class Conflict(ValueError):
    pass

class Review:
    def __init__(self,root,data,kb=None):
        self.root=Path(root).resolve(); self.data=Path(data).resolve(); self.kb=Path(kb).resolve() if kb is not None else self.root/'知识库'
        self.data.mkdir(parents=True,exist_ok=True)
        self.lock=RLock()
        with self.db() as c:
            c.executescript("""
            CREATE TABLE IF NOT EXISTS meta(rev INTEGER NOT NULL);
            INSERT INTO meta SELECT 0 WHERE NOT EXISTS(SELECT 1 FROM meta);
            CREATE TABLE IF NOT EXISTS items(id TEXT PRIMARY KEY, item TEXT NOT NULL,
                status TEXT NOT NULL DEFAULT 'pending', choice TEXT NOT NULL DEFAULT '',
                note TEXT NOT NULL DEFAULT '', snapshot TEXT NOT NULL DEFAULT '{}',
                hashes TEXT NOT NULL DEFAULT '{}', accepted_at TEXT NOT NULL DEFAULT '');
            """)
    @contextmanager
    def db(self):
        c=sqlite3.connect(self.data/'审核记录.sqlite3',timeout=45);c.row_factory=sqlite3.Row
        try:
            with c:yield c
        finally:c.close()
    def sync(self,rows):
        with self.lock,self.db() as c:
            changed=False
            for r in rows:
                assert r['preview'] in r['files'] and r['files']
                for f in r['files']:
                    if PurePosixPath(f).is_absolute() or '..' in PurePosixPath(f).parts:raise ValueError(f)
                old=c.execute('SELECT status,choice,item FROM items WHERE id=?',(r['id'],)).fetchone()
                val=dump(r)
                if old is None:
                    c.execute('INSERT INTO items(id,item) VALUES (?,?)',(r['id'],val));changed=True
                elif old['status']=='pending' and not old['choice'] and old['item']!=val:
                    c.execute('UPDATE items SET item=? WHERE id=?',(val,r['id']));changed=True
            if changed:c.execute('UPDATE meta SET rev=rev+1')
    def snapshot(self,r):
        s={}
        for rel in r['files']:
            p=safe(self.root,rel);v=p.stat()
            if not p.is_file():raise ValueError('未找到交付文件：'+rel)
            s[rel]=[v.st_size,v.st_mtime_ns]
        return s
    def state(self):
        with self.db() as c:
            c.execute('BEGIN')
            rows=c.execute('SELECT item,status,choice,note,accepted_at FROM items ORDER BY rowid').fetchall()
            rev=c.execute('SELECT rev FROM meta').fetchone()[0]
        items=[];tags=Counter();notes=[];counts=Counter()
        for r in rows:
            obj=json.loads(r['item'])
            obj.pop('files',None);obj.pop('preview',None)
            obj.update(status=r['status'],choice=r['choice'],note=r['note'])
            items.append(obj)
            if r['status'] in ('approved','rejected'):
                counts[r['status']]+=1
                if r['status']=='approved':tags.update(set(obj.get('tags',[])))
                if r['note']:notes.append(dict(title=obj['title'],note=r['note'],choice=r['status'],stamp=r['accepted_at']))
        return dict(items=items,revision=rev,learning=dict(approved=counts['approved'],rejected=counts['rejected'],notes=sorted(notes,key=lambda n:n['stamp'],reverse=True),tags=[dict(name=k,count=v) for k,v in tags.most_common(20)]))
    def image(self,id):
        with self.db() as c:r=c.execute('SELECT item,status FROM items WHERE id=?',(id,)).fetchone()
        if not r or r['status']=='rejected':raise FileNotFoundError('无可用图片')
        p=safe(self.root,json.loads(r['item'])['preview'])
        return p
    def draft(self,id,choice,note,revision):
        return self.drafts([dict(id=id,choice=choice,note=note)],revision)
    def drafts(self,edits,revision):
        if not isinstance(edits,list) or not 1<=len(edits)<=64:
            raise ValueError('本次草稿数量须在 1 至 64 件之间。')
        with self.lock,self.db() as c:
            rev=c.execute('SELECT rev FROM meta').fetchone()[0]
            if revision!=rev:raise Conflict('另一窗口已修改本轮，请刷新后再试。')
            seen=set()
            for edit in edits:
                id,choice,note=edit['id'],edit['choice'],edit['note']
                if not isinstance(id,str) or id in seen:
                    raise ValueError('作品编号无效或重复。')
                if choice not in ('','approved','rejected') or not isinstance(note,str) or len(note)>3000:
                    raise ValueError('请选择有效状态，备注最多3000字。')
                seen.add(id)
                r=c.execute('SELECT item,status FROM items WHERE id=?',(id,)).fetchone()
                if not r or r['status']!='pending':raise Conflict('该素材已确认，请刷新。')
                snap=self.snapshot(json.loads(r['item'])) if choice else {}
                c.execute('UPDATE items SET choice=?,note=?,snapshot=? WHERE id=?',(choice,note.strip(),dump(snap),id))
            c.execute('UPDATE meta SET rev=rev+1')
        return dict(ok=True,revision=rev+1)
    def confirm(self,revision=None,resume=False):
        import kbstore
        with self.lock:
            with self.db() as c:
                rev=c.execute('SELECT rev FROM meta').fetchone()[0]
                if not resume and revision!=rev:raise Conflict('本轮选择有更新，请核对数量后重新确认。')
                working=c.execute("SELECT * FROM items WHERE status='processing'").fetchall()
                if not working and not resume:
                    selected=c.execute("SELECT * FROM items WHERE status='pending' AND choice<>''").fetchall()
                    items_by_path=Counter()
                    for rec in c.execute("SELECT item FROM items WHERE status<>'rejected'"):
                        items_by_path.update(set(json.loads(rec['item'])['files']))
                    batch_time=stamp()
                    for row in selected:
                        r=json.loads(row['item'])
                        if self.snapshot(r)!=json.loads(row['snapshot']):
                            raise Conflict(r['title']+' 的文件在勾选后有变化，请重新勾选后确认。')
                        hashes={}
                        for rel in r['files']:
                            if row['choice']=='rejected' and items_by_path[rel]>1:continue
                            hashes[rel]=digest(safe(self.root,rel))
                        c.execute("UPDATE items SET status='processing',hashes=?,accepted_at=? WHERE id=?",(dump(hashes),batch_time,r['id']))
                    if selected:c.execute('UPDATE meta SET rev=rev+1')
                    working=c.execute("SELECT * FROM items WHERE status='processing'").fetchall()
            if not working:return dict(ok=True,approved=0,rejected=0)
            cleanup={};counts=Counter()
            for row in working:
                r=json.loads(row['item']);choice=row['choice'];counts[choice]+=1
                hashes=json.loads(row['hashes'])
                pairs=[(safe(self.root,rel),h) for rel,h in hashes.items()]
                if choice=='rejected':
                    for p,h in pairs:
                        if p.exists() and digest(p)!=h:raise Conflict('文件自确认后已改变，已保留：'+p.name)
                    cleanup.update(hashes)
                kbstore.archive(self.root,r,pairs,choice,row['note'],row['accepted_at'],kb=self.kb)
            with self.db() as c:
                history=[dict(json.loads(v['item']),choice=v['choice'],note=v['note'],stamp=v['accepted_at'])
                         for v in c.execute("SELECT * FROM items WHERE status IN ('approved','rejected','processing') ORDER BY accepted_at,id")]
            kbstore.rebuild(self.root,history,kb=self.kb)
            for rel,h in cleanup.items():
                p=safe(self.root,rel)
                if p.exists():
                    if digest(p)!=h:raise Conflict('交付文件已改变，已保留：'+rel)
                    p.unlink()
            for row in working:
                if row['choice']=='rejected':
                    (self.data/'缩略图'/(hashlib.sha256(row['id'].encode()).hexdigest()+'.jpg')).unlink(missing_ok=True)
            with self.db() as c:
                c.execute("UPDATE items SET status=choice WHERE status='processing'")
                c.execute('UPDATE meta SET rev=rev+1')
            return dict(ok=True,approved=counts['approved'],rejected=counts['rejected'])

