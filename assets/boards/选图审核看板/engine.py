"""本地选图审核。原素材只读，所有写入和清理限定在管理目录。"""
import argparse
import hashlib
import io
import json
import mimetypes
import os
import re
import sqlite3
import sys
import tempfile
import uuid
from collections import Counter
from contextlib import contextmanager
from datetime import datetime
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import urlsplit

from PIL import Image, ImageOps, ImageStat

ROOT = Path(__file__).resolve().parent
DATA = Path(os.environ.get('KV_BOARD_DATA', ROOT / '数据')).resolve()
CHOICES = ('待审核', '采用', '备选', '跳过')
APP = 'kv-review-board'
WEEKLY_PER_ORIENTATION = 50
FORMATS = {'JPEG': '.jpg', 'PNG': '.png', 'WEBP': '.webp', 'GIF': '.gif', 'AVIF': '.avif'}
FEATURE_RULES = {
    '角色时装': '皮肤|时装|穿搭|衣袍|衣袖|服装|裙摆|换装',
    '宝宝与坐骑': '萌宠|宝宝|神兽|精灵|坐骑|灵兽|伙伴|召唤灵|御灵',
    '武器道具': '武器|道具|圣剑|兵刃|装备|宝物|肩铠|神器',
    '国风': '国风|水墨|金箔|岩彩|敦煌|昆曲|汉服|书法|古风',
    '大字标题': '大字|粗字|大标题|题字|题签|书法|标题分区',
    '低细节留白': '过渡|渐变|留白|纯色|雾气|隐入|融入|低对比',
    '群像': '群像|餐桌|全家福|合影|团聚|群星|众人',
    '双人关系': '双人|相逢|情缘|对望|对视|七夕|两人',
    '近景特写': '特写|近景|回眸|侧脸|贴近镜头',
    '节庆活动': '节庆|周年|嘉年华|庆典|春节|周岁',
}

def now():
    return datetime.now().astimezone().isoformat(timespec='seconds')

@contextmanager
def db(write=False):
    conn = sqlite3.connect(DATA / '看板.sqlite3', timeout=90, isolation_level=None)
    conn.row_factory = sqlite3.Row
    conn.execute('PRAGMA foreign_keys=ON')
    conn.execute('BEGIN IMMEDIATE' if write else 'BEGIN')
    try:
        yield conn
        conn.commit()
    except BaseException:
        conn.rollback()
        raise
    finally:
        conn.close()

def init():
    DATA.mkdir(parents=True, exist_ok=True)
    with sqlite3.connect(DATA / '看板.sqlite3', timeout=90) as c:
        c.execute('PRAGMA journal_mode=WAL')
        c.executescript("""
CREATE TABLE IF NOT EXISTS batches(id TEXT PRIMARY KEY,title TEXT NOT NULL,created TEXT NOT NULL,closed INTEGER DEFAULT 0);
CREATE TABLE IF NOT EXISTS items(
 id TEXT PRIMARY KEY,batch TEXT NOT NULL REFERENCES batches(id),seq INTEGER NOT NULL,code TEXT NOT NULL,
 game TEXT NOT NULL,title TEXT NOT NULL,kind TEXT NOT NULL,source_group TEXT NOT NULL,
 source TEXT NOT NULL,image TEXT NOT NULL,image_key TEXT NOT NULL UNIQUE,note TEXT NOT NULL,tags TEXT NOT NULL,
 original_sha TEXT NOT NULL UNIQUE,dhash TEXT NOT NULL,rgb TEXT NOT NULL,width INTEGER NOT NULL,height INTEGER NOT NULL,
 path TEXT,byte_count INTEGER NOT NULL,decision TEXT NOT NULL DEFAULT '待审核',review_note TEXT NOT NULL DEFAULT '',
 outcome TEXT NOT NULL DEFAULT 'pending',finalized TEXT,updated TEXT NOT NULL,
 UNIQUE(batch,code),UNIQUE(batch,seq));
CREATE TABLE IF NOT EXISTS cleanup(path TEXT PRIMARY KEY,bytes INTEGER NOT NULL);
""")

