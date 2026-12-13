import telemetry

telemetry.setup("strength-service")

from flask import Flask, request, jsonify
from opentelemetry.instrumentation.flask import FlaskInstrumentor
from zxcvbn import zxcvbn

app = Flask(__name__)
FlaskInstrumentor().instrument_app(app)


@app.post("/score")
def score():
    data = request.get_json(silent=True) or {}
    password = data.get("password")
    if not isinstance(password, str) or not password:
        return jsonify(error="password required"), 400

    # zxcvbn gets slow on very long inputs, so only analyze the first 72 chars
    result = zxcvbn(password[:72])
    return jsonify(
        score=result["score"],  # 0 (weakest) to 4 (strongest)
        crack_time=result["crack_times_display"]["offline_slow_hashing_1e4_per_second"],
    )


@app.get("/healthz")
def healthz():
    return "ok"
