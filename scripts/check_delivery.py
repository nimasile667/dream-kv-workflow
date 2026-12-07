"""只读检查一批梦手 KV 的发布 PNG、可选同名图层及 PSD 文件头。"""

import argparse
from collections import Counter
from pathlib import Path
import struct
import sys


SIZES = {(640, 400): "横版", (1080, 1440): "竖版"}
PSD_HEADER = struct.Struct(">4sH6sHIIHH")


def nonnegative(value):
    number = int(value)
    if number < 0:
        raise argparse.ArgumentTypeError("张数应为非负整数")
    return number


def read_png(path, image_module, title_layer=False):
    with image_module.open(path) as image:
        if image.format != "PNG":
            raise ValueError("扩展名为 PNG，实际编码为 " + str(image.format))
        image.load()
        if title_layer:
            alpha = image.convert("RGBA").getchannel("A")
            low, high = alpha.getextrema()
            if high == 0:
                raise ValueError("标题层完全透明，画布上没有可见像素")
            if low != 0:
                raise ValueError("标题层缺少完全透明的背景像素，请导出透明 PNG")
        return image.size


def read_psd_header(path):
    with path.open("rb") as stream:
        data = stream.read(PSD_HEADER.size)
    if len(data) != PSD_HEADER.size:
        raise ValueError("PSD 文件头不完整")
    signature, version, reserved, channels, height, width, depth, mode = PSD_HEADER.unpack(data)
    if signature != b"8BPS" or version != 1 or reserved != bytes(6):
        raise ValueError("不是标准 PSD 文件头")
    if not (1 <= channels <= 56 and 1 <= width <= 30000 and 1 <= height <= 30000):
        raise ValueError("PSD 文件头的通道数或画幅无效")
    if depth not in (1, 8, 16, 32) or mode not in (0, 1, 2, 3, 4, 7, 8, 9):
        raise ValueError("PSD 文件头的色深或色彩模式无效")
    return width, height


def size_text(size):
    return f"{size[0]}×{size[1]}"


def run(args, image_module):
    root = args.batch
    if root.name == "发布成图":
        root = root.parent
    finals = root / "发布成图"
    if not finals.is_dir():
        print(f"缺少发布成图目录：{finals}", file=sys.stderr)
        return 1
    paths = sorted(p for p in finals.rglob("*") if p.is_file() and p.suffix.lower() == ".png")
    if not paths:
        print(f"未找到发布 PNG：{finals}", file=sys.stderr)
        return 1

    errors = []
    counts = Counter()
    psd_count = 0
    for path in paths:
        rel = path.relative_to(finals)
        try:
            size = read_png(path, image_module)
        except (OSError, ValueError, SyntaxError, image_module.DecompressionBombError) as exc:
            errors.append(f"发布成图/{rel}：{exc}")
            size = None
        if size is not None:
            if size in SIZES:
                counts[SIZES[size]] += 1
            else:
                errors.append(f"发布成图/{rel}：实际 {size_text(size)}，规格为 640×400 或 1080×1440")

        if args.layers:
            for folder in ("无字底图", "透明文字"):
                layer = root / folder / rel
                if not layer.is_file():
                    errors.append(f"{folder}/{rel}：缺少对应 PNG")
                    continue
                try:
                    layer_size = read_png(layer, image_module, title_layer=(folder == "透明文字"))
                    if size and layer_size != size:
                        raise ValueError(f"画幅 {size_text(layer_size)}，发布图为 {size_text(size)}")
                except (OSError, ValueError, SyntaxError, image_module.DecompressionBombError) as exc:
                    errors.append(f"{folder}/{rel}：{exc}")

        psd = root / "分层PSD" / rel.with_suffix(".psd")
        if psd.is_file():
            psd_count += 1
            try:
                psd_size = read_psd_header(psd)
                if size and psd_size != size:
                    raise ValueError(f"文件头画幅 {size_text(psd_size)}，发布图为 {size_text(size)}")
            except (OSError, ValueError) as exc:
                errors.append(f"{psd.relative_to(root)}：{exc}")

    for direction, expected in (("横版", args.horizontal), ("竖版", args.vertical)):
        if expected is not None and counts[direction] != expected:
            errors.append(f"发布成图：{direction}应有 {expected} 张，实际合规 {counts[direction]} 张")
    print(f"发布 PNG {len(paths)} 张，合规横版 {counts['横版']} 张、竖版 {counts['竖版']} 张。"
          f"发现同名 PSD {psd_count} 份，仅检查文件头和画幅。")
    for message in errors:
        print(message, file=sys.stderr)
    return 1 if errors else 0


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("batch", type=Path, help="批目录，或其中的“发布成图”目录")
    parser.add_argument("--horizontal", type=nonnegative, help="预期横版张数，省略时不限定")
    parser.add_argument("--vertical", type=nonnegative, help="预期竖版张数，省略时不限定")
    parser.add_argument("--layers", action="store_true", help="检查同相对路径的无字底图和透明文字 PNG")
    args = parser.parse_args()
    try:
        from PIL import Image
    except ImportError:
        parser.exit(2, "需要带 Pillow 的 Python。请使用制作环境已有的解释器。\n")
    return run(args, Image)


if __name__ == "__main__":
    sys.exit(main())
