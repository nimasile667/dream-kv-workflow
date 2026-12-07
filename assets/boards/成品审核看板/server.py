"""Loopback service for the local KV review board."""
from pathlib import Path
from http.server import BaseHTTPRequestHandler,ThreadingHTTPServer
from urllib.parse import quote,unquote,urlsplit
from html import escape
import argparse,hashlib,json,logging,mimetypes,os,time
from PIL import Image,ImageOps
from review import Review,Conflict,dump

APP='dream-kv-delivery-review'
HERE=Path(__file__).resolve().parent
ROOT=HERE.parent
PORT=48671

def knowledge(service):
    from kbstore import PAGE,VAULT
    article=(Path(service.kb) if service.kb else VAULT)/PAGE
    links=('<p><a href="/knowledge/markdown">查看完整偏好档案原文</a>　'
           +'<a href="obsidian://open?path='+quote(str(article),safe='')+'">在 Obsidian 打开</a></p>') if article.is_file() else ''
    data=service.state()['learning']
    def li(text):return '<li>'+escape(text)+'</li>'
    taglist=''.join(li(t['name']+' · '+str(t['count'])+' 次通过') for t in data['tags'])
    notes=''.join(li(('退回' if n['choice']=='rejected' else '通过')+' · '+n['title']+'　'+n['note']) for n in data['notes'])
    return ('<!doctype html><html lang="zh-CN"><meta charset="utf-8"><meta name="viewport" content="width=device-width, initial-scale=1"><title>审核知识库</title><style>body{font:16px/1.7 "Microsoft YaHei",sans-serif;background:#f4f4ef;color:#18382f;max-width:820px;padding:5vw;margin:auto}a{color:#165d50}li{margin:.5em 0}small{color:#50665c}h2{margin-top:2em}</style>'
        +'<a href="/">← 返回成品看板</a><h1>审核知识库</h1><p>已确认通过 '+str(data['approved'])+' 套，退回 '+str(data['rejected'])+' 套。</p>'
        +links+'<h2>通过稿的常见标签</h2>'+('<ul>'+taglist+'</ul>' if taglist else '<p>确认首批通过稿后显示。</p>')
        +'<h2>审核意见原文</h2>'+('<ol>'+notes+'</ol>' if notes else '<p>确认审核时填写的备注会出现在这里。</p>')+'</html>')
