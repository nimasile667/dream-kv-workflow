"""Discover published image URLs and validate chosen material before importing a review batch."""
import argparse
from concurrent.futures import ThreadPoolExecutor
from html import unescape
from html.parser import HTMLParser
import hashlib
import io
import json
import os
from pathlib import Path
import re
import sys
import tempfile
import time
from urllib.error import HTTPError, URLError
from urllib.parse import quote, unquote, urljoin, urlsplit, urlunsplit
from urllib.request import Request, urlopen

from PIL import Image, ImageOps

USER_AGENT = 'Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 Chrome/130.0.0.0 Safari/537.36'
FIELDS = ('game', 'title', 'kind', 'group', 'source', 'image', 'note')
MEDIA = re.compile(r'\.(?:png|jpe?g|webp|avif|gif)(?:$|[?/#])', re.I)
UTF8 = 'utf-8-sig'


def absolute(base, value):
    value = unescape((value or '').strip()).replace(r'\/', '/')
    if not value or value.startswith(('#','data:', 'javascript:', 'url(data:')):
        return ''
    if any(marker in unquote(value).lower() for marker in ('x-amz-security-token','x-amz-signature','x-goog-signature','presign=')):
        return ''
    u = urlsplit(urljoin(base, value))
    if u.scheme not in ('https','http') or not u.hostname or u.username or u.password:
        return ''
    path = quote(u.path, safe="!$&'()*+,-./:;=@_%~")
    query = quote(u.query, safe="!$&'()*+,-./:;=?@_%~")
    return urlunsplit((u.scheme, u.netloc, path, query, ''))


def get(url, ref=None, limit=8*1024*1024):
    url = absolute('', url)
    if not url:
        raise ValueError('缺少有效 HTTP(S) 地址')
    headers = {'User-Agent': USER_AGENT, 'Accept-Language':'zh-CN,zh;q=0.9,en;q=0.6'}
    if ref:
        headers['Referer'] = absolute('', ref)
    for attempt in range(2):
        try:
            with urlopen(Request(url, headers=headers), timeout=14) as response:
                if int(response.headers.get('Content-Length') or 0) > limit:
                    raise ValueError('响应超过大小限制')
                data = response.read(limit+1)
                if len(data)>limit:
                    raise ValueError('响应超过大小限制')
                return data, response.geturl(), response.headers
        except HTTPError as exc:
            if attempt or exc.code not in (500, 502, 503, 504):
                raise
        except (TimeoutError, URLError):
            if attempt:
                raise
        time.sleep(0.5)


def decode(data, headers):
    charset = re.search(br'charset\s*=\s*["\']?([\w-]+)', data[:5000], re.I)
    for codec in (headers.get_content_charset(),charset[1].decode('ascii') if charset else None, 'utf-8', 'gb18030'):
        if codec:
            try:
                return data.decode(codec)
            except (LookupError, UnicodeError):
                pass
    return data.decode('utf8', errors='replace')


def urls_in_css(style):
    return (m.group(2).strip() for m in re.finditer(r'''url\(\s*(["']?)(.*?)\1\s*\)''', style, re.I))


