"""Start both KV review services for one local project and open its dashboard."""
import argparse
import http.client
import json
import os
from pathlib import Path
import socket
import subprocess
import sys
import time
import webbrowser
from contextlib import contextmanager


SKILL = Path(__file__).resolve().parents[1]


@contextmanager
def lock(path):
    """Serialize setup on double-clicks. The OS releases the lock on exit."""
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("a+b") as handle:
        if os.name == "nt":
            import msvcrt

            if path.stat().st_size == 0:
                handle.write(b"0")
                handle.flush()
            handle.seek(0)
            msvcrt.locking(handle.fileno(), msvcrt.LK_LOCK, 1)
        else:
            import fcntl

            fcntl.flock(handle.fileno(), fcntl.LOCK_EX)
        yield


def board_python():
    probe = "from PIL import Image; Image.Resampling.LANCZOS"
    try:
        from PIL import Image

        Image.Resampling.LANCZOS
        return sys.executable
    except (ImportError, AttributeError):
        pass
    runtime = Path.home() / "Library/Application Support/dream-kv-workflow"
    envdir = runtime / f"venv-{sys.version_info.major}.{sys.version_info.minor}"
    python = envdir / ("Scripts/python.exe" if os.name == "nt" else "bin/python")
    with lock(runtime / "runtime.lock"):
        if not python.exists():
            print(f"正在为看板建立本用户的 Python 环境：{envdir}", flush=True)
            subprocess.run([sys.executable, "-m", "venv", envdir], check=True)
        if subprocess.run([python, "-c", probe], capture_output=True).returncode:
            print("首次运行将从 Python 包索引下载 Pillow，安装至看板专用环境。", flush=True)
            subprocess.run([python, "-m", "pip", "install", "--disable-pip-version-check",
                            "--only-binary=:all:", "Pillow>=10"], check=True)
            subprocess.run([python, "-c", probe], check=True)
    return str(python)


def port_value(name, default):
    port = int(os.environ.get(name, default))
    if not 1 <= port <= 65535:
        raise ValueError(f"{name} 需要 1 到 65535 之间的端口号")
    return port


def request(port, path):
    connection = http.client.HTTPConnection("127.0.0.1", port, timeout=2)
    try:
        connection.request("GET", path)
        response = connection.getresponse()
        return response.status, response.getheader("Location"), response.read(16384)
    finally:
        connection.close()


def running(port, app, project, *, starting=False):
    with socket.socket() as probe:
        try:
            probe.bind(("127.0.0.1", port))
        except OSError:
            pass
        else:
            return False
    try:
        status, _, body = request(port, "/api/health")
        health = json.loads(body) if status == 200 else {}
        if (isinstance(health, dict) and health.get("ok") is True and health.get("app") == app
                and isinstance(health.get("project"), str)
                and Path(health["project"]).resolve() == project):
            return True
    except ConnectionRefusedError:
        return False
    except TimeoutError:
        if starting:
            return False
    except (OSError, ValueError, http.client.HTTPException):
        pass
    raise RuntimeError(f"端口 {port} 已被占用或服务未响应。请核对已打开的项目，或为此项目指定其他端口。")


def start(python, command, port, app, project, log):
    options = ({"creationflags": subprocess.CREATE_NEW_PROCESS_GROUP | subprocess.DETACHED_PROCESS}
               if os.name == "nt" else {"start_new_session": True})
    environment = os.environ.copy()
    environment.pop("KV_BOARD_DATA", None)  # Each project's reference catalog belongs to its own board.
    with log.open("ab") as output:
        process = subprocess.Popen([python, "-X", "utf8", *command], cwd=project, env=environment,
                                   stdin=subprocess.DEVNULL, stdout=output, stderr=output, **options)
    try:
        end = time.monotonic() + 60
        while time.monotonic() < end:
            if process.poll() is not None:
                raise RuntimeError(f"看板启动退出。日志：{log}")
            if running(port, app, project, starting=True):
                print(f"已启动 {port}（PID {process.pid}）", flush=True)
                return process
            time.sleep(0.2)
        raise RuntimeError(f"看板启动超时。日志：{log}")
    except BaseException:
        if process.poll() is None:
            process.terminate()
        raise


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--no-browser", action="store_true", help="启动服务并输出网址")
    args = parser.parse_args()
    project = Path(os.environ.get("DREAM_KV_PROJECT", Path.home() / "Documents/梦手KV工作区")).expanduser().resolve()
    if project.is_relative_to(SKILL):
        raise ValueError("工作区应在 Skill 安装目录以外，请重新设置 DREAM_KV_PROJECT。")
    reference = port_value("DREAM_KV_REFERENCE_PORT", 48670)
    delivery = port_value("DREAM_KV_DELIVERY_PORT", 48671)
    if reference == delivery:
        raise ValueError("请为选图和成品看板分别指定不同端口。")
    ref_dir, out_dir = project / "选图审核看板", project / "成品审核看板"
    services = [
        (reference, "kv-review-board", [ref_dir / "engine.py", "serve", "--port", str(reference)]),
        (delivery, "dream-kv-delivery-review", [out_dir / "server.py", "--port", str(delivery),
                                               "--reference-port", str(reference)]),
    ]
    logs = project / ".看板运行"
    with lock(logs / "startup.lock"):
        missing = [entry for entry in services if not running(entry[0], entry[1], project)]
        if not any(entry[0] == delivery for entry in missing):
            status, destination, _ = request(delivery, "/references")
            if status not in (301, 302, 303, 307, 308) or destination != f"http://127.0.0.1:{reference}/":
                raise RuntimeError("已有成品看板使用了不同的选图端口。请核对端口后重新启动。")
        if missing:
            python = board_python()
            subprocess.run([python, "-X", "utf8", SKILL / "scripts/setup_boards.py", "--project", project], check=True)
            started = []
            try:
                for port, app, command in missing:
                    started.append(start(python, command, port, app, project, logs / f"board-{port}.log"))
            except BaseException:
                for process in started:
                    if process.poll() is None:
                        process.terminate()
                raise
    url = f"http://127.0.0.1:{delivery}/"
    print(f"项目：{project}\n选图看板：http://127.0.0.1:{reference}/\n成品看板：{url}", flush=True)
    if not args.no_browser and not webbrowser.open(url):
        print("请将上方成品看板地址粘贴到浏览器。")


if __name__ == "__main__":
    try:
        main()
    except (OSError, ValueError, RuntimeError, subprocess.CalledProcessError) as exc:
        print(f"看板启动未完成：{exc}", file=sys.stderr)
        sys.exit(1)
