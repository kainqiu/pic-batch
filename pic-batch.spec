# PyInstaller settings, used by build_mac.command and build_windows.bat.
import os
import sys

CODE = os.path.join(SPECPATH, "pic-batch")
sys.path.insert(0, CODE)
from about import AUTHOR, __version__

windows = sys.platform == "win32"
mac = sys.platform == "darwin"
version = None
if windows:  # shown under Properties > Details of the exe
    from PyInstaller.utils.win32.versioninfo import (
        FixedFileInfo, StringFileInfo, StringStruct, StringTable, VarFileInfo, VarStruct, VSVersionInfo,
    )
    numbers = tuple(int(n) for n in (__version__ + ".0.0.0").split(".")[:4])
    version = VSVersionInfo(
        ffi=FixedFileInfo(filevers=numbers, prodvers=numbers),
        kids=[
            StringFileInfo([StringTable("080404B0", [
                StringStruct("CompanyName", AUTHOR),
                StringStruct("FileDescription", "pic-batch"),
                StringStruct("FileVersion", __version__),
                StringStruct("InternalName", "pic-batch"),
                StringStruct("LegalCopyright", AUTHOR),
                StringStruct("OriginalFilename", "pic-batch.exe"),
                StringStruct("ProductName", "pic-batch"),
                StringStruct("ProductVersion", __version__),
            ])]),
            VarFileInfo([VarStruct("Translation", [0x0804, 1200])]),
        ])

a = Analysis(["main.py"], pathex=[CODE], datas=[("pic-batch/icon/icon.*", "pic-batch/icon")])
exe = EXE(
    PYZ(a.pure), a.scripts, exclude_binaries=True, name="pic-batch", console=False, version=version,
    icon="pic-batch/icon/icon.ico" if windows else "pic-batch/icon/icon.icns" if mac else None)
files = COLLECT(exe, a.binaries, a.datas, name="pic-batch")
if mac:
    app = BUNDLE(
        files, name="pic-batch.app", icon="pic-batch/icon/icon.icns", version=__version__,
        info_plist={
            "CFBundleVersion": __version__,
            "NSHumanReadableCopyright": AUTHOR,
            "NSHighResolutionCapable": True,
        })
