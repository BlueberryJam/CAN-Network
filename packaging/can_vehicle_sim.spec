# -*- mode: python ; coding: utf-8 -*-

from pathlib import Path

spec_path = Path(SPECPATH).resolve()
root = spec_path.parent if spec_path.name == "packaging" else spec_path.parent.parent

a = Analysis(
    [str(root / "src" / "can_vehicle_sim" / "gui.py")],
    pathex=[str(root / "src")],
    binaries=[],
    datas=[
        (str(root / "dbc"), "dbc"),
        (str(root / "config"), "config"),
    ],
    hiddenimports=["can.interfaces.kvaser"],
    hookspath=[],
    hooksconfig={},
    runtime_hooks=[],
    excludes=[
        "pandas",
        "numpy",
        "matplotlib",
        "scipy",
        "jinja2",
        "lxml",
    ],
    noarchive=False,
)
pyz = PYZ(a.pure)

exe = EXE(
    pyz,
    a.scripts,
    [],
    exclude_binaries=True,
    name="CANVehicleSim",
    debug=False,
    bootloader_ignore_signals=False,
    strip=False,
    upx=True,
    console=False,
    disable_windowed_traceback=False,
    argv_emulation=False,
    target_arch=None,
    codesign_identity=None,
    entitlements_file=None,
)

coll = COLLECT(
    exe,
    a.binaries,
    a.datas,
    strip=False,
    upx=True,
    upx_exclude=[],
    name="CANVehicleSim",
)
