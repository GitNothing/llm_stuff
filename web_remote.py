from __future__ import annotations
import platform
import os
import socket
from flask import Flask, g, request, redirect, url_for, render_template_string, flash, session

# --- Windows COM initialization fix (so pycaw works reliably) ---
try:
    import pythoncom
except Exception:
    pythoncom = None

app = Flask(__name__)
app.secret_key = os.environ.get("FLASK_SECRET", "dev-secret")  # for flash messages + session

@app.before_request
def _init_com_for_request():
    if platform.system() == 'Windows' and pythoncom is not None:
        try:
            pythoncom.CoInitialize()
            g._did_coinitialize = True
        except Exception:
            g._did_coinitialize = False

@app.teardown_request
def _uninit_com_for_request(exc):
    if platform.system() == 'Windows' and getattr(g, '_did_coinitialize', False):
        try:
            pythoncom.CoUninitialize()
        except Exception:
            pass
# ----------------------------------------------------------------

# Import volume/media functions from your existing volume_control.py
try:
    from volume_control import (
        list_output_devices,
        resolve_target_device,
        adjust_volume,
        media_play_pause,
        media_stop,
        media_next,
        media_previous,
    )
except Exception as e:
    raise SystemExit("Could not import volume_control.py. Make sure it is in the same folder.\n" + str(e))

# Load .env if present
try:
    from dotenv import load_dotenv
    load_dotenv()
except Exception:
    pass

DEFAULT_STEP = int(os.environ.get("VOLUME_STEP", "5"))

# ---------------- helpers ----------------
def _get_local_ip() -> str:
    s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    try:
        s.connect(("8.8.8.8", 80))
        ip = s.getsockname()[0]
    except Exception:
        ip = "127.0.0.1"
    finally:
        s.close()
    return ip

def _apply_selected_device_env() -> None:
    """
    If the user selected a device in the dropdown, use it for this request by
    setting AUDIO_DEVICE_NAME. This lets resolve_target_device()/adjust_volume
    target the selected device without touching your real .env file.
    """
    selected = session.get("device_name", "")
    if selected:
        os.environ["AUDIO_DEVICE_NAME"] = selected

# ---------------- HTML (all GET, no warnings) ----------------
HTML = """
<!doctype html>
<html lang="en">
<head>
  <meta charset="utf-8">
  <meta name="viewport" content="width=device-width, initial-scale=1">
  <title>Remote Volume & Media</title>
  <style>
    body { font-family: system-ui, -apple-system, Segoe UI, Roboto, sans-serif; margin: 0; padding: 16px; background:#0f1220; color:#eef1ff; }
    .container { max-width: 680px; margin: 0 auto; }
    h1 { font-size: 1.5rem; margin: 8px 0 16px; }
    .card { background:#171a2b; border-radius:16px; padding:16px; box-shadow: 0 6px 20px rgba(0,0,0,0.25); margin-bottom: 16px; }
    .grid { display:grid; gap:12px; grid-template-columns: repeat(3, 1fr); }
    .grid-2 { display:grid; gap:12px; grid-template-columns: repeat(2, 1fr); }
    button { width:100%; padding:14px 12px; border-radius:12px; border:1px solid #2a2f45; background:#232743; color:#eef1ff; font-weight:600; font-size:16px; cursor:pointer; }
    button:active { transform: scale(0.98); }
    .accent { background:#3a6ff2; border-color:#345fe0; }
    .warn { background:#f25f5c; border-color:#e24b47; }
    .muted { color:#c8cdfa; font-size: 0.95rem; }
    .row { display:flex; gap:12px; align-items:center; flex-wrap: wrap; }
    input[type=number]{ width:90px; padding:10px; border-radius:10px; border:1px solid #2a2f45; background:#101327; color:#eef1ff; }
    select { padding:10px; border-radius:10px; border:1px solid #2a2f45; background:#101327; color:#eef1ff; min-width: 260px; }
    .foot { opacity:0.9; margin-top:6px; font-size:0.9rem; }
    .pill { display:inline-block; padding:4px 10px; border-radius:999px; background:#222648; border:1px solid #2a2f45; margin-left:6px; }
    .flash { background:#1c2140; border-left:4px solid #3a6ff2; padding:10px 12px; border-radius:8px; margin-bottom:12px; }
  </style>
</head>
<body>
  <div class="container">
    <div class="card">
      <div class="row" style="justify-content:space-between;">
        <h1>Remote Volume & Media</h1>
        <div>
          <span class="muted">Target:</span>
          <span class="pill">{{ target_name }}</span>
        </div>
      </div>
      <div class="muted foot">Open this on your phone: <strong>{{ access_url }}</strong></div>
    </div>

    {% with messages = get_flashed_messages() %}
      {% if messages %}
        <div class="flash">{{ messages[0] }}</div>
      {% endif %}
    {% endwith %}

    <div class="card">
      <h2 class="muted" style="margin-top:0">Device & Volume</h2>

      <!-- Device selector (GET, auto-submits on change) -->
      <form class="row" action="{{ url_for('select_device') }}" method="get">
        <label for="device" class="muted">Output device:</label>
        <select id="device" name="name" onchange="this.form.submit()">
          {% for d in devices %}
            <option value="{{ d.name }}" {% if selected_device == d.name %}selected{% endif %}>
              {% if d.is_default %}★ {% endif %}{{ d.name }}
            </option>
          {% endfor %}
        </select>
        <noscript><button class="accent" type="submit">Select</button></noscript>
      </form>

      <!-- Step (GET) -->
      <form class="row" action="{{ url_for('home') }}" method="get" style="margin-top:8px;">
        <label for="step" class="muted">Step (%):</label>
        <input id="step" name="step" type="number" min="1" max="50" step="1" value="{{ step }}" />
        <button class="accent" type="submit">Set</button>
      </form>

      <!-- Volume buttons (GET) -->
      <div class="grid" style="margin-top:12px;">
        <a href="{{ url_for('volume_action', direction='down', step=step) }}"><button class="warn" type="button">Vol −{{ step }}%</button></a>
        <a href="{{ url_for('volume_action', direction='up', step=step) }}"><button class="accent" type="button">Vol +{{ step }}%</button></a>
        <a href="{{ url_for('list_devices') }}"><button type="button">List Devices</button></a>
      </div>
    </div>

    <div class="card">
      <h2 class="muted" style="margin-top:0">Media</h2>
      <div class="grid-2">
        <a href="{{ url_for('media_action', action='play_pause') }}"><button class="accent" type="button">Play / Pause</button></a>
        <a href="{{ url_for('media_action', action='stop') }}"><button class="warn" type="button">Stop</button></a>
        <a href="{{ url_for('media_action', action='prev') }}"><button type="button">⟵ Previous</button></a>
        <a href="{{ url_for('media_action', action='next') }}"><button type="button">Next ⟶</button></a>
      </div>
    </div>

    <div class="card">
      <div class="muted">Device Tips</div>
      <ul>
        <li>Your selection is remembered in your browser session and overrides <code>AUDIO_DEVICE_NAME</code> for this app.</li>
        <li>If none is selected, the system default output is used.</li>
      </ul>
    </div>
  </div>
</body>
</html>
"""

