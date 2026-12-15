# 修改 GSAgentSkill

本仓库是这些技能的唯一维护源。Claude Code 与 Codex 都从 GitHub 安装插件，不再链接本地克隆；各机器把本仓库克隆在各工程的同级目录，工程内用 `../GSAgentSkill` 定位。

1. 修改前运行 `git pull --ff-only`，并查看 `git status`，保护在途修改。
2. 只改本克隆的 `skills/<name>/`。`~/.claude/plugins/` 和 `~/.codex/` 下是缓存副本，更新时会被覆盖。
3. 内容保持与具体工程无关；工程专属约定写进该工程自己的规则。
4. 新增、删除或改名技能时，同步 `README.md`、`README_CN.md` 和 `.claude-plugin/` 两个清单的描述。`plugin.json` 不写 `version`：版本随 commit SHA，固定后缓存不再更新。
5. push 前试用：`claude --plugin-dir <本仓库路径>`，只对该会话生效。
6. 用户同意后 commit 并 push `main`，再运行 `python scripts/sync.py`，然后开新会话（Claude 当前会话可用 `/reload-plugins`）。没有 push 的修改不会进入插件。

新机器克隆后也运行一次 `python scripts/sync.py`；`--check` 只核验两端插件是否与 `origin/main` 一致。
