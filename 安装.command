#!/bin/bash
# Install the reviewed skill in the current user's Codex skill directory.
set -e

fail() {
    printf '安装未完成：%s\n' "$*" >&2
    exit 1
}

source_dir=$(cd -P "$(dirname "$0")" && pwd)
: "${HOME:?请在自己的 Mac 用户账户内运行此安装器}"
skills_dir="$HOME/.agents/skills"
skill_name=dream-kv-workflow
target="$skills_dir/$skill_name"

original=(
    SKILL.md .gitignore agents/openai.yaml
    references/boards.md references/production.md
    scripts/check_delivery.py scripts/setup_boards.py
    assets/boards/选图审核看板/collect.py
    assets/boards/选图审核看板/engine.py
    assets/boards/选图审核看板/index.html
    assets/boards/选图审核看板/sources.json
    assets/boards/选图审核看板/weekly.py
    assets/boards/选图审核看板/打开选图看板.ps1
    assets/boards/成品审核看板/batch-columns.js
    assets/boards/成品审核看板/batch-select.js
    assets/boards/成品审核看板/index.html
    assets/boards/成品审核看板/inventory.py
    assets/boards/成品审核看板/kbstore.py
    assets/boards/成品审核看板/review.py
    assets/boards/成品审核看板/server.py
    assets/boards/成品审核看板/打开成品看板.ps1
)
mac=(安装.command 打开看板.command scripts/macos_start.py Mac使用说明.md)
files=("${original[@]}" "${mac[@]}")

# Check all components under the given root before reading or adding a file.
check_path() {
    local root=$1 relative=$2
    while :; do
        [ ! -L "$root/$relative" ] || fail "发现链接，请核对后重试：$root/$relative"
        case "$relative" in */*) relative=${relative%/*} ;; *) return 0 ;; esac
    done
}

for name in "${files[@]}"; do
    check_path "$source_dir" "$name"
    [ -f "$source_dir/$name" ] && [ -r "$source_dir/$name" ] ||
        fail "发行文件缺失或不可读：$name。请完整解压 ZIP 后重试。"
done
mkdir -p "$skills_dir"
[ ! -L "$target" ] || fail "安装位置已经是链接，请先核对：$target"

stage=''
cleanup() {
    if [ -n "$stage" ] && [ -d "$stage" ]; then
        case "$stage" in "$skills_dir"/.dream-kv-workflow.stage.*) rm -rf -- "$stage" ;; esac
    fi
}
trap cleanup EXIT
trap 'exit 130' INT
trap 'exit 143' TERM

stage_files() {
    stage=$(mktemp -d "$skills_dir/.dream-kv-workflow.stage.XXXXXXXX")
    mkdir "$stage/$skill_name"
    local name
    for name in "$@"; do
        local dest="$stage/$skill_name/$name"
        mkdir -p "$(dirname "$dest")"
        cp "$source_dir/$name" "$dest"
        case "$name" in *.command) chmod 755 "$dest" ;; *) chmod 644 "$dest" ;; esac
        cmp -s "$source_dir/$name" "$dest" || fail "复制校验失败：$name"
    done
}

if [ ! -e "$target" ]; then
    stage_files "${files[@]}"
    # Same filesystem and basename: publish the complete directory into its parent.
    mv -n "$stage/$skill_name" "$skills_dir/"
    [ ! -d "$stage/$skill_name" ] || fail "另一项安装占用了目标，请重新运行以检查结果。"
    printf '已安装梦手 KV Skill。\n'
else
    [ -d "$target" ] || fail "安装位置已有同名文件：$target"
    for name in "${original[@]}"; do
        check_path "$target" "$name"
        [ -f "$target/$name" ] && cmp -s "$source_dir/$name" "$target/$name" ||
            fail "已有版本的 $name 与发行包不同。请先将现有 Skill 目录备份到其他位置，再重新运行。现有文件保留在 $target"
    done
    missing=()
    for name in "${mac[@]}"; do
        check_path "$target" "$name"
        if [ -e "$target/$name" ]; then
            [ -f "$target/$name" ] && cmp -s "$source_dir/$name" "$target/$name" ||
                fail "现有 Mac 文件与发行包不同：$name。请先备份现有目录。"
        else
            missing+=("$name")
        fi
    done
    if [ "${#missing[@]}" -gt 0 ]; then
        stage_files "${missing[@]}"
        for name in "${missing[@]}"; do
            # A hard link publishes a complete file and refuses to overwrite an existing one.
            ln "$stage/$skill_name/$name" "$target/$name" ||
                { cmp -s "$source_dir/$name" "$target/$name" || fail "无法添加 $name，请检查目录权限后重试。"; }
        done
        printf '已为原版 Skill 补齐 Mac 文件。\n'
    else
        printf '已安装相同版本。\n'
    fi
fi

for name in 安装.command 打开看板.command; do
    [ -x "$target/$name" ] || chmod u+x "$target/$name"
    [ -x "$target/$name" ] || fail "启动文件缺少执行权限：$target/$name"
done
printf 'Skill 位置：%s\n在 Codex 中新开一个对话，输入 $dream-kv-workflow 即可使用。\n打开本地看板可双击「打开看板.command」，或在终端执行：\n' "$target"
printf 'bash %q\n' "$target/打开看板.command"
