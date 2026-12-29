<img src="pic_batch/icon/icon.png" width="128" alt="pic_batch 图标">

# pic_batch

在自己电脑上批量处理照片的小工具，支持 Mac 和 Windows。可以批量旋转、翻转、缩放和转换格式，也可以单张裁切、改大小和调色，导出为 HEIC、JPG 或 PNG。

照片不会上传，也不会改动原图。

作者：EveryThing Studio by Kain

## 准备

- 安装 Python 3.10 到 3.15：https://www.python.org/downloads/ 。在 Mac 上用 Python 3.15 需要 macOS 14 或更新，用 3.10 到 3.14 需要 macOS 13 或更新。
- 下载代码：

  ```
  git clone https://github.com/kainqiu/pic_batch.git
  cd pic_batch
  ```

  也可以在 GitHub 页面点 Code，再点 Download ZIP，然后解压。

第一次运行会联网安装依赖，装在项目里的 `.venv` 文件夹，之后会直接打开。

## 在 Mac 上运行

打开“终端”，进入项目文件夹，输入：

```
bash run_mac.command
```

不熟悉终端的话，可以输入 `bash ` （后面有一个空格），再把 `run_mac.command` 拖进终端窗口，按回车。

## 在 Windows 上运行

双击 `run_windows.bat`。如果出现“Windows 已保护你的电脑”，点“更多信息”，再点“仍要运行”。

## 打包

打包后的程序不需要另外安装 Python。Mac 版只能在 Mac 上打包，Windows 版只能在 Windows 上打包。打包前要先按上面的步骤运行过一次。

### Mac：得到 `pic_batch.app`

```
bash build_mac.command
```

完成后，把 `dist/pic_batch.app` 拖进“应用程序”文件夹，双击就能打开。

- 打包出来的 app 只适合和打包电脑芯片相同的 Mac（Apple 芯片或 Intel）。
- app 没有开发者签名。拿到别的 Mac 上第一次打开会被拦住，需要到“系统设置”的“隐私与安全性”里点“仍要打开”。

### Windows：得到 `pic_batch.exe`

双击 `build_windows.bat`。完成后，双击 `dist\pic_batch\pic_batch.exe` 打开。

要在别的电脑上用，请复制整个 `dist\pic_batch` 文件夹，只复制 exe 是打不开的。

## 怎么用

- **添加**：把图片或文件夹拖进窗口。支持 HEIC、HEIF、JPG、PNG、WebP、TIFF、BMP、GIF、AVIF。动图只取第一帧。
- **选择**：点一下选中一张。按住 Cmd（Windows 上是 Ctrl）再点可以多选，按住 Shift 可以选一段。
- **旋转 / 翻转**：对“全部”或“仅选中”的图片生效，默认是“仅选中”。
- **尺寸**：对所有导出的图片生效。设定宽度、高度、长边或短边，另一边按原比例计算。默认不放大小图。
- **图像大小**：只选中一张时可以打开，单独设定这张的宽、高和分辨率。改过大小的图片不再受上面“尺寸”的影响。
  - “图像大小”是解压后的大小（宽 × 高 × 3 字节），“占用空间”是原文件在硬盘上的大小。
  - 还没改过宽高时，改分辨率不会改变像素，只改变打印尺寸。
  - 用厘米、毫米或英寸设定过宽高之后，再改分辨率会保持打印尺寸，像素跟着变。
- **色彩**：只选中一张时可以打开，调节亮度、对比度、饱和度和色相。
- **裁切**：点“裁切这张”，拖四个角、四条边，或在框内拖动整个框。两个比例框都有数值时，框会保持这个比例。Enter 完成，Esc 取消这次裁切。“取消裁切”会去掉这张图的裁切。
- **导出**：可以选 JPG、PNG 或 HEIC，默认导出到桌面。遇到同名文件会自动加 (1)、(2)，不会覆盖。

## 开发

代码在 `pic_batch/`：`core.py` 处理图片，`window.py` 是主窗口，`preview.py` 是预览和裁切框，`widgets.py` 是小控件和样式。作者和版本号写在 `__init__.py`，图标在 `icon/`，打包设置在 `pic_batch.spec`。

运行测试（Mac）：

```
.venv/bin/python -m pip install pytest
.venv/bin/python -m pytest
```

在 Windows 上，把 `.venv/bin/python` 换成 `.venv\Scripts\python`。
