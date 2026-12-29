# PyInstaller settings, used by build_mac.command and build_windows.bat.
import sys

sys.path.insert(0, SPECPATH)
from pic_batch import AUTHOR, __version__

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
                StringStruct("FileDescription", "pic_batch"),
                StringStruct("FileVersion", __version__),
                StringStruct("InternalName", "pic_batch"),
                StringStruct("LegalCopyright", AUTHOR),
                StringStruct("OriginalFilename", "pic_batch.exe"),
                StringStruct("ProductName", "pic_batch"),
                StringStruct("ProductVersion", __version__),
            ])]),
            VarFileInfo([VarStruct("Translation", [0x0804, 1200])]),
        ])

a = Analysis(["main.py"], datas=[("pic_batch/icon/icon.*", "pic_batch/icon")])
exe = EXE(
    PYZ(a.pure), a.scripts, exclude_binaries=True, name="pic_batch", console=False, version=version,
    icon="pic_batch/icon/icon.ico" if windows else "pic_batch/icon/icon.icns" if mac else None)
files = COLLECT(exe, a.binaries, a.datas, name="pic_batch")
if mac:
    app = BUNDLE(
        files, name="pic_batch.app", icon="pic_batch/icon/icon.icns", version=__version__,
        info_plist={
            "CFBundleVersion": __version__,
            "NSHumanReadableCopyright": AUTHOR,
            "NSHighResolutionCapable": True,
        })