class Page(HTMLParser):
    def __init__(self, base):
        super().__init__(convert_charrefs=True)
        self.base = base
        self.canonical = base
        self.images = {}
        self.articles = {}
        self.styles = []
        self.title = ''
        self.in_title = False
        self.anchor = ''

    def image(self, u, caption, placement, base=None):
        url=absolute(base or self.base,u)
        if url and not urlsplit(url).path.lower().endswith(('.svg','.ico','.mp4','.mov','.webm','.mp3','.m3u8')):
            self.images.setdefault(url, {'image':url,'caption':caption.strip(),'placement':placement,'source':self.canonical})

    def handle_starttag(self, tag, attrs):
        a={k:(v or '') for k,v in attrs}
        alt = a.get('alt') or a.get('title','')
        if tag=='base' and a.get('href'):
            self.base=absolute(self.base,a['href']) or self.base
        if tag=='title':
            self.in_title=True
        if tag=='a':
            u=absolute(self.base,a.get('href'))
            self.anchor=u if u and not MEDIA.search(u) else ''
            if self.anchor:
                self.articles.setdefault(u, {'url':u,'text':a.get('title','')})
            elif u and MEDIA.search(u):
                self.image(u,alt,'页面原图链接')
        if tag=='link' and 'stylesheet' in a.get('rel','').lower():
            self.styles.append(absolute(self.base,a.get('href')))
        if tag=='meta' and a.get('property',a.get('name','')).lower() in ('og:image','twitter:image','twitter:image:src'):
            self.image(a.get('content'),alt,'分享题图')
        if tag in ('img','source'):
            for key in ('data-original','data-src','relsrc','data-lazy','src'):
                if a.get(key):
                    self.image(a[key],alt,tag)
            for key in ('srcset','data-srcset'):
                options=a.get(key,'').split(',')
                if options and options[-1].strip():
                    self.image(options[-1].strip().split()[0],alt,'响应式题图')
        for u in urls_in_css(a.get('style','')):
            self.image(u,alt,'内联背景')
    def handle_endtag(self,tag):
        if tag=='title': self.in_title=False
        if tag=='a':self.anchor=''
    def handle_data(self,data):
        if self.in_title:self.title+=data
        if self.anchor and data.strip() and not self.articles[self.anchor]['text']:
            self.articles[self.anchor]['text']=data.strip()[:120]


def inspect(url, with_css):
    data, base, headers = get(url)
    doc = decode(data, headers)
    parser = Page(base)
    parser.feed(doc)
    for address in urls_in_css(doc):
        if MEDIA.search(address):parser.image(address,'','内嵌样式')
    # Some official sites put carousel and banner URLs in embedded JSON.
    script = unescape(doc.replace(r'\/','/').replace(r'\u002F','/').replace(r'\u0026','&'))
    for m in re.finditer(r'''["']((?:https?:)?//[^<>"'\\\s]+\.(?:png|jpe?g|webp|gif|avif)(?:\?[^<>"'\\\s]*)?)["']''',script,re.I):
        parser.image(m[1],'','页面数据')
    failures = []
    if with_css:
        for css in list(dict.fromkeys(k for k in parser.styles if k))[:8]:
            try:
                css_bytes, destination, css_headers=get(css,base,3*1024*1024)
                for u in urls_in_css(decode(css_bytes,css_headers)):
                    if MEDIA.search(u): parser.image(u,'','样式表背景',destination)
            except Exception as exc:
                failures.append({'url':css,'error':str(exc)})
    return {'page':base,'title':parser.title.strip(),'images':list(parser.images.values()),
            'articles':list(parser.articles.values()),'styleErrors':failures}


def atomic(path, data):
    with tempfile.NamedTemporaryFile(dir=path.parent,delete=False) as f:
        tmp=Path(f.name)
        try:
            f.write(data)
        except BaseException:
            tmp.unlink(missing_ok=True)
            raise
    try:os.replace(tmp,path)
    finally:tmp.unlink(missing_ok=True)


def json_at(path, obj):
    path.parent.mkdir(parents=True,exist_ok=True)
    atomic(path,(json.dumps(obj,ensure_ascii=False,indent=2)+'\n').encode('utf-8'))


def read(path):
    return json.loads(path.read_text(encoding=UTF8))


