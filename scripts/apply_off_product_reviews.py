"""Apply product identity reviews to a bulk staging database."""
import argparse
import json
from pathlib import Path
import sqlite3


def apply(index,reviews):
    expected=json.loads(reviews.read_text())
    with sqlite3.connect(index) as db:
        with db:
            for row in expected:
                count=db.execute("UPDATE products SET reviewed=1, ingredient_mapping_status='reviewed' "
                                 "WHERE gtin=? AND ingredient_id=? AND product_name=? "
                                 "AND ingredient_mapping_status IN ('category_candidate','reviewed')",
                                 (row["gtin"],row["ingredient_id"],row["product_name"])).rowcount
                if count!=1:
                    raise ValueError(f'Product evidence mismatch {row["gtin"]}')
        state=dict(db.execute("SELECT ingredient_mapping_status,COUNT(*) FROM products GROUP BY ingredient_mapping_status"))
        assert db.execute("PRAGMA quick_check").fetchone()==("ok",)
    summary=index.with_suffix(".summary.json")
    report=json.loads(summary.read_text())
    report["counts"].update(state)
    report["reviewed_product_identity_count"]=len(expected)
    summary.write_text(json.dumps(report,indent=2)+"\n")
    print(state)


if __name__=="__main__":
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument("index",type=Path)
    parser.add_argument("reviews",type=Path)
    args=parser.parse_args()
    apply(args.index,args.reviews)
