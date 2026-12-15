#!/usr/bin/env python3
"""从 GitHub 安装或更新 Claude Code / Codex 的 gs-agent-skill 插件，并移除指向本地克隆的旧技能链接。

用法：python scripts/sync.py [--check]
  无参数：刷新 marketplace、安装或更新插件、开启 Claude 自动更新、清理旧链接，最后核验
  --check：只核验，不改配置
核验以 origin/main 为准；未 push 的修改不会进入插件。退出码：0 一致，1 失败或不一致。
"""
import json
import os
import shutil
import subprocess
import sys
from pathlib import Path

REPO = Path(__file__).resolve().parents[1]
SOURCE = "kavenGw/GSAgentSkill"
MARKET = "gs-agent-skill"
PLUGINS = [f"gs-agent-skill@{MARKET}", f"drawio-skill@{MARKET}"]
CLAUDE_HOME = Path(os.environ.get("CLAUDE_CONFIG_DIR") or Path.home() / ".claude")
CODEX_HOME = Path(os.environ.get("CODEX_HOME") or Path.home() / ".codex")
LINK_ROOTS = [CLAUDE_HOME / "skills", Path.home() / ".agents/skills", CODEX_HOME / "skills"]


def run(*cmd):
    exe = shutil.which(cmd[0])
    if not exe:
        sys.exit(f"PATH 中找不到 {cmd[0]}")
    result = subprocess.run([exe, *cmd[1:]], stdin=subprocess.DEVNULL, capture_output=True)
    if result.returncode:
        detail = (result.stdout + result.stderr).decode("utf-8", "replace").strip()
        sys.exit(f"命令失败：{' '.join(cmd)}\n{detail}")
    return result.stdout


def git(*args):
    return run("git", "-C", str(REPO), *args)


def read_json(path):
    return json.loads(path.read_text(encoding="utf-8")) if path.is_file() else {}


def claude_installed():
    return read_json(CLAUDE_HOME / "plugins/installed_plugins.json").get("plugins", {})


def sync_claude():
    known = read_json(CLAUDE_HOME / "plugins/known_marketplaces.json")
    if MARKET in known:
        run("claude", "plugin", "marketplace", "update", MARKET)
    else:
        run("claude", "plugin", "marketplace", "add", SOURCE)
    for plugin in PLUGINS:
        action = "update" if plugin in claude_installed() else "install"
        run("claude", "plugin", action, plugin)

    path = CLAUDE_HOME / "settings.json"
    settings = read_json(path)
    entry = settings.setdefault("extraKnownMarketplaces", {}).setdefault(
        MARKET, {"source": {"source": "github", "repo": SOURCE}})
    if entry.get("autoUpdate") is not True:
        entry["autoUpdate"] = True
        temp = path.with_name("settings.json.gs-agent-skill.tmp")
        temp.write_text(json.dumps(settings, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
        shutil.copymode(path, temp)
        os.replace(temp, path.resolve())


def sync_codex():
    config = CODEX_HOME / "config.toml"
    text = config.read_text(encoding="utf-8") if config.is_file() else ""
    if f"[marketplaces.{MARKET}]" in text:
        run("codex", "plugin", "marketplace", "upgrade", MARKET)
    else:
        run("codex", "plugin", "marketplace", "add", SOURCE)
    for plugin in PLUGINS:
        run("codex", "plugin", "add", plugin)


def legacy_links():
    """只返回指向某个 GSAgentSkill 克隆的软链接 / junction。"""
    links = []
    for root in LINK_ROOTS:
        for path in root.iterdir() if root.is_dir() else ():
            if not (path.is_symlink() or os.path.isjunction(path)):
                continue
            target = Path(os.path.realpath(path))
            if target.parent.name == "skills" and target.parent.parent.name.lower() == "gsagentskill":
                links.append(path)
    return links


def remove_links():
    for link in legacy_links():
        os.unlink(link) if link.is_symlink() else os.rmdir(link)
        print(f"已移除旧链接 {link}")


def normalized(data):
    return data.replace(b"\r\n", b"\n")


def compare(label, root, expected):
    actual = {p.relative_to(root).as_posix(): normalized(p.read_bytes())
              for p in (root / "skills").rglob("*") if p.is_file() and "__pycache__" not in p.parts}
    changed = sorted(k for k in expected.keys() | actual.keys() if expected.get(k) != actual.get(k))
    return [f"{label} 与 origin/main 不一致：{', '.join(changed[:5])}"] if changed else []


def verify():
    git("fetch", "-q", "origin")
    names = git("ls-tree", "-r", "-z", "--name-only", "origin/main", "skills").decode("utf-8").split("\0")
    expected = {n: normalized(git("show", f"origin/main:{n}")) for n in names if n}
    problems = [f"旧链接仍在：{link}" for link in legacy_links()]

    installed = claude_installed()
    for plugin in PLUGINS:
        if plugin not in installed:
            problems.append(f"Claude 未安装 {plugin}")
    for item in installed.get(PLUGINS[0], []):
        problems += compare("Claude 插件", Path(item["installPath"]), expected)
    market = read_json(CLAUDE_HOME / "settings.json").get("extraKnownMarketplaces", {}).get(MARKET, {})
    if market.get("autoUpdate") is not True:
        problems.append("Claude 未开启自动更新")

    for plugin in PLUGINS:
        cache = CODEX_HOME / "plugins/cache" / MARKET / plugin.split("@")[0]
        versions = [p for p in cache.iterdir() if p.is_dir()] if cache.is_dir() else []
        if not versions:
            problems.append(f"Codex 未安装 {plugin}")
        elif plugin == PLUGINS[0]:
            for version in versions:
                problems += compare("Codex 插件", version, expected)

    if git("status", "--porcelain", "--", "skills").strip() or git("rev-list", "origin/main..HEAD", "--", "skills").strip():
        print("提示：本地克隆的 skills/ 有未 push 的修改，插件中不包含")
    return problems


def main():
    for stream in (sys.stdout, sys.stderr):
        stream.reconfigure(encoding="utf-8")
    if sys.argv[1:] not in ([], ["--check"]):
        sys.exit(__doc__)
    if sys.version_info < (3, 12):
        sys.exit("需要 Python 3.12 或更高版本")
    if not sys.argv[1:]:
        sync_claude()
        sync_codex()
        remove_links()
    problems = verify()
    if problems:
        sys.exit("\n".join(problems))
    print(f"Claude 与 Codex 插件均与 origin/main 一致（{git('rev-parse', '--short', 'origin/main').decode().strip()}）")


if __name__ == "__main__":
    main()