def download(row, page_check, out):
    for key in FIELDS:
        if not isinstance(row.get(key), str) or not row[key].strip():
            raise ValueError('缺少字段 '+key)
    for k in ('source','image'):
        if not absolute('',row[k]):
            raise ValueError('地址无效 '+k)
    if page_check[row['source']]:
        raise ValueError('来源页无法核验：'+page_check[row['source']])
    data, image_url, _=get(row['image'],row['source'],40*1024*1024)
    with Image.open(io.BytesIO(data)) as preview:
        fmt=preview.format
        preview.verify()
    with Image.open(io.BytesIO(data)) as source_image:
        if source_image.width*source_image.height>56_000_000:
            raise ValueError('图片超过5600万像素')
        im=ImageOps.exif_transpose(source_image)
        w,h=im.size
        if min(w,h)<180 or max(w,h)<540:
            raise ValueError(f'小尺寸素材 {w}×{h}')
    ext={'JPEG':'jpg','WEBP':'webp','PNG':'png','AVIF':'avif','GIF':'gif'}.get(fmt)
    if not ext:raise ValueError('不支持图片编码 '+str(fmt))
    digest=hashlib.sha256(data).hexdigest()
    target=out/'images'/(digest+'.'+ext)
    if not target.is_file() or hashlib.sha256(target.read_bytes()).hexdigest()!=digest:
        atomic(target,data)
    result={k:row[k].strip() for k in FIELDS}
    tags=row.get('tags',[])
    result.update(file=str(target.resolve()), width=w, height=h, sha256=digest, resolvedImage=image_url,
                  tags=list(dict.fromkeys(t.strip() for t in tags if isinstance(t,str) and t.strip())) if isinstance(tags,list) else [])
    return result


def fetch_batch(input_path, out):
    rows=read(input_path)
    if not isinstance(rows,list) or not all(isinstance(r,dict) for r in rows):
        raise ValueError('输入必须为候选对象数组')
    out.mkdir(parents=True,exist_ok=True);(out/'images').mkdir(exist_ok=True)
    manifest=out/'manifest.json'
    good=read(manifest) if manifest.exists() else []
    good=[r for r in good if Path(r['file']).is_file()]
    known={r['image'] for r in good}
    seen={r['sha256'] for r in good}
    pending=[r for r in rows if r.get('image') not in known]
    def check_page(u):
        try:
            dat,_,head=get(u)
            if 'html' not in head.get('Content-Type','').lower() and b'<html' not in dat[:500].lower():
                raise ValueError('响应非网页')
            return u,''
        except Exception as e:return u,str(e)
    def download_one(r):
        try:return download(r,checks,out),None
        except Exception as e:return None,{'source':r.get('source',''),'image':r.get('image',''),'error':str(e)}
    with ThreadPoolExecutor(max_workers=5) as pool:
        checks=dict(pool.map(check_page,dict.fromkeys(r.get('source','') for r in pending)))
        problems=[]
        for result,err in pool.map(download_one,pending):
            if err:
                problems.append(err)
            elif result['sha256'] not in seen:
                seen.add(result['sha256']);good.append(result)
    json_at(manifest,good);json_at(out/'fetch-issues.json',problems)
    print(json.dumps({'verified':len(good),'failed':len(problems),'manifest':str(manifest)},ensure_ascii=False))
    return int(bool(problems))


def main():
    p=argparse.ArgumentParser(description=__doc__);sub=p.add_subparsers(dest='mode',required=True)
    s=sub.add_parser('inspect',help='查看官方详情页中的来源图和下一级文章');s.add_argument('url');s.add_argument('--css',action='store_true');s.add_argument('--out',type=Path)
    s=sub.add_parser('fetch',help='下载已选素材，验证来源和图片，累积导入清单');s.add_argument('--input',required=True,type=Path);s.add_argument('--out',required=True,type=Path)
    args=p.parse_args()
    if args.mode=='fetch':return fetch_batch(args.input,args.out.resolve())
    obj=inspect(args.url,args.css)
    if args.out:
        json_at(args.out,obj)
        print(json.dumps({'page':obj['page'],'images':len(obj['images']),'articles':len(obj['articles']),'output':str(args.out)},ensure_ascii=False))
    else:print(json.dumps(obj,ensure_ascii=False,indent=2))
    return 0

if __name__=='__main__':
    if hasattr(sys.stdout,'reconfigure'):sys.stdout.reconfigure(encoding='utf-8')
    sys.exit(main())


