"""Makes words.bin out of a word model. You do not need this for the guide.

    python shop/make_words.py <folder with model.safetensors and tokenizer.json>

words.bin holds, in this order:
    a line of text with the number of words and the numbers per word
    the words, one per line
    for each word: a float (4 bytes) and one signed byte per number

A vector is float * bytes. Where the numbers come from is in words.md.
"""
import json
import struct
import sys
from array import array
from pathlib import Path


def main(folder):
    data = (Path(folder) / "model.safetensors").read_bytes()
    size, = struct.unpack("<Q", data[:8])
    about = {name: part for name, part in json.loads(data[8:8 + size]).items() if name != "__metadata__"}
    (part,) = about.values()
    count, width = part["shape"]
    assert part["dtype"] == "F32"
    first, last = part["data_offsets"]
    numbers = array("f", data[8 + size + first:8 + size + last])
    if sys.byteorder == "big":
        numbers.byteswap()
    vocabulary = json.loads((Path(folder) / "tokenizer.json").read_text(encoding="utf-8"))["model"]["vocab"]
    words = sorted(vocabulary, key=vocabulary.get)
    assert len(words) == count
    rows = []
    for i in range(count):
        row = numbers[i * width:(i + 1) * width]
        scale = max(map(abs, row)) / 127 or 1.0
        rows.append(struct.pack(f"!f{width}b", scale, *(round(x / scale) for x in row)))
    target = Path(__file__).with_name("words.bin")
    target.write_bytes(f"{count} {width}\n".encode() + "\n".join(words).encode() + b"\n" + b"".join(rows))
    print(f"{target}: {count} words, {target.stat().st_size} bytes")


if __name__ == "__main__":
    main(sys.argv[1])
