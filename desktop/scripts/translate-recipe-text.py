"""Populate the optional build-time Chinese text cache using a local Marian model."""

import argparse
import json
from pathlib import Path

import ctranslate2
import sentencepiece
from opencc import OpenCC


def read_rows(path):
    with path.open(encoding="utf-8") as stream:
        return [json.loads(row) for row in stream if row.strip()]


def main():
    arguments = argparse.ArgumentParser()
    arguments.add_argument("source_dir", type=Path)
    arguments.add_argument("sentencepiece_dir", type=Path, help="Pinned opus-mt-en-zh snapshot")
    arguments.add_argument("ct2_model_dir", type=Path, help="CTranslate2 INT8 conversion of the pinned model")
    args = arguments.parse_args()
    output = args.source_dir / "zh-translations.jsonl"
    previous = dict(read_rows(output)) if output.exists() else {}
    sources = read_rows(args.source_dir / "en.jsonl")
    needed = list(dict.fromkeys(text for row in sources for text in (
        row["name"], *(item["name"] for item in row["ingredients"]),
        *(item.get("note") or "" for item in row["ingredients"]), *row["steps"]
    ) if text and text not in previous))
    source = sentencepiece.SentencePieceProcessor(model_file=str(args.sentencepiece_dir / "source.spm"))
    target = sentencepiece.SentencePieceProcessor(model_file=str(args.sentencepiece_dir / "target.spm"))
    converter = OpenCC("t2s")
    translator = ctranslate2.Translator(str(args.ct2_model_dir), device="cpu", compute_type="int8",
                                       intra_threads=4, inter_threads=3)
    with output.open("a", encoding="utf-8") as stream:
        for start in range(0, len(needed), 260):
            lines = needed[start:start + 260]
            batch = [source.encode(line, out_type=str) + ["</s>"] for line in lines]
            replies = translator.translate_batch(batch, beam_size=1, max_batch_size=1000, batch_type="tokens",
                                                  max_input_length=175, max_decoding_length=160)
            for line, reply in zip(lines, replies):
                tokens = [token for token in reply.hypotheses[0] if token not in {"</s>", "<pad>"}]
                chinese = converter.convert(target.decode(tokens)).strip()
                stream.write(json.dumps([line, chinese], ensure_ascii=False) + "\n")
            stream.flush()
    print(f"Processed {len(needed)} source strings")


if __name__ == "__main__":
    main()
