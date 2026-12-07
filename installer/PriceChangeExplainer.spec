# PyInstaller spec - run from the repository root:  pyinstaller installer/PriceChangeExplainer.spec
# Bundles Python and all libraries; the prompts, the page and the small sample data go inside.
# NOT inside: .env, keys, logs, tests, the full company data.
from pathlib import Path
root = Path(SPECPATH).parent

a = Analysis(
    [str(root / "src" / "launcher.py")],
    pathex=[str(root / "src")],
    datas=[
        (str(root / "src" / "pcx" / "static"), "pcx/static"),
        (str(root / "prompts"), "prompts"),
        (str(root / "sample_data" / "exports"), "sample_data/exports"),
        (str(root / "sample_data" / "company_files"), "sample_data/company_files"),
    ],
    hiddenimports=["uvicorn.logging", "uvicorn.loops.auto", "uvicorn.protocols.http.auto",
                   "uvicorn.protocols.websockets.auto", "uvicorn.lifespan.on"],
    excludes=["pytest", "pandas", "numpy", "matplotlib"],
)
pyz = PYZ(a.pure)
exe = EXE(pyz, a.scripts, [], exclude_binaries=True, name="PriceChangeExplainer",
          console=True, icon=None)
coll = COLLECT(exe, a.binaries, a.datas, name="PriceChangeExplainer")
