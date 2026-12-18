"""Fetch pinned model files into a Docker volume, never the source tree."""
import hashlib
import shutil
import time
import urllib.request
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

MODELS = {
    "e5": ("intfloat/multilingual-e5-small/resolve/614241f622f53c4eeff9890bdc4f31cfecc418b3/onnx/model_qint8_avx512_vnni.onnx",
           "dd476dd0c2514e9b9be83aeb3853fac0763e0bdf4a71645407587d77c48a2d88"),
    "tokenizer": ("intfloat/multilingual-e5-small/resolve/614241f622f53c4eeff9890bdc4f31cfecc418b3/tokenizer.json",
                  "0b44a9d7b51c3c62626640cda0e2c2f70fdacdc25bbbd68038369d14ebdf4c39"),
    "writer": ("Qwen/Qwen2.5-1.5B-Instruct-GGUF/resolve/91cad51170dc346986eccefdc2dd33a9da36ead9/qwen2.5-1.5b-instruct-q4_k_m.gguf",
               "6a1a2eb6d15622bf3c96857206351ba97e1af16c30d7a74ee38970e434e9407e"),
    "embed": ("second-state/All-MiniLM-L6-v2-Embedding-GGUF/resolve/544f204f2eaa2d71361ffc74d6df7170285b286a/all-MiniLM-L6-v2-ggml-model-f16.gguf",
              "797b70c4edf85907fe0a49eb85811256f65fa0f7bf52166b147fd16be2be4662"),
    "selector": ("bartowski/SmolLM2-135M-Instruct-GGUF/resolve/09816acd5d99df7be770d85ea30822623dab342c/SmolLM2-135M-Instruct-Q4_K_M.gguf",
             "2e8040ceae7815abe0dcb3540b9995eaa1fa0d2ca9e797d0a635ae4433c68c2d"),
}


def valid(path, sha):
    if not path.exists():
        return False
    with path.open("rb") as f:
        return hashlib.file_digest(f, "sha256").hexdigest() == sha


SIZES = {"e5": 118346824, "tokenizer": 17082730, "embed": 45949216, "selector": 105454432, "writer": 1117320736}
BLOCK = 2**21


def block(args):
    name, start = args
    end = min(start+BLOCK, SIZES[name])-1
    dst = Path(f"/models/{name}.{start}")
    if dst.exists() and dst.stat().st_size == end-start+1:
        return dst
    for attempt in range(6):
        try:
            url = "https://huggingface.co/"+MODELS[name][0]+"?download=true"
            req = urllib.request.Request(url, headers={"Range":f"bytes={start}-{end}"})
            with urllib.request.urlopen(req, timeout=100) as response:
                if response.status != 206:
                    raise ValueError("Range unavailable")
                data = response.read()
                if len(data) != end-start+1:
                    raise ValueError("Incomplete block")
                dst.write_bytes(data)
                return dst
        except Exception as exc:
            print(name, start, type(exc).__name__, getattr(exc,"code",""), flush=True)
            if attempt == 5:
                raise
            time.sleep(2**attempt)


def fetch(name):
    sha = MODELS[name][1]
    target = Path("/models") / (name+{"e5":".onnx","tokenizer":".json"}.get(name,".gguf"))
    part = target.with_suffix(".part")
    if valid(target, sha):
        return
    with ThreadPoolExecutor(12) as pool:
        paths = list(pool.map(block, [(name,start) for start in range(0,SIZES[name],BLOCK)]))
    with part.open("wb") as file:
        for path in paths:
            with path.open("rb") as src:
                shutil.copyfileobj(src, file)
    for path in paths:
        path.unlink()
    if not valid(part, sha):
        raise ValueError("Invalid checksum")
    part.replace(target)
    print(name, "verified", flush=True)


if __name__ == "__main__":
    for name in MODELS:
        fetch(name)
