from flask import Flask, render_template, jsonify, request, abort
import docker
from docker.errors import NotFound, APIError
import os
import time

app = Flask(__name__)
app.config['JSONIFY_PRETTYPRINT_REGULAR'] = False
# Optional: provide a secret key if you add sessions later
app.secret_key = os.environ.get("FLASK_SECRET", "change_me_in_prod")

# Create docker client from environment (will use /var/run/docker.sock when mounted)
try:
    client = docker.from_env()
    # quick ping to confirm connection
    client.ping()
except Exception as e:
    client = None
    print("Warning: Could not connect to Docker daemon:", str(e))

# ------- Helpers -------
def ensure_client():
    if client is None:
        abort(500, description="Docker client not available. Is the daemon running and socket mounted?")

def container_to_dict(c):
    attrs = c.attrs
    return {
        "id": c.id,
        "short_id": c.short_id,
        "name": (attrs.get("Name") or attrs.get("Names", [""])[0]).lstrip("/"),
        "image": attrs.get("Config", {}).get("Image"),
        "status": attrs.get("State", {}).get("Status"),
        "created": attrs.get("Created"),
        "ports": attrs.get("NetworkSettings", {}).get("Ports"),
        "labels": attrs.get("Config", {}).get("Labels", {}),
    }

def image_to_dict(img):
    tags = img.tags or []
    return {
        "id": img.id,
        "short_id": img.short_id,
        "tags": tags,
        "created": img.attrs.get("Created"),
        "size": img.attrs.get("Size"),
    }

# ------- Routes -------
@app.route("/")
def index():
    return render_template("index.html")

# Containers: list
@app.route("/api/containers")
def list_containers():
    ensure_client()
    # all=True to show stopped containers too
    containers = client.containers.list(all=True)
    return jsonify([container_to_dict(c) for c in containers])

# Container actions: start/stop/restart/remove/logs
@app.route("/api/containers/<container_id>/start", methods=["POST"])
def start_container(container_id):
    ensure_client()
    try:
        c = client.containers.get(container_id)
        c.start()
        return jsonify({"result": "started"})
    except NotFound:
        abort(404, description="Container not found")
    except APIError as e:
        abort(400, description=str(e))

@app.route("/api/containers/<container_id>/stop", methods=["POST"])
def stop_container(container_id):
    ensure_client()
    try:
        c = client.containers.get(container_id)
        c.stop(timeout=10)
        return jsonify({"result": "stopped"})
    except NotFound:
        abort(404, description="Container not found")
    except APIError as e:
        abort(400, description=str(e))

@app.route("/api/containers/<container_id>/restart", methods=["POST"])
def restart_container(container_id):
    ensure_client()
    try:
        c = client.containers.get(container_id)
        c.restart()
        return jsonify({"result": "restarted"})
    except NotFound:
        abort(404, description="Container not found")
    except APIError as e:
        abort(400, description=str(e))

@app.route("/api/containers/<container_id>", methods=["DELETE"])
def remove_container(container_id):
    ensure_client()
    force = request.args.get("force", "false").lower() == "true"
    try:
        c = client.containers.get(container_id)
        c.remove(force=force)
        return jsonify({"result": "removed"})
    except NotFound:
        abort(404, description="Container not found")
    except APIError as e:
        abort(400, description=str(e))

@app.route("/api/containers/<container_id>/logs")
def container_logs(container_id):
    ensure_client()
    tail = request.args.get("tail", "200")
    try:
        c = client.containers.get(container_id)
        logs = c.logs(tail=int(tail), stdout=True, stderr=True, timestamps=True).decode(errors="ignore")
        return jsonify({"logs": logs})
    except NotFound:
        abort(404, description="Container not found")
    except APIError as e:
        abort(400, description=str(e))

@app.route("/api/containers/run", methods=["POST"])
def run_container():
    ensure_client()
    data = request.get_json() or {}
    image = data.get("image")
    name = data.get("name")
    detach = data.get("detach", True)
    ports = data.get("ports")  # expect dict like {"80/tcp":80}
    env = data.get("env")  # dict
    cmd = data.get("cmd")  
    if not image:
        abort(400, description="image field required")
    try:
        container = client.containers.run(image, name=name, detach=detach, ports=ports, environment=env, command=cmd, remove=False)
        # small sleep so attributes are available
        time.sleep(0.2)
        return jsonify(container_to_dict(container))
    except APIError as e:
        abort(400, description=str(e))

# Images: list, pull, remove
@app.route("/api/images")
def list_images():
    ensure_client()
    images = client.images.list()
    return jsonify([image_to_dict(img) for img in images])

@app.route("/api/images/pull", methods=["POST"])
def pull_image():
    ensure_client()
    data = request.get_json() or {}
    image = data.get("image")
    if not image:
        abort(400, description="image field required")
    try:
        pulled = client.images.pull(image)
        return jsonify(image_to_dict(pulled))
    except APIError as e:
        abort(400, description=str(e))

@app.route("/api/images/<image_id>", methods=["DELETE"])
def remove_image(image_id):
    ensure_client()
    force = request.args.get("force", "false").lower() == "true"
    try:
        client.images.remove(image=image_id, force=force)
        return jsonify({"result": "removed"})
    except APIError as e:
        abort(400, description=str(e))

# Simple health
@app.route("/api/health")
def health():
    if client is None:
        return jsonify({"ok": False, "error": "Docker client not connected"}), 500
    try:
        client.ping()
        return jsonify({"ok": True})
    except Exception as e:
        return jsonify({"ok": False, "error": str(e)}), 500

# Error handlers return JSON
@app.errorhandler(400)
@app.errorhandler(404)
@app.errorhandler(500)
def handle_error(e):
    return jsonify({"error": getattr(e, "description", str(e))}), getattr(e, "code", 500)

if __name__ == "__main__":
    # default host 0.0.0.0 so accessible when containerized
    app.run(host="0.0.0.0", port=int(os.environ.get("PORT", 8080)), debug=True)
