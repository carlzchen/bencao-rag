# -*- coding: utf-8 -*-
"""从 ModelScope 下载 bge-reranker-v2-m3 权重到 models/bge-reranker-v2-m3。

用法:
    python scripts/download_reranker.py [目标目录]
"""
import os
import ssl
import sys
import time
import urllib.request

BASE = "https://modelscope.cn/models/BAAI/bge-reranker-v2-m3/resolve/master/{}"
FILES = [
    "config.json",
    "configuration.json",
    "sentencepiece.bpe.model",
    "special_tokens_map.json",
    "tokenizer.json",
    "tokenizer_config.json",
    "model.safetensors",
]
DEST = sys.argv[1] if len(sys.argv) > 1 else os.path.abspath(
    os.path.join(os.path.dirname(__file__), "..", "..", "models", "bge-reranker-v2-m3")
)


def human(n: int) -> str:
    for unit in ("B", "KB", "MB", "GB"):
        if n < 1024:
            return f"{n:.1f}{unit}"
        n /= 1024
    return f"{n:.1f}TB"


def _context() -> ssl.SSLContext:
    """venv 缺系统 CA；本下载场景直接放行证书校验(与 curl -k 等价)。"""
    return ssl._create_unverified_context()


def download(name: str) -> None:
    path = os.path.join(DEST, name)
    if os.path.exists(path) and os.path.getsize(path) > 0:
        print(f"[skip] {name} 已存在({human(os.path.getsize(path))})", flush=True)
        return
    url = BASE.format(name)
    tmp = path + ".part"
    for attempt in range(1, 6):
        try:
            print(f"[get ] {name} <- {url}  (attempt {attempt})", flush=True)
            req = urllib.request.Request(url, headers={"User-Agent": "Mozilla/5.0"})
            opener = urllib.request.build_opener(urllib.request.HTTPSHandler(context=_context()))
            resp = opener.open(req, timeout=60)
            total = int(resp.headers.get("Content-Length") or 0)
            done = 0
            t0 = time.time()
            with open(tmp, "wb") as f:
                while True:
                    buf = resp.read(1 << 20)
                    if not buf:
                        break
                    f.write(buf)
                    done += len(buf)
                    if done % (50 << 20) < (1 << 20) or done == total:
                        spd = done / max(time.time() - t0, 1e-6) / (1 << 20)
                        print(
                            f"    {human(done)}/{human(total) or '?'}  {spd:.1f}MB/s", flush=True
                        )
            resp.close()
            if total and os.path.getsize(tmp) != total:
                raise IOError(f"大小不符 {os.path.getsize(tmp)} != {total}")
            os.replace(tmp, path)
            print(f"[ok  ] {name} {human(os.path.getsize(path))}", flush=True)
            return
        except Exception as exc:  # noqa: BLE001
            print(f"    attempt {attempt} 失败: {exc}", flush=True)
            time.sleep(3)
    raise SystemExit(f"下载失败: {name}")


def main() -> None:
    os.makedirs(DEST, exist_ok=True)
    for f in FILES:
        download(f)
    print("全部完成 ->", DEST)


if __name__ == "__main__":
    main()
