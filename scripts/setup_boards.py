"""Copy clean review-board programs into a project, preserving any existing board."""
import argparse
from pathlib import Path
import shutil
import tempfile


SKILL = Path(__file__).resolve().parents[1]
BOARDS = SKILL / "assets" / "boards"
FILES = {
    "选图审核看板": ("collect.py", "engine.py", "weekly.py", "index.html", "sources.json", "打开选图看板.ps1"),
    "成品审核看板": ("server.py", "review.py", "inventory.py", "kbstore.py",
                 "index.html", "batch-columns.js", "batch-select.js", "打开成品看板.ps1"),
}


def deploy(project):
    root = project.expanduser().resolve()
    if root.is_relative_to(SKILL):
        raise ValueError("请选择 Skill 目录以外的项目文件夹")
    for name, files in FILES.items():
        for filename in files:
            if not (BOARDS / name / filename).is_file():
                raise FileNotFoundError(f"模板缺文件：{name}/{filename}")
    root.mkdir(parents=True, exist_ok=True)
    for name, files in FILES.items():
        target = root / name
        if target.exists() or target.is_symlink():
            print(f"沿用原位置，跳过复制：{target}")
            continue
        with tempfile.TemporaryDirectory(prefix=".board-stage-", dir=root) as staging:
            stage = Path(staging) / name
            stage.mkdir()
            for filename in files:
                shutil.copyfile(BOARDS / name / filename, stage / filename)
            # Reserve the new directory exclusively, including simultaneous deployments.
            try:
                target.mkdir()
            except FileExistsError:
                print(f"目标已由其他程序创建，跳过复制：{target}")
                continue
            moved = []
            try:
                for file in stage.iterdir():
                    file.rename(target / file.name)
                    moved.append(target / file.name)
            except OSError:
                for file in moved:
                    file.unlink(missing_ok=True)
                target.rmdir()
                raise
        print(f"已部署：{target}")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--project", type=Path, required=True, help="保存交付批次与看板的项目根目录")
    try:
        deploy(parser.parse_args().project)
    except (OSError, ValueError) as exc:
        parser.exit(1, f"{exc}\n")
