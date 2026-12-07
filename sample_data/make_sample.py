"""Cut the real legacy files down to a small sample (3 finished products) - by script, not by hand.

    python sample_data/make_sample.py <export_dir> <company_dir>

Writes sample_data/exports and sample_data/company_files with the SAME layout as the real
folders, so the program reads them unchanged. Products 200010-200012 are kept out on purpose:
they are the unseen products used only for evaluation (submission/evaluation.md).
"""
from __future__ import annotations

import re
import shutil
import sys
from pathlib import Path

SAMPLE_PRODUCTS = {"200001", "200003", "200006"}
HERE = Path(__file__).resolve().parent


def strip0(s: str) -> str:
    return s.strip().lstrip("0")


def filter_sap_list(src: Path, dst: Path, keep_row) -> None:
    """Keep page headers; keep data/subtotal lines only for what we keep; fix the '*' counts."""
    out, count_key, counts = [], None, {}
    lines = src.read_text(encoding="utf-8").splitlines()
    for line in lines:
        f = line.split(";")
        if f[0][:1].isdigit():
            if keep_row(f):
                out.append(line)
                counts[f[0]] = counts.get(f[0], 0) + 1
        elif f[0] == "*":
            ref = re.search(r"(\d{6,})", line)
            if ref and keep_row(f, subtotal_for=ref.group(1)):
                if "Vendor" in line:  # vendor subtotal: recount the rows we kept
                    n = counts.get(ref.group(1), 0)
                    if n:
                        f[4] = str(n)
                        out.append(";".join(f))
                else:
                    out.append(line)
        else:
            out.append(line)
    dst.write_text("\r\n".join(out) + "\r\n", encoding="utf-8")


def main(export_dir: Path, company_dir: Path) -> None:
    out_e, out_c = HERE / "exports", HERE / "company_files"
    for p in (out_e, out_c):
        shutil.rmtree(p, ignore_errors=True)
    (out_c / "price_lists").mkdir(parents=True)
    (out_c / "Old Product Bom").mkdir(parents=True)
    out_e.mkdir(parents=True)

    bom = (export_dir / "SAP_EXPORT_BOM.csv").read_text(encoding="utf-8").splitlines()
    items = {strip0(l.split(";")[3]) for l in bom if l[:1].isdigit() and strip0(l.split(";")[0]) in SAMPLE_PRODUCTS}

    def keep_product(f, subtotal_for=None):
        return strip0(subtotal_for or f[0]) in SAMPLE_PRODUCTS

    for name in ("SAP_EXPORT_BOM.csv", "SAP_EXPORT_COSTED_BOM.csv"):
        filter_sap_list(export_dir / name, out_e / name, keep_product)

    def keep_condition(f, subtotal_for=None):
        return True if subtotal_for else strip0(f[2]) in items

    filter_sap_list(export_dir / "SAP_EXPORT_PRICE_CONDITIONS.csv", out_e / "SAP_EXPORT_PRICE_CONDITIONS.csv", keep_condition)

    for name in ("SE16_LFA1.txt", "SE16_TCURR.txt"):
        shutil.copyfile(export_dir / name, out_e / name)
    mara = (export_dir / "SE16_MARA.txt").read_text(encoding="utf-8").splitlines()
    kept = [l for l in mara if not l[:1].isdigit() or strip0(l.split("\t")[0]) in items | SAMPLE_PRODUCTS]
    n = sum(1 for l in kept if l[:1].isdigit())
    kept = [re.sub(r"(Number of entries selected:\s+)\d+", rf"\g<1>{n}", l) for l in kept]
    (out_e / "SE16_MARA.txt").write_text("\r\n".join(kept) + "\r\n", encoding="utf-8")

    for f in (company_dir / "price_lists").glob("PriceList_*.xlsx"):
        if f.name.split("_")[1] in items:
            shutil.copyfile(f, out_c / "price_lists" / f.name)
    for f in (company_dir / "Old Product Bom").glob("OldBOM_*.xlsx"):
        if f.name.split("_")[2] in SAMPLE_PRODUCTS:
            shutil.copyfile(f, out_c / "Old Product Bom" / f.name)
    print(f"sample written: {len(SAMPLE_PRODUCTS)} products, {len(items)} items")


if __name__ == "__main__":
    if len(sys.argv) != 3:
        sys.exit(__doc__)
    main(Path(sys.argv[1]), Path(sys.argv[2]))
