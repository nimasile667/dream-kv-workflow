"""Publish confirmed KV decisions and keep their project-scoped feedback in the Vault."""
from __future__ import annotations

import hashlib
import json
import os
from collections import Counter, defaultdict
from functools import lru_cache
from pathlib import Path
import re
import shutil
import tempfile
from threading import RLock

VAULT = Path(__file__).resolve().parent.parent / "知识库"
NAME = "游戏KV"
DOMAIN = "项目KV"
PROJECT = Path("wiki/01-项目") / DOMAIN
PAGE = PROJECT / (NAME + "-成品审核与审美偏好.md")
ASSETS = Path("wiki/02-资产") / DOMAIN
RAW = Path("raw/01-项目") / DOMAIN / NAME
KIT = ASSETS / "制作包" / NAME
PICTURES = {".png", ".webp", ".jpg", ".jpeg", ".tif", ".tiff", ".gif", ".bmp"}
LABEL = {"approved": "通过", "rejected": "不通过"}
LOCK = RLock()


def _sha(path):
    with path.open("rb") as f:
        h = hashlib.sha256()
        for b in iter(lambda: f.read(1024 * 1024), b""):
            h.update(b)
        return h.hexdigest()


def _key(id):
    value = str(id)
    slug = re.sub(r"[^a-zA-Z0-9_-]", "_", value)[:56]
    return (slug or "KV") + "-" + hashlib.sha256(value.encode()).hexdigest()[:12]


def _file(vault, rel):
    path = vault / rel
    if not path.resolve().is_relative_to(vault):
        raise ValueError("知识库收录路径越界")
    path.parent.mkdir(parents=True, exist_ok=True)
    return path


def _publish(tmp, out, digest, immutable):
    if _sha(tmp) != digest:
        raise ValueError("文件复制校验失败：" + out.name)
    if immutable:
        try:
            os.link(tmp, out)
        except FileExistsError:
            if _sha(out) != digest:
                raise ValueError("知识库已有同名不同内容的文件：" + str(out))
    else:
        os.replace(tmp, out)


def _put(path, data, *, immutable=True):
    digest = hashlib.sha256(data).hexdigest()
    if path.is_file() and _sha(path) == digest:
        return
    with tempfile.NamedTemporaryFile(dir=path.parent, delete=False) as f:
        tmp = Path(f.name)
        try:
            f.write(data)
            f.flush()
            os.fsync(f.fileno())
        except BaseException:
            f.close()
            tmp.unlink(missing_ok=True)
            raise
    try:
        _publish(tmp, path, digest, immutable)
    finally:
        tmp.unlink(missing_ok=True)


def _json(obj):
    return (json.dumps(obj, ensure_ascii=False, indent=2) + "\n").encode()


@lru_cache(maxsize=4)
def _historical_sizes(vault):
    lookup = defaultdict(list)
    for domain in [vault/ASSETS, vault/"raw"/"02-资产"/DOMAIN]:
        if not domain.is_dir():
            continue
        for p in domain.rglob("*"):
            if p.suffix.lower() in PICTURES and p.is_file() and p.resolve().is_relative_to(domain.resolve()):
                lookup[p.stat().st_size].append(p)
    return lookup


def _asset(vault, path, digest, key):
    is_pic = path.suffix.lower() in PICTURES
    destrel = (ASSETS/"图片" if is_pic else KIT/"源文件"/key)
    target = _file(vault, destrel / ("KV_" + digest + path.suffix.lower()))
    if target.exists():
        if _sha(target) != digest:
            raise ValueError("已有入库文件校验失败：" + str(target))
        return target
    if is_pic:
        for existing in _historical_sizes(vault).get(path.stat().st_size, []):
            if existing.is_file() and _sha(existing) == digest:
                return existing
    with tempfile.NamedTemporaryFile(dir=target.parent, delete=False) as tmpfile:
        tmp = Path(tmpfile.name)
    try:
        shutil.copyfile(path, tmp)
        _publish(tmp, target, digest, True)
    finally:
        tmp.unlink(missing_ok=True)
    return target


def _visual_tags(preview):
    try:
        from PIL import Image, ImageStat
    except ImportError:
        return []
    if not preview.is_file():
        return []
    try:
        with Image.open(preview) as art:
            art.thumbnail((160, 160))
            rgb = art.convert("RGB")
            light = rgb.convert("L")
            mean = ImageStat.Stat(light).mean[0]
            contrast = ImageStat.Stat(light).stddev[0]
            saturation = ImageStat.Stat(rgb.convert("HSV").getchannel("S")).mean[0]
            tags = ["偏亮画面" if mean >= 165 else "偏暗画面" if mean <= 90 else "中等明度"]
            tags.append("高饱和用色" if saturation >= 140 else "柔和用色" if saturation <= 74 else "中等饱和度")
            if contrast >= 65:
                tags.append("强明暗对比")
            return tags
    except (OSError, ValueError):
        return []