def safe_path(relative, required_prefix=None):
    p = Path(relative)
    if p.is_absolute() or '..' in p.parts or not p.parts:
        raise ValueError('素材路径超出管理目录')
    if required_prefix is not None and p.parts[0] != required_prefix:
        raise ValueError('清理路径不在候选目录')
    cur = DATA
    for part in p.parts:
        cur = cur / part
        if cur.is_symlink() or (hasattr(cur, 'is_junction') and cur.is_junction()):
            raise ValueError('管理路径含重定向目录')
    if not cur.resolve().is_relative_to(DATA):
        raise ValueError('路径超出管理目录')
    return cur

def atomic_bytes(path, value):
    path.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp = tempfile.mkstemp(prefix='.写入-', dir=path.parent)
    try:
        with os.fdopen(fd, 'wb') as fh:
            fh.write(value)
            fh.flush()
            os.fsync(fh.fileno())
        os.replace(tmp, path)
    finally:
        Path(tmp).unlink(missing_ok=True)

def as_json(value):
    return json.dumps(value, ensure_ascii=False, indent=2)

def short(value, max_length, default=''):
    if value is None: return default
    if not isinstance(value, str) or len(value)>max_length:
        raise ValueError('文本类型或长度无效')
    return value.strip()

def url(value):
    v = short(value, 4000)
    parsed = urlsplit(v)
    if parsed.scheme not in ('http','https') or not parsed.hostname or parsed.username or parsed.password:
        raise ValueError('缺少可访问的官方网页/素材 HTTP 地址')
    return v

def make_tags(row, width, height):
    tags = row.get('tags') or []
    if isinstance(tags,str): tags=re.split('[,，、|；;]',tags)
    if not isinstance(tags,list): raise ValueError('tags 应为文本数组')
    tags=[short(i,64) for i in tags]
    content = ' '.join(str(row.get(k,'')) for k in ('title','kind','note'))
    tags.extend(tag for tag, pattern in FEATURE_RULES.items() if re.search(pattern, content))
    tags.append('横版' if width>height else '竖版' if height>width else '方版')
    return list(dict.fromkeys(t for t in tags if t))[:28]

def image_analysis(raw):
    with Image.open(io.BytesIO(raw)) as im:
        if im.format not in FORMATS: raise ValueError('未知图片格式')
        ext=FORMATS[im.format]
        if im.width*im.height > 85_000_000 or min(im.size)<100: raise ValueError('图片尺寸超出参考图范围')
        rgb=ImageOps.exif_transpose(im).convert('RGB')
        w,h=rgb.size
        thumb=rgb.resize((9,8),Image.Resampling.LANCZOS).convert('L')
        bits=sum(int(thumb.getpixel((x,y))>thumb.getpixel((x+1,y)))<<(y*8+x) for y in range(8) for x in range(8))
        avg=tuple(round(v) for v in ImageStat.Stat(rgb.resize((16,16))).mean)
    return ext,w,h,f'{bits:016x}',avg

def profile(c):
    pos,neg=Counter(),Counter();examples=[];total=Counter()
    raw=c.execute("SELECT batch,code,title,source_group,kind,game,source,tags,review_note,outcome,finalized FROM items WHERE outcome!='pending' ORDER BY finalized DESC, batch DESC,seq")
    for r in raw:
        outcome=r['outcome'];total[outcome]+=1
        if outcome not in ('accepted','rejected'):continue
        tags=json.loads(r['tags'])
        counter=pos if outcome=='accepted' else neg
        counter.update(set(tags))
        if r['review_note']:
            examples.append(dict(batch=r['batch'],code=r['code'],game=r['game'],title=r['title'],tags=tags,decision='采用' if outcome=='accepted' else '跳过',note=r['review_note']))
    features=[dict(tag=t,accepted=pos[t],rejected=neg[t]) for t in (pos.keys()|neg.keys())]
    features.sort(key=lambda f:(-f['accepted'],-f['rejected'],f['tag']))
    brief_path=ROOT/'项目已确认方向.json'
    brief=json.loads(brief_path.read_text(encoding='utf-8-sig')) if brief_path.is_file() else []
    return dict(accepted=total['accepted'],rejected=total['rejected'],neutralDiscarded=total['neutral'],features=features,examples=examples,brief=brief)

