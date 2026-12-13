import os
from concurrent.futures import ThreadPoolExecutor

import telemetry
from opentelemetry.sdk.metrics.view import ExplicitBucketHistogramAggregation, View

telemetry.setup(
    "gateway",
    # zxcvbn scores are the integers 0-4, so give the histogram one bucket per score
    views=[
        View(
            instrument_name="password_strength_score",
            aggregation=ExplicitBucketHistogramAggregation([0, 1, 2, 3, 4]),
        )
    ],
)

import requests
from flask import Flask, jsonify, render_template, request
from opentelemetry import metrics, trace
from opentelemetry.instrumentation.flask import FlaskInstrumentor
from opentelemetry.instrumentation.requests import RequestsInstrumentor
from opentelemetry.instrumentation.threading import ThreadingInstrumentor

# Threading instrumentation carries the trace context into the thread pool, so
# the calls to the backend services stay in the same trace as the request.
ThreadingInstrumentor().instrument()
# Requests instrumentation adds the traceparent header to outgoing calls.
RequestsInstrumentor().instrument()

app = Flask(__name__)
FlaskInstrumentor().instrument_app(app)

meter = metrics.get_meter("pwcheck.gateway")
checked = meter.create_counter("passwords_checked", description="Passwords submitted for checking")
breached_count = meter.create_counter(
    "breached_passwords", description="Checked passwords found in the breach list"
)
score_hist = meter.create_histogram(
    "password_strength_score", description="Distribution of password strength scores (0-4)"
)

STRENGTH_URL = os.environ.get("STRENGTH_URL", "http://strength-service:5000")
BREACH_URL = os.environ.get("BREACH_URL", "http://breach-service:5000")
MAX_LEN = 128
TIMEOUT = 3
LABELS = ["Very weak", "Weak", "Fair", "Good", "Strong"]
pool = ThreadPoolExecutor(max_workers=8)


def call(url, password):
    resp = requests.post(url, json={"password": password}, timeout=TIMEOUT)
    resp.raise_for_status()
    return resp.json()


@app.get("/")
def index():
    return render_template("index.html")


@app.post("/check")
def check():
    data = request.get_json(silent=True) or {}
    password = data.get("password")
    if not isinstance(password, str) or not password:
        return jsonify(error="password required"), 400
    if len(password) > MAX_LEN:
        return jsonify(error=f"password too long (max {MAX_LEN} characters)"), 400

    # Call both backend services in parallel
    f_strength = pool.submit(call, f"{STRENGTH_URL}/score", password)
    f_breach = pool.submit(call, f"{BREACH_URL}/breach", password)

    result = {"strength": None, "breached": None, "unavailable": []}
    try:
        s = f_strength.result()
        result["strength"] = {
            "score": s["score"],
            "label": LABELS[s["score"]],
            "crack_time": s["crack_time"],
        }
    except Exception:
        result["unavailable"].append("strength")
    try:
        result["breached"] = f_breach.result()["breached"]
    except Exception:
        result["unavailable"].append("breach")

    # Application metrics and trace attributes: results only, never the password
    span = trace.get_current_span()
    checked.add(1)
    if result["breached"] is not None:
        span.set_attribute("pwcheck.breached", result["breached"])
        if result["breached"]:
            breached_count.add(1)
    if result["strength"] is not None:
        span.set_attribute("pwcheck.score", result["strength"]["score"])
        score_hist.record(result["strength"]["score"])
    return jsonify(result)


@app.get("/healthz")
def healthz():
    return "ok"
