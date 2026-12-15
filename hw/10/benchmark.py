"""ДЗ10. Запуск из корня репозитория: python3 hw/10/benchmark.py"""

import json
import statistics
import subprocess
import time
from collections import defaultdict
from urllib.parse import urlencode
from urllib.request import Request, urlopen


def docker(*args):
    return subprocess.check_output(["docker", *args], text=True).strip()


def encode(obj):
    return json.dumps(obj, separators=(",", ":"))


def logs(end):
    for i in range(30_000):
        error = i % 20 == 0
        yield {
            "timestamp": (end - 300) * 1000 + i * 10 + 1,
            "service": ("checkout", "payment", "catalog")[i % 3],
            "level": "ERROR" if error else "INFO",
            "message": "request failed" if error else "request completed",
            "request_id": i,
            "duration_ms": i * 37 % 800,
        }


def batch(product, rows):
    if product == "Loki":
        streams = defaultdict(list)
        for row in rows:
            key = row["service"], row["level"]
            streams[key].append([str(row["timestamp"] * 1_000_000), encode(row)])
        data = [{"stream": {"service": s, "level": l}, "values": values}
                for (s, l), values in streams.items()]
        return "/loki/api/v1/push", encode({"streams": data}).encode()
    if product == "Elasticsearch":
        return "/logs/_bulk", "".join('{"index":{}}\n' + encode(r) + "\n" for r in rows).encode()
    path = "/insert/jsonline?_time_field=timestamp&_msg_field=message&_stream_fields=service,level"
    return path, "".join(encode(r) + "\n" for r in rows).encode()


def count(request, product, end, errors=False):
    selector = '{service="checkout",level="ERROR"}' if errors else '{service=~".+"}'
    if product == "Loki":
        query = f"sum(count_over_time({selector}[5m]))"
        args = urlencode({"query": query, "time": end})
        result = json.loads(request("/loki/api/v1/query?" + args))["data"]["result"]
        return int(result[0]["value"][1]) if result else 0
    if product == "Elasticsearch":
        filters = [{"term": {"service": "checkout"}}, {"term": {"level": "ERROR"}}]
        body = {"query": {"bool": {"filter": filters}}} if errors else {}
        return json.loads(request("/logs/_count", encode(body).encode()))["count"]
    query = (selector if errors else "*") + " | stats count() as n"
    result = request("/select/logsql/query?" + urlencode({"query": query}))
    return int(json.loads(result)["n"]) if result else 0


def measure(product, port, ready, image, rows, end, *options):
    batches = [batch(product, rows[i:i + 1000]) for i in range(0, len(rows), 1000)]
    expected = sum(r["service"] == "checkout" and r["level"] == "ERROR" for r in rows)
    print(image, flush=True)
    cid = docker("run", "-d", "--rm", "--cpus=2", "--memory=2g",
                 "-p", f"127.0.0.1::{port}", *options, image)
    try:
        base = "http://" + docker("port", cid, str(port))

        def request(path, data=None, method=None):
            req = Request(base + path, data, {"Content-Type": "application/json"}, method=method)
            with urlopen(req, timeout=10) as response:
                return response.read()

        deadline = time.monotonic() + 120
        while True:
            try:
                request(ready)
                break
            except OSError:
                if time.monotonic() >= deadline:
                    raise
                time.sleep(0.5)

        if product == "Elasticsearch":
            fields = {"service": {"type": "keyword"}, "level": {"type": "keyword"},
                      "timestamp": {"type": "date"}, "message": {"type": "text"}}
            index = {"settings": {"number_of_replicas": 0}, "mappings": {"properties": fields}}
            request("/logs", encode(index).encode(), "PUT")

        start = time.perf_counter()
        replies = [request(path, data) for path, data in batches]
        accepted = time.perf_counter()
        total = count(request, product, end)
        while total != len(rows):
            if time.perf_counter() - accepted > 30:
                raise ValueError(f"Доступно {total} из {len(rows)} записей")
            time.sleep(0.05)
            total = count(request, product, end)
        visible = time.perf_counter()
        if product == "Elasticsearch" and any(json.loads(r)["errors"] for r in replies):
            raise ValueError("Ошибка в ответе Bulk API")

        times = []
        for _ in range(11):
            before = time.perf_counter()
            found = count(request, product, end, errors=True)
            times.append((time.perf_counter() - before) * 1000)
            if found != expected:
                raise ValueError(f"Найдено {found} ошибок, ожидалось {expected}")
        print(f"Всего {total}, ошибок checkout {found}. Приём {(accepted-start)*1000:.0f} мс, "
              f"до видимости всех записей от начала {(visible-start)*1000:.0f} мс, "
              f"запрос {statistics.median(times[1:]):.2f} мс", flush=True)
    finally:
        docker("stop", "-t", "5", cid)


if __name__ == "__main__":
    end = int(time.time())
    rows = list(logs(end))
    measure("VictoriaLogs", 9428, "/health", "victoriametrics/victoria-logs:v1.25.0", rows, end)
    measure("Loki", 3100, "/ready", "mirror.gcr.io/grafana/loki:3.5.5", rows, end)
    measure("Elasticsearch", 9200, "/_cluster/health",
            "docker.elastic.co/elasticsearch/elasticsearch:8.19.8", rows, end,
            "-e", "discovery.type=single-node", "-e", "xpack.security.enabled=false",
            "-e", "ES_JAVA_OPTS=-Xms768m -Xmx768m")
