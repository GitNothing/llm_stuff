# api.py
from flask import Flask, request, jsonify
from werkzeug.exceptions import BadRequest
from pathlib import Path
import traceback
import time
from shared import get_env_value

# Import the functions from your functionality file
from read_and_answer import answer_about_file, answer_about_all

app = Flask(__name__)

def require_fields(data, fields):
    missing = [f for f in fields if f not in data or data[f] in (None, "")]
    if missing:
        raise BadRequest(f"Missing required field(s): {', '.join(missing)}")

@app.route("/answer/file", methods=["POST"])
def answer_file():
    """
    Body JSON:
    {
      "prompt": "Your question",
      "filepath": "/abs/or/relative/path/to/file.txt|pdf"
    }
    """
    t0 = time.time()
    try:
        data = request.get_json(force=True, silent=False)  # will raise if not JSON
        require_fields(data, ["prompt", "filepath"])
        prompt = str(data["prompt"])
        filepath = str(data["filepath"])
        # Optional: basic existence check to give clearer error
        if not Path(filepath).exists():
            return jsonify({"error": f'File not found: "{filepath}"'}), 400

        answer = answer_about_file(prompt, filepath)
        return jsonify({
            "ok": True,
            "answer": answer,
            "elapsed_sec": round(time.time() - t0, 3)
        })
    except BadRequest as e:
        return jsonify({"error": str(e)}), 400
    except Exception as e:
        traceback.print_exc()
        return jsonify({"error": str(e)}), 500

@app.route("/answer/folder", methods=["POST"])
def answer_folder():
    """
    Body JSON:
    {
      "prompt": "Your question",
      "folder": "/abs/or/relative/path/to/folder"
    }
    """
    t0 = time.time()
    try:
        data = request.get_json(force=True, silent=False)
        require_fields(data, ["prompt", "folder"])
        prompt = str(data["prompt"])
        folder = str(data["folder"])
        p = Path(folder)
        if not p.exists() or not p.is_dir():
            return jsonify({"error": f'Folder not found or not a directory: "{folder}"'}), 400

        answer = answer_about_all(prompt, folder)
        return jsonify({
            "ok": True,
            "answer": answer,
            "elapsed_sec": round(time.time() - t0, 3)
        })
    except BadRequest as e:
        return jsonify({"error": str(e)}), 400
    except Exception as e:
        traceback.print_exc()
        return jsonify({"error": str(e)}), 500

if __name__ == "__main__":
    # Run on 0.0.0.0:5500 so it’s reachable from your LAN if needed
    app.run(host="0.0.0.0", port=get_env_value("PORT",default=5000), debug=False)