class Handler(BaseHTTPRequestHandler):
    server_version='KVReview/1'
    def log_message(self,fmt,*args):pass
    def send(self,code,data,type='application/json; charset=utf-8',cache='no-store'):
        if isinstance(data,dict):data=dump(data)
        if isinstance(data,str):data=data.encode('utf8')
        self.send_response(code);self.send_header('Content-Type',type);self.send_header('Cache-Control',cache)
        self.send_header('X-Content-Type-Options','nosniff');self.send_header('Referrer-Policy','no-referrer')
        self.send_header('Content-Length',str(len(data)));self.end_headers();self.wfile.write(data)
    def route(self,post=False):
        origin='http://127.0.0.1:'+str(self.server.server_address[1])
        host=self.headers.get('Host','')
        if host!=origin[7:] and host!='localhost:'+str(self.server.server_address[1]):
            return self.send(403,{'message':'仅允许本机地址。'})
        name=unquote(urlsplit(self.path).path)
        svc=self.server.review
        if post:
            if self.headers.get('X-Review-Client')!='local' or self.headers.get('Origin') not in (None,'http://'+host):
                return self.send(403,{'message':'请从本机审核页提交。'})
            length=int(self.headers.get('Content-Length','0'))
            max_length=1048576 if name=='/api/drafts' else 65536
            if not 0<length<=max_length:return self.send(400,{'message':'请求大小不符。'})
            data=json.loads(self.rfile.read(length))
            if not isinstance(data,dict):raise ValueError('无效请求。')
            if name=='/api/draft':
                return self.send(200,svc.draft(data['id'],data['choice'],data.get('note',''),data['revision']))
            if name=='/api/drafts':
                return self.send(200,svc.drafts(data['edits'],data['revision']))
            if name=='/api/confirm':return self.send(200,svc.confirm(data['revision']))
        elif name=='/api/health':return self.send(200,{'app':APP,'ok':True,'project':str(svc.root)})
        elif name=='/api/state':return self.send(200,svc.state())
        elif name in ('/batch-select.js','/batch-columns.js'):
            return self.send(200,(HERE/name[1:]).read_bytes(),'text/javascript; charset=utf-8')
        elif name=='/knowledge':return self.send(200,knowledge(svc),'text/html; charset=utf-8')
        elif name=='/knowledge/markdown':
            from kbstore import PAGE,VAULT
            article=(Path(svc.kb) if svc.kb else VAULT)/PAGE
            return self.send(200,article.read_bytes(),'text/plain; charset=utf-8')
        elif name=='/references':
            self.send_response(302)
            self.send_header('Location',f'http://127.0.0.1:{self.server.reference_port}/')
            self.end_headers()
            return
        elif name in ('/','/index.html'):
            if time.monotonic()-self.server.last_scan>30:
                with self.server.review.lock:
                    if time.monotonic()-self.server.last_scan>30:
                        from inventory import scan
                        svc.sync(scan(svc.root));self.server.last_scan=time.monotonic()
            return self.send(200,(HERE/'index.html').read_bytes(),'text/html; charset=utf-8')
        elif name.startswith(('/thumb/','/image/')):
            key=name.split('/',2)[2]
            if name.startswith('/thumb/'):
                with svc.lock:
                    src=svc.image(key)
                    filename=hashlib.sha256(key.encode()).hexdigest()+'.jpg'
                    path=svc.data/'缩略图'/filename;path.parent.mkdir(exist_ok=True)
                    if not path.exists() or path.stat().st_mtime_ns<src.stat().st_mtime_ns:
                        with Image.open(src) as im:thumb=ImageOps.contain(im.convert('RGB'),(560,560),Image.Resampling.LANCZOS)
                        tmp=path.with_suffix('.pending');thumb.save(tmp,'JPEG',quality=85);os.replace(tmp,path)
                    blob=path.read_bytes()
                return self.send(200,blob,'image/jpeg','private, max-age=0, must-revalidate')
            path=svc.image(key)
            return self.send(200,path.read_bytes(),mimetypes.guess_type(path.name)[0] or 'application/octet-stream')
        return self.send(404,{'message':'未找到该页面。'})
    def handle_request(self,post=False):
        try:self.route(post)
        except (BrokenPipeError,ConnectionResetError,ConnectionAbortedError):pass
        except Exception as e:
            logging.exception('Review request %s',self.path)
            status=409 if isinstance(e,Conflict) else 404 if isinstance(e,FileNotFoundError) else 400 if isinstance(e,(ValueError,KeyError,TypeError)) else 500
            self.send(status,{'message':str(e) or '操作未完成，请重试。'})
    def do_GET(self):self.handle_request()
    def do_POST(self):self.handle_request(True)
def run(project=ROOT, port=PORT, reference_port=48670):
    from inventory import scan
    project = Path(project).resolve()
    with ThreadingHTTPServer(('127.0.0.1', port), Handler) as server:
        svc = Review(project, project/'成品审核看板'/'数据')
        logging.basicConfig(filename=svc.data/'服务.log', encoding='utf8', level=logging.WARNING)
        server.review = svc
        server.reference_port = reference_port
        svc.sync(scan(project))
        server.last_scan = time.monotonic()
        try:
            svc.confirm(resume=True)
        except Exception:
            logging.exception('上次确认尚未完成，请从审核页重试')
        print(f'http://127.0.0.1:{server.server_address[1]}/', flush=True)
        server.serve_forever()

if __name__=='__main__':
    parser = argparse.ArgumentParser(description='启动本地 KV 成品审核看板')
    parser.add_argument('--project', type=Path, default=ROOT, help='含交付批次的项目根目录')
    parser.add_argument('--port', type=int, default=PORT, help='成品审核端口，默认 48671')
    parser.add_argument('--reference-port', type=int, default=48670, help='竞品选图服务端口，默认 48670')
    args = parser.parse_args()
    run(args.project, args.port, args.reference_port)
