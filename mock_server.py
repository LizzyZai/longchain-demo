"""
模拟 Kafka 集群节点查询的 HTTP 服务。

启动方式：
    python mock_server.py [端口号]

默认监听 localhost:9000。

接口：
    GET /api/kafka/nodes?cluster=<集群名称>
    返回该集群的在线节点列表（JSON）。

支持的集群：
    - prod-cluster    (5 个节点)
    - staging-cluster (3 个节点)
    - dev-cluster     (1 个节点)
"""

import json
import sys
from http.server import HTTPServer, BaseHTTPRequestHandler
from urllib.parse import urlparse, parse_qs

# 模拟的 Kafka 集群节点数据
MOCK_CLUSTERS = {
    "prod-cluster": [
        {
            "id": 1,
            "host": "kafka-prod-01.kafka.internal",
            "port": 9092,
            "status": "online",
            "rack": "rack-a",
            "broker_version": "3.6.0",
            "role": "controller",
        },
        {
            "id": 2,
            "host": "kafka-prod-02.kafka.internal",
            "port": 9092,
            "status": "online",
            "rack": "rack-a",
            "broker_version": "3.6.0",
            "role": "broker",
        },
        {
            "id": 3,
            "host": "kafka-prod-03.kafka.internal",
            "port": 9092,
            "status": "online",
            "rack": "rack-b",
            "broker_version": "3.6.0",
            "role": "broker",
        },
        {
            "id": 4,
            "host": "kafka-prod-04.kafka.internal",
            "port": 9092,
            "status": "online",
            "rack": "rack-b",
            "broker_version": "3.6.0",
            "role": "broker",
        },
        {
            "id": 5,
            "host": "kafka-prod-05.kafka.internal",
            "port": 9092,
            "status": "online",
            "rack": "rack-c",
            "broker_version": "3.6.0",
            "role": "broker",
        },
    ],
    "staging-cluster": [
        {
            "id": 1,
            "host": "kafka-stg-01.staging.internal",
            "port": 9093,
            "status": "online",
            "rack": "rack-a",
            "broker_version": "3.5.1",
            "role": "controller",
        },
        {
            "id": 2,
            "host": "kafka-stg-02.staging.internal",
            "port": 9093,
            "status": "online",
            "rack": "rack-a",
            "broker_version": "3.5.1",
            "role": "broker",
        },
        {
            "id": 3,
            "host": "kafka-stg-03.staging.internal",
            "port": 9093,
            "status": "online",
            "rack": "rack-b",
            "broker_version": "3.5.1",
            "role": "broker",
        },
    ],
    "dev-cluster": [
        {
            "id": 1,
            "host": "kafka-dev-01.dev.internal",
            "port": 9094,
            "status": "online",
            "rack": "rack-a",
            "broker_version": "3.7.0",
            "role": "controller",
        },
    ],
}


class KafkaMockHandler(BaseHTTPRequestHandler):
    """处理 Kafka 节点查询请求的 HTTP Handler。"""

    def _send_json(self, status_code: int, data: object) -> None:
        """发送 JSON 响应。"""
        body = json.dumps(data, ensure_ascii=False).encode("utf-8")
        self.send_response(status_code)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def do_GET(self) -> None:
        parsed = urlparse(self.path)
        path = parsed.path.rstrip("/")
        params = parse_qs(parsed.query)

        # 路由：GET /api/kafka/nodes
        if path == "/api/kafka/nodes":
            cluster_names = params.get("cluster", [])
            if not cluster_names:
                self._send_json(400, {
                    "error": "缺少 cluster 参数",
                    "usage": "/api/kafka/nodes?cluster=<集群名称>",
                    "available_clusters": list(MOCK_CLUSTERS.keys()),
                })
                return

            cluster_name = cluster_names[0]
            nodes = MOCK_CLUSTERS.get(cluster_name)

            if nodes is None:
                self._send_json(404, {
                    "error": f"集群 '{cluster_name}' 不存在",
                    "available_clusters": list(MOCK_CLUSTERS.keys()),
                })
                return

            self._send_json(200, {
                "cluster": cluster_name,
                "online_count": len(nodes),
                "nodes": nodes,
            })
        else:
            self._send_json(404, {
                "error": f"未找到路径: {path}",
                "available_endpoints": ["/api/kafka/nodes"],
            })

    def log_message(self, format, *args) -> None:
        """自定义日志格式。"""
        print(f"[KafkaMockServer] {args[0]}")


def main():
    port = int(sys.argv[1]) if len(sys.argv) > 1 else 9000
    server = HTTPServer(("localhost", port), KafkaMockHandler)
    print(f"[KafkaMock] Server started: http://localhost:{port}")
    print(f"   Example: http://localhost:{port}/api/kafka/nodes?cluster=prod-cluster")
    print(f"   Available clusters: {list(MOCK_CLUSTERS.keys())}")
    print(f"   Press Ctrl+C to stop")
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        print("\n[KafkaMock] Server stopped")
        server.server_close()


if __name__ == "__main__":
    main()
