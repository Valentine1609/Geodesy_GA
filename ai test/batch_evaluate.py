"""Evaluate each design and export one experiment per row in an Excel-friendly CSV."""
import argparse
import json
from pathlib import Path
import numpy as np
from evaluate import read_json, evaluate
from report_csv import row_from_result, write_rows


def main():
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument("scene",type=Path)
    p.add_argument("responses",type=Path)
    p.add_argument("--mode",choices=("2d","3d"),required=True)
    p.add_argument("--visibility",choices=("mask","verified"),default="mask")
    p.add_argument("--station-pairs",choices=("source","visible"),default="visible")
    p.add_argument("--out",type=Path,default=Path("results"))
    p.add_argument("--matrix",action="store_true",help="also export raw normal matrices")
    args=p.parse_args()
    scene=read_json(args.scene)
    files=sorted(args.responses.glob("*.json"))
    if not files:
        p.error("No .json response files found. Use one design file per run.")
    args.out.mkdir(parents=True,exist_ok=True)
    rows=[]
    for path in files:
        try:
            d,n=evaluate(scene,read_json(path),args.mode,args.visibility,args.station_pairs)
            row=row_from_result(path.stem,d)
            base=args.out/path.stem
            Path(str(base)+".result.json").write_text(json.dumps(d,ensure_ascii=False,allow_nan=False,indent=2)+"\n",encoding="utf-8")
            if args.matrix:
                np.savetxt(str(base)+".N.csv",n,delimiter=",",fmt="%.17g")
        except (ValueError, TypeError, KeyError, OSError, AttributeError, IndexError, np.linalg.LinAlgError) as e:
            row=dict(design=path.stem,mode=args.mode.upper(),planning="Ошибка расчета",
                     issues=f"{type(e).__name__}: {e}")
            (args.out/(path.stem+".error.json")).write_text(json.dumps(row,ensure_ascii=False,indent=2)+"\n",encoding="utf-8")
        rows.append(row)
        print(f"{path.name}: {row['planning']}")
    write_rows(args.out/"summary.csv",rows)
    print(f"CSV: {args.out/'summary.csv'}")

if __name__=="__main__":
    main()