def snapshot_profile():
    with db(write=True) as c:
        data=profile(c)
        def md(s):return str(s).replace('\r',' ').replace('\n',' ').replace('|','｜')
        body=['# 选图审美档案','',f"已收录 {data['accepted']} 套，明确跳过 {data['rejected']} 套，结批清理的未决素材 {data['neutralDiscarded']} 套。",'','特征按已完成收录的真实选择累计，每图每项特征只计一次。未决和备选随结批清理时不作为负向偏好。','',
              '| 画面特征 | 采用 | 明确跳过 |','|---|---:|---:|']
        body.extend(f"| {md(f['tag'])} | {f['accepted']} | {f['rejected']} |" for f in data['features'])
        if data['examples']:
            body.extend(['','## 审核原话',''])
            body.extend(f"- {md(s['batch'])} · {md(s['code'])} · {md(s['title'])}（{s['decision']}）　{md(s['note'])}" for s in data['examples'])
        if data['brief']:
            body.extend(['', '## 项目已确认方向', ''])
            body.extend(f"- **{md(r['name'])}**　{md(r['text'])}" for r in data['brief'])
        base=safe_path('审美档案')
        atomic_bytes(base/'审美偏好.json',as_json(data).encode())
        atomic_bytes(base/'审美偏好.md',('\n'.join(body)+'\n').encode())

def cleanup_files():
    released=0
    with db(write=True) as c:
        for row in list(c.execute('SELECT * FROM cleanup')):
            path=safe_path(row['path'],'候选')
            if c.execute('SELECT 1 FROM items WHERE path=?',(row['path'],)).fetchone():
                continue
            try:
                size=path.stat().st_size if path.is_file() else 0
                path.unlink(missing_ok=True)
            except OSError:
                continue
            released+=size
            c.execute('DELETE FROM cleanup WHERE path=?',(row['path'],))
        pending=c.execute('SELECT COUNT(*) FROM cleanup').fetchone()[0]
    return dict(releasedBytes=released,cleanupPending=pending)

def orientation_counts(connection, batch):
    return connection.execute("""
        SELECT count(*) AS total, count(CASE WHEN width>height THEN 1 END) AS landscape,
               count(CASE WHEN width<height THEN 1 END) AS portrait,
               count(CASE WHEN width=height THEN 1 END) AS square
        FROM items WHERE batch=?
    """,(batch,)).fetchone()


