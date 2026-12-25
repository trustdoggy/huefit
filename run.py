"""Run HueFit locally:  python run.py  (port 7860 by default, like Hugging Face Spaces)."""

from __future__ import annotations

import os

from huefit.app import create_app

app = create_app()

if __name__ == "__main__":
    port = int(os.environ.get("PORT", "7860"))
    app.run(host="0.0.0.0", port=port, debug=False, threaded=True)
