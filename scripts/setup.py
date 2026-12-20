"""Install one Windows user's DeskCourier files and one managed MCP entry."""
import argparse
import ctypes
import hashlib
import json
import os
from pathlib import Path
import re
import stat
import subprocess
import sys
import tempfile


ROOT = Path(__file__).resolve().parents[1]
SKILL = "skills/deskcourier/SKILL.md"
NATIVE = "native/DeskCourier.exe"
PAYLOAD = ("server.py", "core.py", NATIVE, SKILL)
BEGIN = b"# >>> DeskCourier MCP (managed)"
END = b"# <<< DeskCourier MCP (managed)"


def require(ok, message):
    if not ok:
        raise ValueError(message)


def digest(data):
    return hashlib.sha256(data).hexdigest()


def plain(path):
    for part in [path, *path.parents]:
        try:
            info = part.lstat()
        except FileNotFoundError:
            continue
        require(not info.st_file_attributes & stat.FILE_ATTRIBUTE_REPARSE_POINT,
                f"路径含链接或重定向，已停止。请检查 {part}")


def read(path):
    plain(path)
    try:
        return path.read_bytes()
    except FileNotFoundError:
        return None


def change(path, old, new):
    require(read(path) == old, f"文件发生变化，已停止。请检查 {path}")
    if new is None:
        path.unlink()
        return
    path.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.NamedTemporaryFile(dir=path.parent, delete=False) as f:
        temp = Path(f.name)
    try:
        temp.write_bytes(new)
        require(read(path) == old, f"写入前文件发生变化。请检查 {path}")
        if old is None:
            temp.rename(path)
        else:
            temp.replace(path)
    finally:
        temp.unlink(missing_ok=True)


def commit(plan):
    done = []
    created = set()
    try:
        for path, old, new in plan:
            if old != new:
                if new is not None:
                    created.update(folder for folder in path.parents if not folder.exists())
                change(path, old, new)
                done.append((path, new, old))
            require(read(path) == new, f"文件校验失败。请检查 {path}")
    except BaseException as exc:
        failures = []
        for item in reversed(done):
            try:
                change(*item)
            except (OSError, ValueError):
                failures.append(str(item[0]))
        for folder in sorted(created, key=lambda p: len(p.parts), reverse=True):
            try:
                folder.rmdir()  # A failed first install must not block the next one.
            except OSError:
                pass
        if failures:
            raise ValueError("回退未完成，请核对 " + ", ".join(failures)) from exc
        raise


def package(temp):
    files = {key: read(ROOT / key) for key in PAYLOAD}
    script = ROOT / "native/build.ps1"
    if script.is_file() or files[NATIVE] is None:
        require(read(script), f"缺少构建脚本 {script}")
        output = temp / "DeskCourier.exe"
        ps = Path(os.environ["SystemRoot"]) / "System32/WindowsPowerShell/v1.0/powershell.exe"
        result = subprocess.run([ps, "-NoProfile", "-NonInteractive", "-File", script,
                                 "-OutputPath", output], cwd=ROOT, timeout=120)
        require(result.returncode == 0, "本机构建失败。请核对编译器及脚本运行条件。")
        files[NATIVE] = read(output)
    for key, data in files.items():
        require(data, f"安装包缺少或未生成 {key}")
        if key.endswith(".py"):
            compile(data, key, "exec")
    require(files[NATIVE].startswith(b"MZ"), "本机助手的文件头无效。")
    check = subprocess.run([sys.executable, "-I", "-S", "-B", ROOT / "server.py", "--check"],
                           cwd=temp, stdout=subprocess.PIPE, timeout=15)
    require(check.returncode == 0, "离线 MCP 检查失败。")
    report = json.loads(check.stdout)
    require(report["ok"] and report["desktop_checked"] is False and len(report["tools"]) == 5,
            "离线 MCP 检查结果异常。")
    return files


def codex_path():
    # Explorer may not inherit the Codex desktop app's per-process PATH.
    for entry in os.environ.get("PATH", "").split(os.pathsep):
        exe = Path(entry.strip('"')) / "codex.exe"
        if exe.is_absolute() and exe.is_file():
            return exe
    folder = Path(os.environ["LOCALAPPDATA"]) / "OpenAI/Codex/bin"
    choices = [p for p in folder.glob("*/codex.exe") if p.is_file()]
    require(len(choices) == 1, "未找到唯一的 codex.exe。请在可以运行 Codex CLI 的终端安装。")
    plain(choices[0])
    return choices[0]


def candidate(temp, base, app):
    # Let the CLI serialize the command in a disposable home. Only our block
    # is appended to the original bytes. No CLI invocation uses the real home.
    cli = codex_path()
    home = temp / "codex"
    home.mkdir()
    config = home / "config.toml"
    env = dict(os.environ, CODEX_HOME=str(home))

    def mcp(*args):
        p = subprocess.run([cli, "mcp", *args], env=env, cwd=temp, timeout=45,
                           stdout=subprocess.PIPE, stderr=subprocess.PIPE)
        require(p.returncode == 0, f"Codex CLI 无法完成 mcp {args[0]}。请检查 CLI 版本、配置格式和同名项目。")
        return p.stdout

    def check(data):
        config.write_bytes(data)
        return [x for x in json.loads(mcp("list", "--json")) if x["name"] == "deskcourier"]

    require(not check(base), "已有同名 MCP 配置，保留原设置。")
    config.write_bytes(b"")
    args = ["-I", "-S", "-B", str(app / "server.py")]
    mcp("add", "deskcourier", "--", sys.executable, *args)
    entry = config.read_bytes().strip()
    require(entry.startswith(b"[mcp_servers.deskcourier]"), "无法识别 CLI 生成的配置。")
    nl = b"\r\n" if b"\r\n" in base else b"\n"
    block = nl.join((BEGIN, *entry.splitlines(), b"tool_timeout_sec = 420", END, b""))
    split = bool(base and not base.endswith(b"\n"))
    proposed = base + (nl if split else b"") + block
    rows = check(proposed)
    require(len(rows) == 1 and rows[0]["enabled"] and rows[0]["tool_timeout_sec"] == 420,
            "新 MCP 条目未启用或超时设置未生效。")
    transport = rows[0]["transport"]
    require(transport["type"] == "stdio" and transport["command"] == sys.executable
            and transport["args"] == args, "MCP 启动命令核对失败。")
    return block, split