def ingest(opts):
    bid=short(opts.batch,100)
    if not re.fullmatch(r'[\w-]{1,100}',bid) or not 1<=opts.limit<=10000:raise ValueError('批次标识或数量上限无效')
    weekly=bool(re.fullmatch(r'weekly-\d{4}-\d{2}-\d{2}',bid))
    limit=min(opts.limit,2*WEEKLY_PER_ORIENTATION) if weekly else opts.limit
    manifest=Path(opts.manifest).resolve()
    base=Path(opts.base_dir).resolve() if opts.base_dir else manifest.parent
    source=json.loads(manifest.read_text(encoding='utf-8-sig'))
    if not isinstance(source,list):raise ValueError('manifest 顶层应为数组')
    with db(write=True) as c:
        c.execute('INSERT OR IGNORE INTO batches(id,title,created) VALUES(?,?,?)',(bid,short(opts.title,200) or bid,now()))
    result={'batch':bid,'added':0,'duplicates':0,'invalid':[],
            'skippedOrientation':{'landscape':0,'portrait':0,'square':0}}
    for index,row in enumerate(source):
        try:
            with db() as c:
                if c.execute('SELECT closed FROM batches WHERE id=?',(bid,)).fetchone()[0]:
                    if weekly:break
                    raise RuntimeError('已结批，不能追加')
                if c.execute('SELECT count(*) FROM items WHERE batch=?',(bid,)).fetchone()[0]>=limit:break
            if not isinstance(row,dict):raise ValueError('无效素材行')
            group=short(row.get('group'),200); kind=short(row.get('kind'),200);game=short(row.get('game'),200);title=short(row.get('title'),300)
            note=short(row.get('note'),4000)
            if not all((game,title,kind,group,note)):raise ValueError('缺少游戏、标题、类型、分组或借鉴说明')
            sourceurl=url(row.get('source'));imgurl=url(row.get('image'))
            imagekey=imgurl.split('#')[0]
            with db() as c:
                if c.execute('SELECT 1 FROM items WHERE image_key=?',(imagekey,)).fetchone():result['duplicates']+=1;continue
            filename=row.get('file') or row.get('filename') or row.get('localFile')
            if not filename:raise ValueError('没有本地验证图片')
            f=Path(filename)
            if not f.is_absolute():
                f=(base/f).resolve()
                if not f.is_relative_to(base):raise ValueError('相对文件路径超出素材目录')
            if f.stat().st_size>96*1024*1024:raise ValueError('单图过大')
            raw=f.read_bytes(); sha=hashlib.sha256(raw).hexdigest()
            ext,w,h,dh,avg=image_analysis(raw)
            tags=make_tags(row,w,h)
            with db(write=True) as c:
                if c.execute('SELECT closed FROM batches WHERE id=?',(bid,)).fetchone()[0]:
                    if weekly:break
                    raise RuntimeError('已结批，不能追加')
                counts=orientation_counts(c,bid)
                n=counts['total']
                if n>=limit:break
                if weekly:
                    direction='square' if w==h else ('landscape' if w>h else 'portrait')
                    if direction=='square' or counts[direction]>=WEEKLY_PER_ORIENTATION:
                        result['skippedOrientation'][direction]+=1
                        continue
                near=False
                for other in c.execute('SELECT original_sha,image_key,width,height,dhash,rgb FROM items'):
                    if other['original_sha']==sha or other['image_key']==imagekey:
                        near=True;break
                    if abs((w/h)/(other['width']/other['height'])-1)>.015:continue
                    if (int(dh,16)^int(other['dhash'],16)).bit_count()>3:continue
                    if sum(abs(a-b) for a,b in zip(avg,json.loads(other['rgb'])))<28:
                        near=True;break
                if near:result['duplicates']+=1;continue
                code=f'R{n+1:02}'
                idx=uuid.uuid4().hex
                rel=f'候选/{bid}/{code}_{sha[:16]}{ext}'
                dest=safe_path(rel)
                c.execute("""INSERT INTO items(id,batch,seq,code,game,title,kind,source_group,source,image,image_key,note,tags,original_sha,dhash,rgb,width,height,path,byte_count,updated)
                VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)""",(idx,bid,n+1,code,game,title,kind,group,sourceurl,imgurl,imagekey,note,as_json(tags),sha,dh,as_json(avg),w,h,rel,len(raw),now()))
                atomic_bytes(dest,raw)
            result['added']+=1
        except (OSError,ValueError,TypeError,Image.DecompressionBombError) as e:
            result['invalid'].append(dict(row=index+1,message=str(e)))
    with db() as c:result['total']=c.execute('SELECT count(*) FROM items WHERE batch=?',(bid,)).fetchone()[0]
    return result


def one(c,query,args):
    r=c.execute(query,args).fetchone()
    if r is None:raise ValueError('找不到指定批次或素材')
    return r

