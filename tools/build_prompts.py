"""Calcule les vecteurs CLAP des descriptions de `labels.py` (à relancer si elles changent).

Usage : python tools/build_prompts.py <dossier contenant clap_text.onnx et tokenizer.json>
Le résultat (src/sonotheque/analysis/prompts.npz, quelques centaines de Ko) est livré avec
l'application : elle n'a donc pas besoin de l'encodeur de texte (480 Mo).
"""

import sys
from pathlib import Path

import numpy as np
import onnxruntime as ort
from tokenizers import Tokenizer

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))
from sonotheque.analysis.labels import all_prompts  # noqa: E402

model_dir = Path(sys.argv[1])
tok = Tokenizer.from_file(str(model_dir / "tokenizer.json"))
sess = ort.InferenceSession(str(model_dir / "clap_text.onnx"), providers=["CPUExecutionProvider"])
prompts = all_prompts()
vectors = []
for p in prompts:
    enc = tok.encode(p)
    ids = np.array([enc.ids], dtype=np.int64)
    mask = np.array([enc.attention_mask], dtype=np.int64)
    v = sess.run(None, {"input_ids": ids, "attention_mask": mask})[0][0]
    vectors.append(v / np.linalg.norm(v))
out = ROOT / "src" / "sonotheque" / "analysis" / "prompts.npz"
np.savez_compressed(out, prompts=np.array(prompts), vectors=np.array(vectors, dtype=np.float32))
print(f"{len(prompts)} descriptions -> {out}")