def remove_block(data, state):
    require(data.count(BEGIN) == data.count(END) == 1, "DeskCourier 托管标记缺失或重复。")
    pos = data.index(BEGIN)
    end = data.index(END) + len(END)
    nl = b"\r\n" if data[end:].startswith(b"\r\n") else b"\n"
    end += len(nl)
    require(digest(data[pos:end]) == state["block"], "托管段已改动，请先核对 config.toml。")
    prefix, suffix = data[:pos], data[end:]
    require(not prefix or prefix.endswith(b"\n"), "托管段边界已改动。")
    # A TOML assignment directly after the managed block still belongs to this
    # table. Removing its header could silently apply the setting to another MCP.
    lines = (line.strip() for line in suffix.splitlines())
    first = next((line for line in lines if line and not line.startswith(b"#")), b"")
    require(not first or first.startswith(b"["), "托管段之后存在未分组的设置，已保留原配置。")
    extra = rb"""(?m)^\s*\[+\s*['"]?mcp_servers['"]?\s*\.\s*['"]?deskcourier['"]?\s*[.\]]"""
    require(not re.search(extra, prefix + suffix), "发现额外的 DeskCourier 配置，已保留原设置。")
    if state["split"] and not suffix and prefix.endswith(nl):
        prefix = prefix[:-len(nl)]
    return prefix + suffix


def setup(action, check_only):
    require(os.name == "nt" and sys.version_info >= (3, 10), "需要 Windows 和 Python 3.10 或更新版本。")
    require(not ctypes.windll.shell32.IsUserAnAdmin(), "请以普通用户权限运行安装或卸载。")
    local = Path(os.environ["LOCALAPPDATA"])
    home = Path(os.environ.get("CODEX_HOME") or Path.home() / ".codex")
    require(local.is_absolute() and home.is_absolute(), "LOCALAPPDATA 和 CODEX_HOME 必须使用绝对路径。")
    app = local / "DeskCourier"
    config = home / "config.toml"
    manifest = app / "install.json"
    paths = {key: (home if key == SKILL else app) / key for key in PAYLOAD}
    old = {key: read(path) for key, path in paths.items()}
    recorded = read(manifest)
    original = read(config)
    base = original or b""
    had_config = original is not None
    install = action == "install"
    if recorded is None:
        require(install, "未找到本安装器的安装记录，未删除任何文件。")
        for directory in (app, paths[SKILL].parent):
            require(not directory.exists() or not any(directory.iterdir()), f"目录存在其他文件，已保留 {directory}")
        require(BEGIN not in base and END not in base, "已有 DeskCourier 托管标记，请先核对原配置。")
    else:
        state = json.loads(recorded)
        require(state["format"] == 1 and Path(state["home"]) == home, "安装记录与当前 Codex 用户目录不匹配。")
        for key, data in old.items():
            require(data and digest(data) == state["files"][key], f"原文件缺失或已修改，保留现场。请核对 {paths[key]}")
        base = remove_block(base, state)
        had_config = state["had_config"]

    if install:
        with tempfile.TemporaryDirectory(prefix="dc-") as tmp:
            temp = Path(tmp)
            block, split = candidate(temp, base, app)
            files = package(temp)
        nl = b"\r\n" if b"\r\n" in base else b"\n"
        updated = base + (nl if split else b"") + block
        meta = dict(format=1, home=str(home), block=digest(block), split=split,
                    had_config=had_config, files={k: digest(v) for k, v in files.items()})
        new_record = json.dumps(meta, indent=2).encode()
    else:
        files = dict.fromkeys(PAYLOAD)
        updated = base if base or had_config else None
        new_record = None
    if check_only:
        print("CHECK OK  未更改安装目录或用户配置。")
        return
    plan = [(path, old[key], files[key]) for key, path in paths.items()]
    entry = (config, original, updated)
    plan.insert(len(plan) if install else 0, entry)
    commit(plan + [(manifest, recorded, new_record)])
    if not install:
        for folder in (paths[SKILL].parent, paths[NATIVE].parent, app):
            try:
                folder.rmdir()  # Only empty, known directories.
            except OSError:
                pass
    print("DeskCourier 已安装或更新。" if install else "DeskCourier 已卸载。")
    print("请重启 Codex。配置目录为", home)


if __name__ == "__main__":
    for stream in (sys.stdout, sys.stderr):
        if not stream.isatty():
            stream.reconfigure(encoding="utf-8", errors="replace")
    parser = argparse.ArgumentParser()
    parser.add_argument("action", choices=["install", "uninstall"], nargs="?", default="install")
    parser.add_argument("--check", action="store_true", help="preview only")
    options = parser.parse_args()
    try:
        setup(options.action, options.check)
    except (OSError, ValueError, SyntaxError, TypeError, KeyError, subprocess.SubprocessError) as error:
        print("DeskCourier 未完成操作。", error, file=sys.stderr)
        sys.exit(1)
