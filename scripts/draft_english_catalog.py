"""Generate offline English drafts. Run in an isolated translation environment."""
import argparse
import json
from pathlib import Path
import re
import sqlite3

HAN = re.compile(r"[\u3400-\u9fff]")
FIELDS = {
    "ingredient_names": ("name",), "dish_names": ("name",), "recipe_variant_names": ("name",),
    "recipe_step_texts": ("instruction", "tips"), "recipe_ingredient_texts": ("quantity_text", "notes"),
}


def plain(text):
    text = re.sub(r"!?\[([^\]]*)\]\((?:https?://|\.{0,2}/)[^\s)]+\)", r"\1", text)
    text = re.sub(r"https?://[^\s）)]+", "", text)
    return text.replace("**", "").replace("`", "").strip()


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("database", type=Path)
    parser.add_argument("model", type=Path)
    parser.add_argument("output", type=Path)
    args = parser.parse_args()
    import ctranslate2
    from sacremoses import MosesDetokenizer
    from sentencepiece import SentencePieceProcessor

    source = SentencePieceProcessor(model_file=str(args.model / "source.spm"))
    target = SentencePieceProcessor(model_file=str(args.model / "target.spm"))
    translator = ctranslate2.Translator(str(args.model), device="cpu", compute_type="int8",
                                        inter_threads=2, intra_threads=1)
    detokenize = MosesDetokenizer(lang="en").detokenize
    completed = set()
    if args.output.exists():
        with args.output.open() as stream:
            completed.update(json.loads(row)[0] for row in stream)
    phrases = {}
    with sqlite3.connect(args.database.resolve().as_uri() + "?mode=ro", uri=True) as db:
        for table, columns in FIELDS.items():
            for column in columns:
                query = f"SELECT DISTINCT {column} FROM {table} WHERE locale='zh-CN' AND {column} IS NOT NULL"
                for text, in db.execute(query):
                    if HAN.search(text) and text not in completed:
                        phrases[text] = plain(text)

    # Batch by length, keeping each original key for traceability.
    ordered = sorted(phrases, key=lambda key: (len(phrases[key]), key))
    tokens = [source.encode(phrases[key], out_type=str) + ["</s>"] for key in ordered]
    with args.output.open("a") as stream:
        for start in range(0, len(tokens), 128):
            batch = tokens[start:start + 128]
            results = translator.translate_batch(batch, batch_type="examples", max_batch_size=16,
                                                 beam_size=2, max_decoding_length=280,
                                                 repetition_penalty=1.1)
            for key, result in zip(ordered[start:start + 128], results, strict=True):
                value = detokenize(target.decode(result.hypotheses[0]).split()).strip()
                stream.write(json.dumps([key, value], ensure_ascii=False) + "\n")
            stream.flush()
            print(f"{min(start + 128, len(tokens))}/{len(tokens)}", flush=True)


if __name__ == "__main__":
    main()
