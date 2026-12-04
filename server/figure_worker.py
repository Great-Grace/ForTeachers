"""Background worker process for PP-DocLayoutV2 figure detection."""

from __future__ import annotations

import json
import os
import sys
import traceback
from pathlib import Path

# Redirect stdout to stderr early so that C++/Python logging does not pollute stdout
real_stdout_fd = os.dup(1)
os.dup2(2, 1)
real_stdout = os.fdopen(real_stdout_fd, "w", encoding="utf-8")
sys.stdout = sys.stderr


def _run() -> None:
    try:
        import resource
        resource.setrlimit(resource.RLIMIT_CPU, (300, 300))
        resource.setrlimit(resource.RLIMIT_FSIZE, (512 * 1024 * 1024, 512 * 1024 * 1024))
    except (ImportError, AttributeError, ValueError, OSError):
        pass
    try:
        raw_input = sys.stdin.read()
        if not raw_input.strip():
            sys.exit(0)
        job = json.loads(raw_input)
        paths: list[str] = job.get("paths", [])
        cache_dir: str = job.get("cache_dir", "")

        # Set cache home and model source before importing paddleocr/paddlex
        if cache_dir:
            os.environ["PADDLE_PDX_CACHE_HOME"] = str(cache_dir)
        os.environ["PADDLE_PDX_MODEL_SOURCE"] = "huggingface"

        from paddleocr import LayoutDetection
        from PIL import Image

        from server.figures import MIN_SCORE, WORKER_LABELS

        detector = LayoutDetection(model_name="PP-DocLayoutV2")

        for index, path_str in enumerate(paths):
            path = Path(path_str)
            with Image.open(path) as img:
                w, h = img.size

            raw_predictions = list(detector.predict(str(path)))
            page_boxes: list[dict[str, object]] = []
            if raw_predictions:
                res = raw_predictions[0]
                boxes = res.get("boxes", []) if isinstance(res, dict) else getattr(res, "boxes", [])
                for b in boxes:
                    label = str(b.get("label", ""))
                    if label not in WORKER_LABELS:
                        continue
                    score = float(b.get("score", 0.0))
                    if score < MIN_SCORE:
                        continue
                    coord = b.get("coordinate") or b.get("box")
                    if not coord or len(coord) != 4:
                        continue
                    page_boxes.append({
                        "label": label,
                        "score": score,
                        "box": [float(c) for c in coord],
                        "width": w,
                        "height": h,
                    })
            # One line per page, as soon as it is done, so the server can report progress while the rest is read.
            real_stdout.write(json.dumps({"index": index, "boxes": page_boxes}) + "\n")
            real_stdout.flush()

    except Exception as exc:  # noqa: BLE001 - report any failure as JSON
        traceback.print_exc(file=sys.stderr)
        err_json = json.dumps({"error": "figure_worker_failed", "message": str(exc)})
        real_stdout.write(err_json + "\n")
        real_stdout.flush()
        sys.exit(1)


if __name__ == "__main__":
    _run()
