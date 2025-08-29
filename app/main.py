import time
import random
import logging
import json
import requests
from fastapi import FastAPI, Request
from fastapi.responses import JSONResponse, PlainTextResponse
from prometheus_client import Counter, Histogram, generate_latest, CONTENT_TYPE_LATEST
from opentelemetry import trace
from opentelemetry.sdk.resources import Resource
from opentelemetry.sdk.trace import TracerProvider
from opentelemetry.sdk.trace.export import BatchSpanProcessor
from opentelemetry.exporter.zipkin.json import ZipkinExporter
from opentelemetry.instrumentation.fastapi import FastAPIInstrumentor
from opentelemetry.instrumentation.requests import RequestsInstrumentor

# Logging configuration
logger = logging.getLogger("app")
logger.setLevel(logging.INFO)
handler = logging.StreamHandler()
handler.setFormatter(logging.Formatter("%(asctime)s %(levelname)s %(message)s", "%Y-%m-%d %H:%M:%S"))
logger.addHandler(handler)

# OpenTelemetry (Zipkin exporter)
resource = Resource.create({"service.name": "fastapi-demo-app"})
provider = TracerProvider(resource=resource)
zipkin_exporter = ZipkinExporter(
    endpoint="http://zipkin:9411/api/v2/spans",
)
provider.add_span_processor(BatchSpanProcessor(zipkin_exporter))
trace.set_tracer_provider(provider)
tracer = trace.get_tracer(__name__)

app = FastAPI(title="Observability Demo (alt)")
FastAPIInstrumentor().instrument_app(app)
RequestsInstrumentor().instrument()

# Prometheus metrics
REQUEST_COUNT = Counter("app_requests_total", "Total HTTP requests", ["method", "endpoint", "http_status"])
REQUEST_LATENCY = Histogram("app_request_latency_seconds", "Request latency in seconds", ["method", "endpoint"])

# Loki push helper: sends a single-line log to Loki's push API
LOKI_PUSH_URL = "http://loki:3100/loki/api/v1/push"
def push_log_to_loki(line: str, labels: dict = None):
    labels = labels or {"job": "fastapi-app"}
    # Loki expects streams -> [ { stream: {label:value...}, values: [ [ts_ns, line], ... ] } ]
    payload = {
        "streams": [
            {
                "stream": labels,
                "values": [[str(int(time.time() * 1e9)), line]]
            }
        ]
    }
    try:
        requests.post(LOKI_PUSH_URL, json=payload, timeout=2)
    except Exception:
        logger.debug("Failed to push log to Loki")

@app.middleware("http")
async def metrics_middleware(request: Request, call_next):
    start = time.time()
    path = request.url.path
    method = request.method
    try:
        response = await call_next(request)
        status = response.status_code
        return response
    except Exception as exc:
        status = 500
        raise
    finally:
        elapsed = time.time() - start
        REQUEST_LATENCY.labels(method=method, endpoint=path).observe(elapsed)
        REQUEST_COUNT.labels(method=method, endpoint=path, http_status=str(status)).inc()

@app.get("/")
async def root():
    """Root endpoint that provides API information"""
    return JSONResponse({
        "service": "Observability Demo API",
        "version": "1.0",
        "endpoints": {
            "/": "This endpoint - API information",
            "/api/data": "Main demo endpoint with simulated work",
            "/error": "Test endpoint that raises an error",
            "/metrics": "Prometheus metrics endpoint",
            "/docs": "FastAPI auto-generated documentation"
        },
        "observability": {
            "metrics": "http://localhost:9090 (Prometheus)",
            "logs": "http://localhost:3000 (Grafana)",
            "traces": "http://localhost:9411 (Zipkin)"
        }
    })

@app.get("/api/data")
async def get_data(request: Request):
    with tracer.start_as_current_span("data-handler-work"):
        sleep = random.uniform(0.05, 0.35)
        time.sleep(sleep)
        msg = f"Handled /api/data in {sleep:.3f}s"
        logger.info(msg)
        push_log_to_loki(msg, labels={"job": "fastapi-app", "endpoint": "/api/data"})
        return JSONResponse({"message": "Data retrieved successfully!", "processing_time": round(sleep,3), "data": {"items": 42, "status": "active"}})

@app.get("/error")
async def error_endpoint():
    logger.info("About to raise an error (endpoint /error)")
    push_log_to_loki("Raising test error", labels={"job":"fastapi-app","endpoint":"/error"})
    raise RuntimeError("Example error to show logs & traces")

@app.get("/metrics")
def metrics():
    data = generate_latest()
    return PlainTextResponse(data.decode("utf-8"), media_type=CONTENT_TYPE_LATEST)

if __name__ == "__main__":
    import uvicorn
    uvicorn.run("main:app", host="0.0.0.0", port=8000)
