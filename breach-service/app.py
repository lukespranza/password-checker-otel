import telemetry

telemetry.setup("breach-service")

import os
import threading

import redis
from flask import Flask, request, jsonify
from opentelemetry.instrumentation.flask import FlaskInstrumentor
from opentelemetry.instrumentation.redis import RedisInstrumentor
from opentelemetry.instrumentation.utils import suppress_instrumentation

# sanitize_query replaces Redis command arguments with "?" in spans, so the
# password being looked up never appears in trace data.
RedisInstrumentor().instrument(sanitize_query=True)

app = Flask(__name__)
FlaskInstrumentor().instrument_app(app)

r = redis.Redis(
    host=os.environ.get("REDIS_HOST", "redis"),
    port=6379,
    socket_connect_timeout=2,
    socket_timeout=2,
)
KEY = "breached_passwords"
SEEDED = "breach_seeded"
_seed_lock = threading.Lock()


def ensure_seeded():
    """Load the bundled wordlist into Redis if it has not been loaded yet."""
    if r.exists(SEEDED):
        return
    with _seed_lock:
        if r.exists(SEEDED):
            return
        with open("wordlist.txt", encoding="utf-8", errors="ignore") as f:
            words = [line.rstrip("\r\n") for line in f if line.strip()]
        for i in range(0, len(words), 1000):
            r.sadd(KEY, *words[i:i + 1000])
        r.set(SEEDED, "1")


@app.post("/breach")
def breach():
    data = request.get_json(silent=True) or {}
    password = data.get("password")
    if not isinstance(password, str) or not password:
        return jsonify(error="password required"), 400
    try:
        ensure_seeded()
        breached = bool(r.sismember(KEY, password))
    except redis.RedisError:
        return jsonify(error="breach list unavailable"), 503
    return jsonify(breached=breached)


@app.get("/healthz")
def healthz():
    try:
        # Probe traffic would otherwise create a Redis span every few seconds
        with suppress_instrumentation():
            ensure_seeded()
    except redis.RedisError:
        return "redis unavailable", 503
    return "ok"