def _md(text):
    text = str(text)
    for char in "\\[]<>|*_!#":
        text = text.replace(char, "\\" + char)
    return text.replace("\r", "").replace("\n", " / ")


def _link(rel, name):
    return "[[" + Path(rel).as_posix() + "|" + name + "]]"


def _receipt(id):
    return KIT/"审核记录"/(_key(id)+".md")


def archive(root: Path, item: dict, files: list[tuple[Path, str]],
            choice: str, note: str, stamp: str, kb: Path | None = None) -> Path:
    vault = (Path(kb) if kb is not None else VAULT).resolve()
    root = Path(root).resolve()
    ident = str(item["id"])
    key = _key(ident)
    receipt = _file(vault, _receipt(ident))
    manifest = receipt.with_suffix(".json")
    listed = []
    for path, digest in files:
        path = Path(path).resolve()
        if not path.is_relative_to(root) or not re.fullmatch(r"[a-f0-9]{64}", digest):
            raise ValueError("无效的交付文件路径或校验值")
        listed.append((path.relative_to(root).as_posix(), digest))
    listed.sort()
    if choice not in LABEL:
        raise ValueError("仅能收录已确认的选择")
    core = {"id": ident, "batch": item["batch"], "title": item["title"], "choice": choice,
            "note": note, "stamp": stamp, "sources": [{"path": p, "sha256": h} for p,h in listed]}
    with LOCK:
        if manifest.exists():
            record = json.loads(manifest.read_text(encoding="utf-8"))
            if any(record.get(k) != v for k,v in core.items()):
                raise ValueError("该编号已经收录了不同的决定：" + ident)
            for rel, digest in record["archived"].items():
                if _sha(vault/rel) != digest:
                    raise ValueError("知识库副本内容已改变：" + rel)
        else:
            archived, mapping = {}, {}
            if choice == "approved" and not listed:
                raise ValueError("通过稿没有可收录文件：" + ident)
            # Verify the entire selection before publishing its first asset.
            for rel, digest in listed:
                src = root/rel
                if choice == "approved" and not src.is_file():
                    raise FileNotFoundError(src)
                if src.exists() and _sha(src) != digest:
                    raise ValueError("审核后的文件已变化：" + rel)
            if choice == "approved":
                for rel, digest in listed:
                    src = root/rel
                    dest = _asset(vault, src, digest, key)
                    loc = dest.relative_to(vault).as_posix()
                    archived[loc] = digest
                    mapping[rel] = loc
            preview = (root/item.get("preview", "")).resolve()
            if not preview.is_relative_to(root):
                raise ValueError("预览路径越界")
            record = {**core, "category": item.get("category",""), "orientation":item.get("orientation",""),
                      "tags": item.get("tags",[]), "copy":item.get("copy",""), "preview":item.get("preview",""),
                      "visual":_visual_tags(preview), "archived":archived,"mapping":mapping}
            _put(manifest, _json(record))
        parts = [f"# {_md(item['title'])}", "", f"{LABEL[choice]} · {_md(item['batch'])} · {stamp}", "",
                 f"原编号 \u0060{ident}\u0060", "","## 审核备注",""]
        if note:
            source = RAW/(key+".txt")
            _put(_file(vault, source), note.encode("utf-8"))
            parts += [_md(note), "", _link(source, "确认时的原文")]
        else:
            parts.append("本次未填写备注。")
        if record["copy"]:
            parts += ["","## 发布文案","",_md(record["copy"])]
        parts += ["","## 交付文件",""]
        for rel, digest in listed:
            saved = record["mapping"].get(rel)
            parts.append("- "+_md(rel)+"　"+(_link(saved,"留存文件")+"　" if saved else "")+"\u0060"+digest+"\u0060")
        parts += ["",_link(manifest.relative_to(vault), "完整校验清单"), ""]
        _put(receipt, "\n".join(parts).encode())
    return receipt


def _append_unique(path, token, content):
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("a+b") as f:
        f.seek(0)
        if token.encode() in f.read():
            return
        f.write(("\n"+content.rstrip()+"\n").encode())
        f.flush()
        os.fsync(f.fileno())


def rebuild(root: Path, records: list[dict], kb: Path | None = None) -> Path:
    vault = (Path(kb) if kb is not None else VAULT).resolve()
    out = vault/PAGE
    if not records:
        return out
    with LOCK:
        return _rebuild(vault,records)


