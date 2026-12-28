#!/bin/bash
# 在 Mac 上运行。第一次会自动安装依赖。
cd "$(dirname "$0")" || exit 1
PY=""
for candidate in python3.14 python3.13 python3.12 python3.11 python3.10 python3.15 python3 \
    /usr/local/bin/python3 /opt/homebrew/bin/python3; do
  if command -v "$candidate" >/dev/null 2>&1 &&
     "$candidate" -c 'import sys; sys.exit(not (3, 10) <= sys.version_info[:2] <= (3, 15))' 2>/dev/null; then
    PY="$candidate"
    break
  fi
done
if [ -z "$PY" ]; then
  echo "没有找到合适的 Python（需要 3.10 到 3.15）。请先从 https://www.python.org/downloads/ 安装。"
  read -r -p "按回车键关闭"
  exit 1
fi
if [ ! -f .venv/ready ]; then
  echo "第一次运行，正在安装依赖，请稍等…"
  "$PY" -m venv --clear .venv && .venv/bin/python -m pip install -r requirements.txt && touch .venv/ready || {
    echo "安装失败，请把上面的文字发给我。"
    read -r -p "按回车键关闭"
    exit 1
  }
fi
exec .venv/bin/python main.py
