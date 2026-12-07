# 在 Mac 上使用梦手 KV 看板

## 安装到 Codex

1. 双击 ZIP 解压，进入 `dream-kv-workflow` 文件夹，双击 **安装.command**。安装 Skill 可以离线完成。
2. 打开 Codex，新建聊天，输入 `$dream-kv-workflow`。如果已经打开的客户端还没显示这个 Skill，退出并重新打开 Codex。
3. 想直接审核图片时，双击同一文件夹中的 **打开看板.command**。它会启动选图和成品两个本机服务，然后在浏览器里打开成品看板。也可以点击页面中的「竞品选图」切换。

若解压工具没有保留双击执行权限，也可在终端进入解压后的文件夹，运行以下命令。下载包的 SHA-256 可与 GitHub Release 附件摘要核对。

```bash
/bin/bash ./安装.command
```

Skill 装在当前用户的 `~/.agents/skills/dream-kv-workflow`。Mac 使用的源码同时适用于 Apple 芯片和 Intel。已有同名安装时，安装器会核对内容；遇到本地修改会显示冲突并保留原目录。[Codex 的 Skill 目录说明](https://developers.openai.com/codex/skills/)

## 首次打开看板

看板需要 **Python 3.11 或更高版本**，以及 Pillow。已具备依赖即可直接启动。若所选 Python 缺少 Pillow，启动器会在当前用户的专用虚拟环境中安装它，这一步需要联网。若 Mac 尚未安装合适版本的 Python，可以从官网选择适用于 macOS 的 universal2 安装包，安装完成后再次打开看板。[Python 官方 macOS 下载](https://www.python.org/downloads/macos/)

默认工作区是「文稿」里的 **梦手KV工作区**。首次是空看板；发布图放入工作区下的 `批次名/发布成图/`，无字底图、透明文字和 PSD 的同名配套规则见[双看板手册](references/boards.md)。选图看板用端口 48670，成品看板用端口 48671。重新打开时会核对端口上运行的是哪一个项目。审核记录与通过稿保存在所选工作区内。

从终端启动已安装的看板也可以直接执行：

```bash
/bin/bash "$HOME/.agents/skills/dream-kv-workflow/打开看板.command"
```

若已有项目正在使用默认端口，下面的命令会用「文稿」里的 **KV试用** 文件夹以及另一对端口启动。

```bash
DREAM_KV_PROJECT="$HOME/Documents/KV试用" \
DREAM_KV_REFERENCE_PORT=48672 \
DREAM_KV_DELIVERY_PORT=48673 \
/bin/bash "$HOME/.agents/skills/dream-kv-workflow/打开看板.command"
```

## 开始制作

```text
使用 $dream-kv-workflow，从我已采用的参考中整理本批制作清单。今天先交小红书开屏大字标题和短发布文案，待我确认后再做无字底图、透明标题和合成稿。
```