def _rebuild(vault, records):
    confirmed = []
    seen = set()
    for row in records:
        evidence_path = _file(vault, _receipt(row["id"])).with_suffix(".json")
        stored = json.loads(evidence_path.read_text(encoding="utf-8"))
        if stored["choice"] != row["choice"] or stored["note"] != row["note"]:
            raise ValueError("知识收录与本次确认不一致：" + str(row["id"]))
        confirmed.append(stored)
        seen.add(stored["id"])
    # Keep prior evidence if a review database was restored from an older backup.
    for receipt in (vault/KIT/"审核记录").glob("*.md"):
        companion = receipt.with_suffix(".json")
        if companion.is_file():
            prior = json.loads(companion.read_text(encoding="utf-8"))
            if prior["id"] not in seen:
                confirmed.append(prior)
                seen.add(prior["id"])
    confirmed.sort(key=lambda r:(r["stamp"],r["id"]))
    counts = Counter(x["choice"] for x in confirmed)
    traits = defaultdict(Counter)
    reasons = defaultdict(list)
    sources = []
    for x in confirmed:
        traits_for_item = {str(v).strip() for v in [x["category"],x["orientation"],*x["tags"],*x["visual"]] if v}
        for trait in traits_for_item:
            traits[trait][x["choice"]] += 1
        if x["note"]:
            sources.append(RAW/(_key(x["id"])+".txt"))
            if x["choice"] == "rejected":
                reasons[x["note"]].append(x)
    start = confirmed[0]["stamp"][:10]
    newest = confirmed[-1]["stamp"][:10]
    fm = ["---",f"title: {PAGE.stem}","type: project","category: 项目",f"domain: {DOMAIN}",
          "status: active",f"created: {start}",f"updated: {newest}"]
    if sources:
        fm+=["sources:"]+['  - "[['+p.as_posix()+']]"' for p in sources]
    else:
        fm+=["sources: []"]
    doc = fm+["tags: [KV, 审美反馈]","---","",f"# {PAGE.stem}","","## 摘要","",
        f"已确认通过 {counts['approved']} 套，退回 {counts['rejected']} 套。下次制作本项目新稿时，先看同题材的通过稿，再核对下列退回原因。",
        "", "## 核心内容","","### 下次制作要检查的退回原因",""]
    if reasons:
        for reason,items in sorted(reasons.items(), key=lambda row:(-len(row[1]),row[0])):
            examples = "、".join(_link(_receipt(i["id"]),_md(i["title"])) for i in items)
            doc.append(f"- {_md(reason)}　· {len(items)} 次　{examples}")
    else:
        doc.append("尚无填有原因的退回记录。")
    doc+=["","### 通过稿中出现的特征","","题材、版式和标签来自成品清单。明度、饱和度和明暗对比来自缩略图像素统计。计数用于寻找可复用的样例，具体原因以用户备注为准。",
        "","| 特征 | 通过 | 退回 |","|---|---:|---:|"]
    for trait,t in sorted(traits.items(),key=lambda p:(-p[1]["approved"],-p[1]["rejected"],p[0])):
        doc.append(f"| {_md(trait)} | {t['approved']} | {t['rejected']} |")
    doc+=["","### 通过稿与采纳备注",""]
    keep=[r for r in confirmed if r["choice"]=="approved"]
    for x in reversed(keep):
        doc.append("- "+_link(_receipt(x["id"]),_md(x["title"]))+" · "+_md(x["batch"])+(" · "+_md(x["note"]) if x["note"] else ""))
    if not keep:
        doc.append("尚无通过稿。")
    doc+=["","## 关系","","本页记录本项目的小红书、B站 KV 审核结果。","","## 来源依据","",
          "每项链接均可查看决定、备注和来源文件标识。通过稿附入库副本和文件哈希。"]
    for x in confirmed:
        doc.append("- "+x["stamp"]+" · "+LABEL[x["choice"]]+" · "+_link(_receipt(x["id"]),_md(x["title"])))
    if (vault/PROJECT/"index.md").is_file():
        doc+=["","## 相关页面","",_link(PROJECT/"index.md","项目索引"),""]
    doc.append("")
    out = _file(vault, PAGE)
    boundary = "<!-- 成品审核看板自动汇总结束 -->"
    suffix = "\n"
    if out.exists():
        old = out.read_text(encoding="utf-8")
        if boundary not in old:
            raise ValueError("知识页已有另一份内容，请先核对：" + str(out))
        suffix = old.split(boundary,1)[1]
    _put(out,("\n".join(doc)+boundary+suffix).encode(),immutable=False)
    # Existing Wiki indexes and the ingestion log are append-only here.
    link = _link(PAGE,"B站与小红书KV审核与偏好")
    for ix in (PROJECT/"index.md", ASSETS/"index.md"):
        if (vault/ix).is_file():
            _append_unique(vault/ix, PAGE.as_posix(), "- "+link)
    for stamp in sorted({r["stamp"] for r in confirmed}):
        selected = [r for r in confirmed if r["stamp"] == stamp]
        batchkey = hashlib.sha256(_json([(r["id"],r["choice"]) for r in selected])).hexdigest()[:20]
        token = "kv-review-"+batchkey
        n = sum(r["choice"]=="approved" for r in selected)
        log = f"## [{stamp[:10]}] ingest | KV 成品确认\n\n{link}。本次通过 {n} 套，退回 {len(selected)-n} 套。\n<!-- {token} -->"
        _append_unique(_file(vault,"wiki/log.md"),token,log)
    return out

