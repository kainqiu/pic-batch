#!/bin/bash
# 打包成 dist/pic_batch.app。请先运行一次 run_mac.command。
cd "$(dirname "$0")" || exit 1
if [ ! -f .venv/ready ]; then
  echo "请先运行一次 run_mac.command，再运行这个脚本。"
  exit 1
fi
.venv/bin/python -m pip install pyinstaller==6.22.3 &&
  .venv/bin/python -m PyInstaller --noconfirm --clean --windowed --name pic_batch main.py || {
    echo "打包失败。"
    exit 1
  }
echo "完成：dist/pic_batch.app"
