# /// script
# requires-python = ">=3.11"
# dependencies = ["fonttools[woff]>=4.50"]
# ///
"""Build a digits-only companion to Schibsted Grotesk whose 0-9 are the tabular (equal-width) forms.

Schibsted's `tnum` feature also widens , . : ; % #, so switching it on for whole elements spaces "$2,400.00"
apart. Instead the stylesheet stacks this tiny font (unicode-range 0-9) in front of Schibsted: digits line up
in columns and punctuation keeps its natural spacing. Re-run after upgrading @fontsource-variable/schibsted-grotesk:

    uv run scripts/make_tabular_figures.py
"""
from pathlib import Path

from fontTools import subset
from fontTools.ttLib import TTFont

ROOT = Path(__file__).resolve().parent.parent
SRC = ROOT / "web/node_modules/@fontsource-variable/schibsted-grotesk/files/schibsted-grotesk-latin-wght-normal.woff2"
OUT = ROOT / "web/src/fonts/schibsted-grotesk-tabular-digits.woff2"
DIGITS = [ord(c) for c in "0123456789"]


def tnum_mapping(font: TTFont) -> dict[str, str]:
    gsub = font["GSUB"].table
    out: dict[str, str] = {}
    for rec in gsub.FeatureList.FeatureRecord:
        if rec.FeatureTag != "tnum":
            continue
        for i in rec.Feature.LookupListIndex:
            for st in gsub.LookupList.Lookup[i].SubTable:
                st = getattr(st, "ExtSubTable", st)
                out.update(getattr(st, "mapping", {}))
    return out


def main() -> None:
    font = TTFont(SRC)
    tab = tnum_mapping(font)
    for table in font["cmap"].tables:
        if table.isUnicode():
            for cp in DIGITS:
                if cp in table.cmap and table.cmap[cp] in tab:
                    table.cmap[cp] = tab[table.cmap[cp]]
    opts = subset.Options()
    opts.flavor = "woff2"
    opts.layout_features = []  # the remapped digits need no features
    opts.notdef_outline = True
    sub = subset.Subsetter(opts)
    sub.populate(unicodes=DIGITS)
    sub.subset(font)
    OUT.parent.mkdir(parents=True, exist_ok=True)
    font.flavor = "woff2"
    font.save(OUT)
    widths = {font["hmtx"][font.getBestCmap()[cp]][0] for cp in DIGITS}
    assert len(widths) == 1, f"digits are not equal width: {widths}"
    print(f"wrote {OUT.relative_to(ROOT)} ({OUT.stat().st_size} bytes, digit advance {widths.pop()})")


if __name__ == "__main__":
    main()