def review_token(c,batch):
    digest=hashlib.sha256()
    rows=c.execute('SELECT id,decision,review_note,outcome FROM items WHERE batch=? ORDER BY seq',(batch,))
    for row in rows:
        digest.update(json.dumps(list(row),ensure_ascii=False).encode())
    return digest.hexdigest()

def state():
    with db() as c:
        batches=[dict(r) for r in c.execute("""SELECT b.id,b.title,b.created,b.closed,count(i.id) total,
               coalesce(sum(i.outcome='accepted'),0) archived,coalesce(sum(i.outcome IN ('neutral','rejected')),0) discarded
               FROM batches b LEFT JOIN items i ON b.id=i.batch GROUP BY b.id ORDER BY b.created DESC,b.id DESC""")]
        for batch in batches:
            batch['reviewToken']=review_token(c,batch['id'])
        items=[]
        for r in c.execute('SELECT * FROM items ORDER BY batch DESC,seq'):
            status=r['outcome']
            items.append(dict(id=r['id'],batch=r['batch'],code=r['code'],game=r['game'],title=r['title'],kind=r['kind'],
               group=r['source_group'],source=r['source'],image=r['image'],tags=json.loads(r['tags']),note=r['note'],
               width=r['width'],height=r['height'],decision=r['decision'],reviewNote=r['review_note'],
               asset='/media/'+r['id'] if r['path'] else None,thumbnail='/thumb/'+r['id'] if r['path'] else None,
               archived=status=='accepted',discarded=status in ('neutral','rejected'),implicitDiscard=status=='neutral',
               outcome=status,updated=r['updated']))
        pref=profile(c)
    registry=ROOT/'sources.json'
    return dict(batches=batches,items=items,preferences=pref,sources=json.loads(registry.read_text(encoding='utf-8-sig')) if registry.is_file() else [])

def record_review(c, item, body):
    choice=short(body.get('decision',item['decision']),10)
    note=short(body.get('reviewNote',item['review_note']),4000)
    if choice not in CHOICES:raise ValueError('审核状态无效')
    if item['decision']==choice and item['review_note']==note:return False
    if item['outcome']!='pending':raise ValueError('已收录或已清理的审核结果不可修改')
    c.execute('UPDATE items SET decision=?,review_note=?,updated=? WHERE id=?',(choice,note,now(),item['id']))
    return True

def review(body):
    with db(write=True) as c:
        item=one(c,'SELECT * FROM items WHERE id=?',(body.get('id'),))
        record_review(c,item,body)
    return dict(ok=True)

def import_reviews(body):
    bid=short(body.get('batch'),100);rows=body.get('rows')
    if not isinstance(rows,list) or len(rows)>10000:raise ValueError('导入行数无效')
    changed=unchanged=0;locked=[];unknown=[]
    with db(write=True) as c:
        one(c,'SELECT id FROM batches WHERE id=?',(bid,))
        for row in rows:
            if not isinstance(row,dict):raise ValueError('审核记录格式无效')
            code=short(row.get('code',row.get('编号')),15).upper()
            item=c.execute('SELECT * FROM items WHERE batch=? AND code=?',(bid,code)).fetchone()
            if item is None:unknown.append(code);continue
            if item['outcome']!='pending':locked.append(code);continue
            decision=row.get('decision',row.get('审核状态','待审核'))
            note=row.get('reviewNote',row.get('备注',''))
            # 旧文件的空白行不清除已在新看板完成的决定。
            if decision=='待审核' and not note:unchanged+=1;continue
            if record_review(c,item,{'decision':decision,'reviewNote':note}):changed+=1
            else:unchanged+=1
    return dict(ok=True,changed=changed,imported=changed,unchanged=unchanged,unknown=unknown,locked=locked)

def archive_name(row):
    title=re.sub(r'[<>:"/\\|?*\x00-\x1f]','-',row['title'])[:55].strip('. ')
    ext=Path(row['path']).suffix
    rel=f"已收录/{row['batch']}/{row['code']}_{title}_{row['original_sha'][:12]}{ext}"
    return rel

