"""Check kept CDSE files against the downloads record: size and sha3-256 multihash."""
import hashlib, json, os, sys
from wetland_change.sources.cdse.download import parse_multihash
rec, root = sys.argv[1], sys.argv[2]
d = json.load(open(rec))
bad, ok = [], 0
for item in d["items"]:
    for f in item["files"]:
        p = os.path.join(root, f["local_path"])
        if not os.path.isfile(p):
            bad.append((item["item_id"], f["asset_key"], "missing")); continue
        size = os.path.getsize(p)
        if size != f["size"]:
            bad.append((item["item_id"], f["asset_key"], f"size {size} != {f['size']}")); continue
        mh = parse_multihash(f["checksum"])
        assert f["algorithm"] == "sha3-256" and mh.code in (0x16, 0xD5), f
        h = hashlib.sha3_256()
        with open(p, "rb") as fh:
            for chunk in iter(lambda: fh.read(8 << 20), b""):
                h.update(chunk)
        if h.digest() != mh.digest:
            bad.append((item["item_id"], f["asset_key"], "checksum mismatch")); continue
        ok += 1
print(f"items {len(d['items'])} files_ok {ok} bad {len(bad)}")
for b in bad: print("BAD", *b)
sys.exit(1 if bad else 0)