# ---------------- routes (all GET) ----------------
@app.route('/')
def home():
    _apply_selected_device_env()
    step = int(request.args.get('step', DEFAULT_STEP))

    # List only playback (output) devices, skip any that look like microphones
    try:
        devices = [
            d for d in list_output_devices()
            if not any(word in d.name.lower() for word in ["mic", "microphone", "input"])
        ]
    except Exception as e:
        devices = []
        flash(f"Error listing devices: {e}")
    selected_device = session.get("device_name", os.environ.get("AUDIO_DEVICE_NAME", "")) or ""
    # Resolve target (uses selected if present)
    name, _ = resolve_target_device()
    host_ip = _get_local_ip()
    port = int(os.environ.get('REMOTE_PORT', '5000'))
    access_url = f"http://{host_ip}:{port}"
    return render_template_string(
        HTML,
        step=step,
        target_name=name,
        access_url=access_url,
        devices=devices,
        selected_device=selected_device,
    )

@app.route('/select-device')
def select_device():
    # Save chosen device in session (by name), and redirect back
    dev_name = request.args.get("name", "").strip()
    if dev_name:
        session["device_name"] = dev_name
        flash(f"Selected device: {dev_name}")
    else:
        session.pop("device_name", None)
        flash("Cleared selected device (will use default).")
    return redirect(url_for('home', step=request.args.get('step', DEFAULT_STEP)))

@app.route('/volume/<direction>')
def volume_action(direction: str):
    _apply_selected_device_env()
    try:
        step = int(request.args.get('step', DEFAULT_STEP))
        step = max(1, min(50, step))
    except Exception:
        step = DEFAULT_STEP
    if direction not in {"up", "down"}:
        flash("Invalid direction")
        return redirect(url_for('home', step=step))
    try:
        adjust_volume(direction, float(step))
        flash(f"Volume {direction} by {step}%")
    except Exception as e:
        flash(f"Error: {e}")
    return redirect(url_for('home', step=step))

@app.route('/media/<action>')
def media_action(action: str):
    _apply_selected_device_env()
    try:
        if action == 'play_pause':
            media_play_pause()
        elif action == 'stop':
            media_stop()
        elif action == 'next':
            media_next()
        elif action == 'prev':
            media_previous()
        else:
            flash('Invalid action')
            return redirect(url_for('home'))
        flash(f"Media action: {action}")
    except Exception as e:
        flash(f"Error: {e}")
    return redirect(url_for('home'))

@app.route('/devices')
def list_devices():
    _apply_selected_device_env()
    try:
        devices = list_output_devices()
        names = [("★ " if d.is_default else "  ") + d.name for d in devices]
        flash("Devices: " + " | ".join(names))
    except Exception as e:
        flash(f"Error: {e}")
    return redirect(url_for('home'))

# ---------------- run ----------------
if __name__ == '__main__':
    port = int(os.environ.get('REMOTE_PORT', '5000'))
    host_ip = _get_local_ip()
    url = f"http://{host_ip}:{port}"
    print("\nRemote control running →", url)
    print("If your phone is on the same Wi-Fi, open that URL in a browser.\n")
    app.run(host='0.0.0.0', port=port, debug=False)