def remove_provisional(c):
    # 进程若在归档回读后、SQL 提交前退出，只移除仍有完整候选副本的未提交归档文件。
    for row in c.execute("SELECT * FROM items WHERE outcome='pending' AND path IS NOT NULL"):
        staged=safe_path(archive_name(row))
        if not staged.is_file():continue
        original=safe_path(row['path'],'候选')
        if original.is_file() and hashlib.sha256(original.read_bytes()).hexdigest()==row['original_sha'] and hashlib.sha256(staged.read_bytes()).hexdigest()==row['original_sha']:
            staged.unlink()

def archive_record(row):
    raw=safe_path(row['path'],'候选').read_bytes()
    if hashlib.sha256(raw).hexdigest()!=row['original_sha']:raise ValueError(row['code']+' 候选文件校验失败，请检查备份')
    rel=archive_name(row)
    dest=safe_path(rel)
    if not dest.exists() or hashlib.sha256(dest.read_bytes()).hexdigest()!=row['original_sha']:
        atomic_bytes(dest,raw)
    if hashlib.sha256(dest.read_bytes()).hexdigest()!=row['original_sha']:raise OSError('归档回读失败')
    return rel

def finalize(body):
    bid=short(body.get('batch'),100);close=body.get('closeUnselected',False)
    if type(close) is not bool:raise ValueError('结批参数无效')
    counts=dict(archived=0,discarded=0,neutral=0)
    with db(write=True) as c:
        batch=one(c,'SELECT id,closed FROM batches WHERE id=?',(bid,))
        remove_provisional(c)
        if close and not batch['closed'] and 'reviewToken' in body and body['reviewToken']!=review_token(c,bid):
            raise ValueError('批次在确认后已更新，请刷新看板、核对数量后再结束整批')
        rows=list(c.execute("SELECT * FROM items WHERE batch=? AND outcome='pending' ORDER BY (decision='采用') DESC,seq",(bid,)))
        for row in rows:
            if row['decision']=='采用':
                outcome='accepted';rel=archive_record(row);counts['archived']+=1
            elif row['decision']=='跳过' or close:
                outcome='rejected' if row['decision']=='跳过' else 'neutral'
                counts['discarded']+=1;counts['neutral']+=int(outcome=='neutral');rel=None
            else:continue
            c.execute('INSERT OR IGNORE INTO cleanup(path,bytes) VALUES(?,?)',(row['path'],row['byte_count']))
            c.execute('UPDATE items SET path=?,outcome=?,finalized=?,updated=? WHERE id=?',(rel,outcome,now(),now(),row['id']))
        if close:c.execute('UPDATE batches SET closed=1 WHERE id=?',(bid,))
    # 先落盘偏好文件，再清候选；中断后可重试或由服务启动时补处理。
    snapshot_profile()
    return dict(ok=True,**counts,**cleanup_files())

