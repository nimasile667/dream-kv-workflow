"""Discover a project's published PNGs and their matching delivery layers."""
from pathlib import Path
import hashlib
import re
import struct
import stat


CODE = re.compile(r"^(KV\d+|[RWPS]\d+)(?:_|$)", re.ASCII)
PROTECTED = {"原始素材", "参考", "参考图", "参考图片", "参考素材", "竞品参考", "参考库", "知识库"}


def direct_path(path, root):
    for node in [path, *path.parents]:
        if node == root:
            return True
        if node.is_symlink() or (
            node.exists() and
            getattr(node.lstat(), "st_file_attributes", 0) & getattr(stat, "FILE_ATTRIBUTE_REPARSE_POINT", 0x400)
        ):
            return False
    return False


def dimensions(path):
    with path.open("rb") as stream:
        header = stream.read(24)
    if len(header) != 24 or header[:8] != b"\x89PNG\r\n\x1a\n" or header[12:16] != b"IHDR":
        raise ValueError("发布成图不是有效的 PNG：" + str(path))
    return struct.unpack(">II", header[16:24])


def scan(project):
    root = Path(project).resolve()
    results = []
    owned = set()
    for finals in sorted(root.glob("*/发布成图")):
        batch = finals.parent
        if (batch.name.startswith(".") or "看板" in batch.name
                or batch.name.endswith(tuple(PROTECTED)) or not direct_path(finals, root)):
            continue
        for path in sorted(finals.rglob("*.png")):
            rel = path.relative_to(finals)
            if (not path.is_file() or not direct_path(path, root)
                    or any(p.startswith(".") or p in PROTECTED for p in rel.parts)):
                continue
            width, height = dimensions(path)
            files = [path]
            for folder, suffix in (("无字底图", ".png"), ("透明文字", ".png"), ("分层PSD", ".psd")):
                companion = (batch / folder / rel).with_suffix(suffix)
                if companion.is_file() and direct_path(companion, root):
                    files.append(companion)
            if any(f in owned for f in files):
                raise ValueError("交付文件归属重复：" + str(rel))
            owned.update(files)
            names = [f.relative_to(root).as_posix() for f in files]
            match = CODE.match(path.stem)
            code = match.group(1) if match else ""
            title = path.stem[len(code):].lstrip("_") or code
            category = next((p for p in rel.parts[:-1] if not p.startswith(("横版", "竖版"))), "美宣")
            results.append({
                "id": "batch-" + hashlib.sha256(names[0].encode("utf-8")).hexdigest()[:24],
                "batch": batch.name, "code": code, "title": title, "category": category,
                "orientation": "横版" if width >= height else "竖版", "width": width, "height": height,
                "preview": names[0], "files": names, "tags": [category, "发布成图"], "copy": "",
            })
    return results
