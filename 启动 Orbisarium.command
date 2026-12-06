#!/bin/zsh
# macOS Finder 双击一键启动 Orbisarium（首次自动配环境并打开浏览器）
set -u
ROOT="${0:A:h}"
cd "$ROOT" || exit 1
"$ROOT/orbi-run" "$@"
STATUS=$?
if [[ $STATUS -ne 0 ]]; then
  echo ""
  echo "[Orbisarium] 启动遇到问题（退出码 $STATUS）。按回车键关闭窗口..."
  read -r
fi
exit $STATUS