class Handler(BaseHTTPRequestHandler):
    server_version='KVBoard/1'
    def log_message(self, fmt, *args):
        pass
    def send_bytes(self,data,content_type,status=200,cache=False):
        self.send_response(status)
        self.send_header('Content-Type',content_type)
        self.send_header('Content-Length',str(len(data)))
        self.send_header('X-Content-Type-Options','nosniff')
        self.send_header('Cache-Control','private, max-age=300' if cache else 'no-store')
        self.end_headers()
        self.wfile.write(data)
    def json_response(self,obj,status=200):
        self.send_bytes(json.dumps(obj,ensure_ascii=False).encode(),'application/json; charset=utf-8',status)
    def local(self):
        expect=self.server.server_port
        return self.headers.get('Host','').lower() in (f'localhost:{expect}',f'127.0.0.1:{expect}')
    def do_GET(self):
        if not self.local():self.send_error(403);return
        route=urlsplit(self.path).path
        try:
            if route in ('/','/index.html'):
                self.send_bytes((ROOT/'index.html').read_bytes(),'text/html; charset=utf-8')
            elif route=='/api/health':
                self.json_response(dict(ok=True,app=APP,version=1,project=str(ROOT.parent)))
            elif route=='/api/state':
                self.json_response(state())
            elif route.startswith('/media/') or route.startswith('/thumb/'):
                parts=route.split('/')
                if len(parts)!=3 or not re.fullmatch('[a-f0-9]{32}',parts[2]):self.send_error(404);return
                with db() as c:
                    r=c.execute('SELECT path FROM items WHERE id=?',(parts[2],)).fetchone()
                    if not r or not r[0]:self.send_error(404);return
                    path=safe_path(r[0]);data=path.read_bytes()
                if parts[1]=='thumb':
                    with Image.open(io.BytesIO(data)) as im:
                        rgb=ImageOps.exif_transpose(im).convert('RGBA')
                        rgb.thumbnail((540,430),Image.Resampling.LANCZOS)
                        canvas=Image.new('RGB',rgb.size,'#f7f6f0');canvas.paste(rgb,mask=rgb.getchannel('A'))
                        buff=io.BytesIO();canvas.save(buff,'JPEG',quality=83);data=buff.getvalue()
                    mime='image/jpeg'
                else:mime=mimetypes.guess_type(str(path))[0] or 'application/octet-stream'
                self.send_bytes(data,mime,cache=False)
            else:self.send_error(404)
        except (BrokenPipeError,ConnectionResetError,ConnectionAbortedError):return
        except FileNotFoundError:self.json_response({'error':'文件暂不可用'},404)
        except Exception as e:self.json_response({'error':str(e)},500)
    def do_POST(self):
        host=self.headers.get('Host','')
        if not self.local() or self.headers.get('Origin','http://'+host)!='http://'+host:
            self.json_response({'error':'请求来源无效'},403);return
        if self.headers.get_content_type()!='application/json':
            self.json_response({'error':'要求 JSON 请求'},415);return
        route=urlsplit(self.path).path
        actions={'/api/review':review,'/api/import-reviews':import_reviews,'/api/finalize':finalize}
        if route not in actions:self.send_error(404);return
        try:
            n=int(self.headers.get('Content-Length',0))
            if n<=0 or n>5_000_000:raise ValueError('无效请求大小')
            payload=json.loads(self.rfile.read(n))
            if not isinstance(payload,dict):raise ValueError('请求数据无效')
            if route=='/api/finalize' and payload.get('closeUnselected') and not payload.get('reviewToken'):
                raise ValueError('请刷新看板并重新确认整批清理')
            self.json_response(actions[route](payload))
        except (ValueError,TypeError,KeyError) as e:self.json_response({'error':str(e)},400)
        except (BrokenPipeError,ConnectionResetError,ConnectionAbortedError):return
        except Exception as e:self.json_response({'error':str(e)},500)

def main():
    p=argparse.ArgumentParser(description=__doc__)
    sub=p.add_subparsers(dest='command',required=True)
    sub.add_parser('state')
    sub.add_parser('preferences')
    server=sub.add_parser('serve');server.add_argument('--port',type=int,default=48670)
    imp=sub.add_parser('ingest')
    for name in ('batch','title','manifest'):imp.add_argument('--'+name,required=True)
    imp.add_argument('--base-dir');imp.add_argument('--limit',type=int,default=100)
    opts=p.parse_args()
    init()
    if opts.command=='serve':
        with db(write=True) as c:
            remove_provisional(c)
        snapshot_profile();cleanup_files()
        server=ThreadingHTTPServer(('127.0.0.1',opts.port),Handler)
        server.serve_forever()
    elif opts.command=='ingest':
        print(as_json(ingest(opts)))
        if not safe_path('审美档案/审美偏好.json').is_file():snapshot_profile()
    elif opts.command=='preferences':
        with db() as c:print(as_json(profile(c)))
    else:print(as_json(state()))

if __name__=='__main__':
    main()

