#!/usr/bin/env python3
"""
Download MonkeyOCRv2 document parsing model weights.

Usage:
    # Hugging Face:
    python download_model.py --type huggingface --name MonkeyOCRv2-B-Parsing

    # ModelScope:
    python download_model.py --type modelscope --name MonkeyOCRv2-B-Parsing

Setelah download, model tersimpan di:
    ./vendor/MonkeyOCRv2/model_weight/MonkeyOCRv2-B-Parsing/
"""
import argparse
import os
import sys
from pathlib import Path

APP_ROOT = Path(__file__).resolve().parent
DEFAULT_MONKEYOCR_REPO = Path(os.getenv(
    "MONKEYOCR_REPO",
    str(APP_ROOT / "vendor" / "MonkeyOCRv2"),
)).expanduser().resolve()

# Force UTF-8 stdout encoding for Windows compatibility
if hasattr(sys.stdout, 'reconfigure'):
    try:
        sys.stdout.reconfigure(encoding='utf-8')
    except Exception:
        pass

MODELS = {
    "MonkeyOCRv2-B-Parsing": {
        "huggingface": "zenosai/MonkeyOCRv2-B-Parsing",
        "modelscope":  "zenosai/MonkeyOCRv2-B-Parsing",
    },
    "MonkeyOCRv2-S-Parsing": {
        "huggingface": "zenosai/MonkeyOCRv2-S-Parsing",
        "modelscope":  "zenosai/MonkeyOCRv2-S-Parsing",
    },
}


def download_huggingface(model_id: str, save_dir: str):
    from huggingface_hub import snapshot_download
    print(f"Downloading {model_id} from HuggingFace -> {save_dir}")
    snapshot_download(repo_id=model_id, local_dir=save_dir)
    print(f"Done: {save_dir}")


def download_modelscope(model_id: str, save_dir: str):
    """Download one parsing checkpoint from ModelScope, with HF fallback."""
    try:
        from modelscope.hub.snapshot_download import snapshot_download as ms_dl
        print(f"Downloading {model_id} from ModelScope -> {save_dir}")
        ms_dl(model_id, local_dir=save_dir)
        print(f"Done: {save_dir}")
    except ImportError:
        print("ERROR: modelscope tidak terinstall. Jalankan: pip install modelscope>=1.15.0")
        raise
    except Exception as e:
        print(f"ModelScope download failed: {e}")
        print("Mencoba fallback ke HuggingFace...")
        download_huggingface(model_id, save_dir)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description="Download MonkeyOCR v2 parsing model weights")
    parser.add_argument("-n", "--name", required=True, choices=list(MODELS.keys()),
                        help="Nama model yang akan didownload")
    parser.add_argument("-t", "--type", default="modelscope",
                        choices=["huggingface", "modelscope"],
                        help="Sumber download (default: modelscope)")
    parser.add_argument("-o", "--output", default=None,
                        help="Direktori output (default: <MONKEYOCR_REPO>/model_weight)")
    args = parser.parse_args()

    info = MODELS[args.name]
    output_dir = Path(args.output).expanduser().resolve() if args.output else DEFAULT_MONKEYOCR_REPO / "model_weight"
    save_path = str(output_dir / args.name)
    Path(save_path).mkdir(parents=True, exist_ok=True)

    print("\n--------------------------------------------------")
    print(f"Model  : {args.name}")
    print(f"Source : {args.type}")
    print(f"Output : {save_path}")
    print("--------------------------------------------------\n")

    if args.type == "modelscope":
        download_modelscope(info["modelscope"], save_path)
    else:
        download_huggingface(info["huggingface"], save_path)

    print("\nModel siap digunakan!")
    print("Jalankan server: python server.py")
