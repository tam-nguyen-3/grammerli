"""Explicitly download the official CoNLL-2014 test data and build its M2 scorer."""

import hashlib
import io
import json
import shutil
import subprocess
import tarfile
import urllib.request
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
ASSETS = ROOT / "data/conll2014"
IMAGE = "grammerli-m2scorer:3.2"
BASE = "python@sha256:6c1ffdff499e29ea663e6e67c9b6b9a3b401d554d2c9f061f9a45344e3992363"
CHECKSUMS = {
    "test": "d45784ef928b47521d2fb30f4fa24e59d316357f1567eae922ce02560ba6cf04",
    "scorer": "90745075f01f9e326ea3556d592aec5de7e5da8c69426b880724b911b117d926",
}
PUNKT_CHECKSUMS = {
    "abbrev_types.txt": "92a3e070f43d9b4c5534758ca40ad7343b04e7e29bfe0c2eb658a39445a4f779",
    "collocations.tab": "8e2da1225e4dd2cc9dba261ee231ccb134859e21b46006e7f472c5ee269af0cf",
    "ortho_context.tab": "4bbcca25ed3d3f06c02402abf8419b9f033b8adc06e7b482eca4e45f81a5dc4c",
    "sent_starters.txt": "f3f8535483e1dba487241b764945168123bca3209a9645e59acd1225dc76edac",
}
URLS = {
    "test": "https://www.comp.nus.edu.sg/~nlp/conll14st/conll14st-test-data.tar.gz",
    "scorer": "https://www.comp.nus.edu.sg/~nlp/sw/m2scorer.tar.gz",
}


def sha256(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def command(args: list[str]) -> str:
    return subprocess.run(args, check=True, text=True, stdout=subprocess.PIPE).stdout.strip()


def main() -> None:
    command(["docker", "info", "--format", "{{.OSType}}"])
    ASSETS.mkdir(parents=True, exist_ok=True)
    manifest_path = ASSETS / "assets.json"
    previous = json.loads(manifest_path.read_text()) if manifest_path.exists() else {}
    archives = {}
    for name, url in URLS.items():
        path = ASSETS / (name + ".tar.gz")
        if not path.exists():
            with urllib.request.urlopen(url, timeout=60) as response:
                data = response.read()
            # Check the archive before persisting it; extract only regular files/directories.
            with tarfile.open(fileobj=io.BytesIO(data)) as archive:
                archive.getmembers()
            path.write_bytes(data)
        checksum = sha256(path)
        if checksum != CHECKSUMS[name]:
            raise ValueError("Unexpected official archive checksum: " + str(path))
        old = previous.get("archives", {}).get(name)
        if old and old["sha256"] != checksum:
            raise ValueError("Archive changed: " + str(path))
        archives[name] = {"url": url, "sha256": checksum}
        with tarfile.open(path) as archive:
            members = [m for m in archive.getmembers() if m.isfile() or m.isdir()]
            archive.extractall(ASSETS, members=members, filter="data")
    import nltk

    punkt = ASSETS / "nltk_data/tokenizers/punkt_tab/english"
    if not all((punkt / name).exists() for name in PUNKT_CHECKSUMS):
        nltk.download("punkt_tab", download_dir=str(ASSETS / "nltk_data"), raise_on_error=True)
    if any(sha256(punkt / name) != checksum for name, checksum in PUNKT_CHECKSUMS.items()):
        raise ValueError("Unexpected English Punkt data; restore the pinned tokenizer resources")
    scorer = ASSETS / "m2scorer"
    if not (scorer / "README").read_text().startswith("Release 3.2"):
        raise ValueError("Expected official M2 scorer Release 3.2")
    gold = ASSETS / "conll14st-test-data/noalt/official-2014.combined.m2"
    if sum(line.startswith("S ") for line in gold.read_text().splitlines()) != 1312:
        raise ValueError("Expected 1,312 CoNLL-2014 test sentences")
    base = previous.get("base_image", BASE)
    command(["docker", "pull", base])
    base_digest = json.loads(command(["docker", "image", "inspect", base]))[0]["RepoDigests"][0]
    shutil.copyfile(ROOT / "scripts/conll2014/Dockerfile", ASSETS / "Dockerfile")
    command(["docker", "build", "--provenance=false", "--build-arg", "BASE_IMAGE=" + base_digest,
             "-t", IMAGE, str(ASSETS)])
    image_id = json.loads(command(["docker", "image", "inspect", IMAGE]))[0]["Id"]
    manifest = {"archives": archives, "base_image": base_digest, "image_id": image_id,
                "punkt_sha256": PUNKT_CHECKSUMS, "gold_sha256": sha256(gold), "scorer_version": "3.2",
                "dockerfile_sha256": sha256(ASSETS / "Dockerfile")}
    manifest_path.write_text(json.dumps(manifest, indent=2) + "\n")
    print("Ready: " + str(gold))
    print("Scorer image: " + image_id)


if __name__ == "__main__":
    main()
