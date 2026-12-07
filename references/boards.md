# 双看板操作手册

| 要做的事 | 使用入口 | 确认的含义 |
| --- | --- | --- |
| 选择值得借鉴的构图与包装 | [选图审核看板](http://127.0.0.1:48670/)；原项目桌面入口“梦手选图审核看板” | 收录采用参考与对应出处 |
| 对已经制成的 KV 做取舍 | [成品审核看板](http://127.0.0.1:48671/)；原项目桌面入口“小红书kv看板” | 收录通过成品及配套文件，保存退回原因，然后清理已确认退回的对应文件 |

## 使用已有项目或在新机启动

已有项目使用自己的启动器、看板数据库和知识库。两个链接均是本机地址，服务启动后才可访问。若看板打开却没有熟悉的批次，先核对启动器所在的项目路径与端口，再做审核。

新建项目时，从解压后的 Skill 根目录运行下列 PowerShell 命令，示例在当前用户主目录创建“梦手KV工作区”。需要 Python 3.11 或更高版本、Pillow 和系统自带 SQLite 支持。用已有解释器，先检查环境。

```powershell
$skill = (Get-Location).Path
$project = Join-Path $env:USERPROFILE '梦手KV工作区'
python -c "import sys, sqlite3, PIL; print(sys.version, PIL.__version__); assert sys.version_info >= (3,11)"
python -X utf8 (Join-Path $skill 'scripts/setup_boards.py') --project $project
```

安装脚本只复制看板程序到指定项目，遇到同名目录会跳过。分别在两个终端启动服务。关闭前台进程后，相应网页服务随之停止。

```powershell
$project = Join-Path $env:USERPROFILE '梦手KV工作区'
python -X utf8 (Join-Path $project '选图审核看板/engine.py') serve --port 48670
```

```powershell
$project = Join-Path $env:USERPROFILE '梦手KV工作区'
python -X utf8 (Join-Path $project '成品审核看板/server.py') --port 48671
```

若一台电脑同时打开原项目和试用项目，在上面两条命令中分别改用 `serve --port 48672` 和 `--port 48673 --reference-port 48672`，然后访问 `http://127.0.0.1:48672/`、`http://127.0.0.1:48673/`。打开空白审核包做试用时，用这个方法可与原项目并行。

Windows 可为使用默认端口的新部署创建桌面快捷方式。以下命令只在同名入口不存在时写入。若使用虚拟环境，直接用其 Python 执行上面的服务命令。

```powershell
$project = Join-Path $env:USERPROFILE '梦手KV工作区'
$desktop = [Environment]::GetFolderPath('DesktopDirectory')
$shell = New-Object -ComObject WScript.Shell
foreach ($row in @(@('梦手选图审核看板','选图审核看板/打开选图看板.ps1'), @('小红书kv看板','成品审核看板/打开成品看板.ps1'))) {
    $launcher = (Resolve-Path -LiteralPath (Join-Path $project $row[1])).Path
    $linkPath = Join-Path $desktop ($row[0] + '.lnk')
    if (Test-Path -LiteralPath $linkPath) { continue }
    $link = $shell.CreateShortcut($linkPath)
    $link.TargetPath = (Get-Command powershell.exe).Source
    $link.Arguments = '-NoProfile -WindowStyle Hidden -ExecutionPolicy RemoteSigned -File "' + $launcher + '"'
    $link.WorkingDirectory = Split-Path -LiteralPath $launcher
    $link.Save()
}
```

## 每周选图与增补

1. 打开“来源通道”，优先查看具体活动、官方媒体稿、游戏商店编辑卡片。发现站和搜索页可用于找线索，记录时回溯到实际发布页与对应图片。看过画面再写借鉴点。未取得可用图片的记录留在线索表。
2. 核实方向与实际内容，排除按钮、头像、商品图标、同一画面的裁切和换皮。为已有周批盘点横、竖余量后再提交。每个周批目标为 50 横、50 竖，方图和方向不明的候选另行保留。随包周导入器按解码后的实际画幅限额并去重。选材者仍要判断发布页与实图的关系、近似构图和画面质量。在既有项目使用旧版导入器时，提交前自行核对两种方向，旧版只限总量。
3. 将核实过的条目整理成 UTF-8 JSON 数组。下列记录只说明字段，将占位文字替换为本次的实际值；来源入口配置见 [sources.json](../assets/boards/选图审核看板/sources.json)。

```json
[{
  "game": "游戏全名",
  "title": "能识别这套作品的标题",
  "kind": "活动主视觉",
  "group": "网易官方",
  "source": "具体官方发布页的完整 URL",
  "image": "该发布页上对应原图的完整 URL",
  "note": "低角度照亮器物边缘，右侧暗部可承载两行大字",
  "tags": ["横版", "武器", "近景", "金属", "轮廓光"]
}]
```

```powershell
$project = Join-Path $env:USERPROFILE '梦手KV工作区'
python -X utf8 (Join-Path $project '选图审核看板/weekly.py') --input (Join-Path $project '本周候选.json')
```

周批 ID 采用上海时区当周周一的 `weekly-YYYY-MM-DD`。补跑旧批可加 `--week YYYY-MM-DD`。查看 `landscape`、`portrait`、`missingLandscape`、`missingPortrait` 和失败原因，按缺少的方向增补。`quotaMet` 表示横竖配额达成。若历史批次已经占满总量而方向失衡，保留已有记录并报告 `unbalanced`；结案批次保持 `closed`。迁移每周任务时，在已获授权的调度工具中设为上海时间周一 09:00，先核对本项目已有任务。可直接使用下面的任务指令。

```text
按上海时间为本周梦幻西游手游 KV 建立同一个周一选图批次。先读本项目已确认的选图与成品反馈，统计已有横竖数，然后从游戏官方和应用商店编辑渠道寻找不同主视觉，核对原图及具体出处，补齐50套横版和50套竖版。逐套注明借鉴点，导入选图审核看板，核对去重后数量并报告实际横竖数、缺口与失败来源。达到50横50竖或已结案就结束。遇到旧批满100但方向失衡，报告实际差额并保留原记录。保留全部用户审核意见，收录和清理等待用户确认。
```

## 参考图的审核范围

标记“采用、备选、跳过、待审核”，可随手记原因。点“收录与清理”先看预计影响。常规确认收录采用图，清理明确跳过的本地副本，备选和待审核继续保留。若本批只标了备选，等备注保存即可离开，确认键呈灰色是正常状态。只有用户要结案时才勾选“结束整批审核”；结案也会清理余下备选和待审核图，这些项目记为中性。刷新后可从收录图库和审美偏好查到来源与明确意见。

## 成品目录、快速选择及确认

每张成品和附属层使用相同的相对目录和文件主名。发布目录位于项目根的直接子批次内。优先用如 `KV01_暮雪回眸.png` 的稳定文件名；首次进入看板后保持批次名和相对路径稳定。新的同题改稿单列新版本。

```text
梦手KV工作区/
  冬日开屏/
    发布成图/竖版/KV01_暮雪回眸.png
    无字底图/竖版/KV01_暮雪回眸.png
    透明文字/竖版/KV01_暮雪回眸.png
    分层PSD/竖版/KV01_暮雪回眸.psd
    发布文案.xlsx
```

先运行交付检查，再启动或刷新成品看板。运行中的便携版两次扫描至少间隔 30 秒，刚加图时稍等并刷新。下例适用于一批 10 横加 10 竖的分层交付；已确认采用其他配额时改成相应数字。表格由制作方核对编号与文件对应关系。

```powershell
$skill = (Get-Location).Path
$project = Join-Path $env:USERPROFILE '梦手KV工作区'
python -X utf8 (Join-Path $skill 'scripts/check_delivery.py') (Join-Path $project '冬日开屏') --horizontal 10 --vertical 10 --layers
```

- **框选**。点“框选”后拖动，点击可增减单张，Shift 拖动可追加。点“选中通过”或“选中不通过”保存草稿。
- **整页／整列**。“本页全部”作用于当前筛选和分页内可审核的作品，每页最多 20 张。列按钮按当前窗口实际显示的列生效。看清本页范围再操作；“撤销上次批量选择”可撤销最近一次批量标记。
- **确认**。标记和备注自动保存。确认弹窗汇总各批次已标记的待确认决定，包括当前页以外的草稿。核对总数与范围再点“确认执行”。若另一窗口改了草稿，重新核对最新记录。未标记的作品仍可继续审核。
- **收录和清理**。通过项按内容校验后写入知识库；退回项保存编号、决定与备注，按归属核对附属文件后清理。便携版管理该项目内登记的发布 PNG 和同名分层，不扫描清理外部原图或整包 ZIP。问题项按界面提示重试，核验完成后再报释放空间。

便携版默认使用各看板目录内的“数据”以及项目根的“知识库”。选图标签反映值得借鉴的方向，成品备注记录画面是否满足投放需要。下次开工先读已确认意见；一条通过记录能证明用户采用了那张图，具体喜欢哪处以用户说明为准。
