"""
Application configuration for the API Gateway.
"""

from pathlib import Path

from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    """
    Application settings loaded from environment variables
    with sensible default values.
    """

    # --------------------------------------------------
    # Application
    # --------------------------------------------------

    APP_NAME: str = "API Gateway"
    VERSION: str = "1.0.0"
    DEBUG: bool = False
    LOAD_TEST_MODE: bool = False

    # --------------------------------------------------
    # Downstream Service URLs
    # --------------------------------------------------

    PLATFORM_SERVICE_URL: str = "http://localhost:8005"
    INVENTORY_SERVICE_URL: str = "http://localhost:8001"
    SHIPMENTS_SERVICE_URL: str = "http://localhost:8002"
    COMPLIANCE_SERVICE_URL: str = "http://localhost:8003"
    PURCHASE_ORDERS_SERVICE_URL: str = "http://localhost:8004"
    SUPPLIER_RISK_SERVICE_URL: str = "http://localhost:8006"
    DEMAND_FORECAST_SERVICE_URL: str = "http://localhost:8007"
    ANALYTICS_SERVICE_URL: str = "http://localhost:8008"


    # Service-to-service authentication (canonical Pod 1 / Round 15 M5)
    GATEWAY_BFF_SERVICE_API_KEY: str | None = None
    API_GATEWAY_SERVICE_API_KEY: str | None = None

    # --------------------------------------------------
    # Downstream Service Routes
    # --------------------------------------------------

    SERVICE_ROUTES: dict[str, str] = {
        "/api/v1/inventory": "http://localhost:8001",
        "/api/v1/shipments": "http://localhost:8002",
        "/api/v1/compliance": "http://localhost:8003",
        "/api/v1/purchase-orders": "http://localhost:8004",
        "/api/v1/supplier-portal": "http://localhost:8004",
        "/api/v1/auth": "http://localhost:8005",
        "/api/v1/supplier-risk": "http://localhost:8006",
        "/api/v1/suppliers": "http://localhost:8004",
        "/api/v1/demand": "http://localhost:8007",
        "/api/v1/analytics": "http://localhost:8008",
    }

    # Pattern-based route overrides evaluated before prefix matching.
    # Maps regex pattern -> owner prefix in SERVICE_ROUTES.
    SERVICE_ROUTE_PATTERNS: dict[str, str] = {
        r"/api/v1/suppliers/[^/]+/risk-score/?": "/api/v1/supplier-risk",
    }

    # Rewrite public gateway paths to downstream service paths.
    # Keys must match configured SERVICE_ROUTES prefixes. None by default.
    SERVICE_ROUTE_REWRITES: dict[str, str] = {
        "/api/v1/supplier-portal": "/api/v1",
    }

    # Explicit human-readable service name overrides (optional)
    SERVICE_NAMES: dict[str, str] = {
        "/api/v1/inventory": "Inventory Service",
        "/api/v1/shipments": "Shipments Service",
        "/api/v1/compliance": "Compliance Service",
        "/api/v1/purchase-orders": "Purchase Order Service",
        "/api/v1/supplier-portal": "Supplier Portal Service",
        "/api/v1/auth": "Auth Service",
        "/api/v1/supplier-risk": "Supplier Risk Service",
        "/api/v1/suppliers": "Supplier Portal Service",
        "/api/v1/demand": "Demand Forecast Service",
        "/api/v1/analytics": "Analytics Service",
    }

    # --------------------------------------------------
    # HTTP Client Configuration
    # --------------------------------------------------

    TIMEOUT_SECONDS: int = 5
    # MAX_RETRIES: number of retries to attempt on retryable failures (e.g. 2 -> original + 2 retries)
    MAX_RETRIES: int = 2

    # --------------------------------------------------
    # WebSocket Configuration
    # --------------------------------------------------

    # Only these exact paths may be proxied as WebSockets.
    WEBSOCKET_ROUTE_ALLOWLIST: tuple[str, ...] = (
        "/api/v1/analytics/kpis/real-time",
    )
    WEBSOCKET_OPEN_TIMEOUT_SECONDS: float = 5.0

    # --------------------------------------------------
    # JWT Configuration
    # --------------------------------------------------
    SECRET_KEY: str
    JWT_ALGORITHM: str = "HS256"

    # --------------------------------------------------
    # Rate Limiting Configuration
    # --------------------------------------------------
    TRUSTED_PROXIES: list[str] = []
    RATE_LIMIT_WINDOW_SECONDS: int = 60
    ROLE_RATE_LIMITS: dict[str, int] = {
        "ceo": 200,
        "vp_operations": 200,
        "procurement_manager": 100,
        "logistics_manager": 100,
        "compliance_officer": 100,
        "warehouse_manager": 100,
        "analyst": 60,
        "supplier": 60,
        "default": 60,
    }

    def get_role_rate_limit(self, role: str | None = None) -> int:
        """
        Return the rate limit quota for a given role name.
        """
        if not role:
            return self.ROLE_RATE_LIMITS.get("default", 60)
        normalized = str(role).lower().strip().replace(" ", "_")
        return self.ROLE_RATE_LIMITS.get(
            normalized, self.ROLE_RATE_LIMITS.get("default", 60)
        )
    HEALTH_CHECK_PATHS: list[str] = ["/health", "/health/"]
    ROUTE_RATE_LIMITS: dict[str, int | None] = {
        "/health": None,
        "/api/v1/dashboard": 60,
        "/api/v1/auth": 30,
    }

    def is_health_check_path(self, path: str) -> bool:
        """
        Check whether the incoming path matches a registered health check route.

        Strict matching: does not match arbitrary paths with 'health' substring
        (e.g. /healthy, /api/v1/health-report do NOT match).
        """
        normalized = path.rstrip("/") or "/"
        for health_path in self.HEALTH_CHECK_PATHS:
            if normalized == health_path.rstrip("/"):
                return True
        return False

    def get_route_rate_limit(self, path: str) -> tuple[int | None, str | None]:
        """
        Find route-specific rate limit configuration for a path.

        Returns:
            (quota, matched_pattern)
            - If matched and quota is None: (None, pattern) -> exempt / unlimited
            - If matched and quota is int: (quota, pattern) -> route-specific limit
            - If no pattern matched: (None, None) -> normal gateway route
        """
        if self.is_health_check_path(path):
            return None, "/health"

        # Check longest prefix pattern first for precision
        for pattern in sorted(self.ROUTE_RATE_LIMITS.keys(), key=len, reverse=True):
            quota = self.ROUTE_RATE_LIMITS[pattern]
            if pattern == "/":
                if path == "/":
                    return quota, pattern
            elif path == pattern or path.startswith(pattern + "/") or (pattern.endswith("/") and path.startswith(pattern)):
                return quota, pattern

        return None, None
    # --------------------------------------------------
    # Circuit Breaker Configuration
    # --------------------------------------------------
    CIRCUIT_BREAKER_FAILURE_RATE_THRESHOLD: float = 0.50
    CIRCUIT_BREAKER_WINDOW_SECONDS: int = 60
    CIRCUIT_BREAKER_RECOVERY_TIMEOUT: float = 30.0

    # --------------------------------------------------
    # Observability & Metrics Configuration
    # --------------------------------------------------
    LATENCY_HISTOGRAM_BUCKETS: list[float] = [
        10.0,
        25.0,
        50.0,
        100.0,
        250.0,
        500.0,
        1000.0,
    ]

    # --------------------------------------------------
    # Authentication Pre-Check Configuration
    # --------------------------------------------------
    AUTH_PRECHECK_ENABLED: bool = False
    AUTH_PRECHECK_TIMEOUT_SECONDS: float = 3.0

    # --------------------------------------------------
    # Round 10 Milestone 2 - OpenTelemetry / Jaeger tracing
    # --------------------------------------------------
    OTEL_ENABLED: bool = True
    OTEL_SERVICE_NAME: str = "api-gateway"
    OTEL_EXPORTER_OTLP_ENDPOINT: str = "http://localhost:4318"

    # --------------------------------------------------
    # Round 15 Milestone 3 — Realtime WebSocket & Kafka BFF
    # --------------------------------------------------
    KAFKA_BOOTSTRAP_SERVERS: str = "localhost:9092"
    KAFKA_CONSUMER_GROUP: str = "api-gateway-bff"
    KAFKA_CONSUMER_ENABLED: bool = True
    KAFKA_CONSUMER_AUTO_OFFSET_RESET: str = "latest"
    KAFKA_DEDUPLICATION_CACHE_SIZE: int = 1000
    KAFKA_DLQ_ENABLED: bool = True
    KAFKA_TOPICS: list[str] = [
        "inventory.stock.low",
        "iot.anomaly.detected",
        "supplierrisk.score.changed",
        "eta.shipment.predicted",
        "forecast.batch.completed",
        "data.pipeline.completed",
        "anomaly.sales.detected",
    ]
    REALTIME_AUTH_TIMEOUT_SECONDS: float = 2.0
    REALTIME_WS_PATH: str = "/api/v1/analytics/kpis/real-time"

    # --------------------------------------------------
    # Round 15 Milestone 3 - ClickHouse & Redis Analytics KPIs
    # --------------------------------------------------
    CLICKHOUSE_HOST: str = "localhost"
    CLICKHOUSE_PORT: int = 8123
    CLICKHOUSE_USER: str = "default"
    CLICKHOUSE_PASSWORD: str = ""
    CLICKHOUSE_DB: str = "analytics"
    CLICKHOUSE_DATABASE: str | None = None
    REDIS_URL: str = "redis://localhost:6379/0"
    LIVE_KPIS_CACHE_TTL_SECONDS: int = 300

    # Round 15 M9 (#370) - Postgres holding client_ingest_reports (#363).
    # No default: unset means the client KPI endpoint returns 503.
    CLIENT_INGEST_DATABASE_URL: str | None = None

    def model_post_init(self, __context: object = None, /) -> None:
        """
        Synchronize individual downstream URLs with the route mapping table.

        Configuration Precedence:
            1. Explicit environment configuration (SERVICE_ROUTES)
            2. Explicit individual service URL (*_SERVICE_URL)
            3. Default configuration

        Explicit SERVICE_ROUTES values are never silently overwritten by default
        service URLs.
        """
        routes_explicitly_set = "SERVICE_ROUTES" in self.model_fields_set
        self.SERVICE_ROUTES = dict(self.SERVICE_ROUTES)
        self.SERVICE_ROUTE_PATTERNS = dict(self.SERVICE_ROUTE_PATTERNS)

        route_url_mappings = {
            "/api/v1/inventory": "INVENTORY_SERVICE_URL",
            "/api/v1/auth": "PLATFORM_SERVICE_URL",
            "/api/v1/shipments": "SHIPMENTS_SERVICE_URL",
            "/api/v1/compliance": "COMPLIANCE_SERVICE_URL",
            "/api/v1/purchase-orders": "PURCHASE_ORDERS_SERVICE_URL",
            "/api/v1/supplier-portal": "PURCHASE_ORDERS_SERVICE_URL",
            "/api/v1/supplier-risk": "SUPPLIER_RISK_SERVICE_URL",
            "/api/v1/suppliers": "PURCHASE_ORDERS_SERVICE_URL",
            "/api/v1/demand": "DEMAND_FORECAST_SERVICE_URL",
            "/api/v1/analytics": "ANALYTICS_SERVICE_URL",
        }

        for prefix, url_attr in route_url_mappings.items():
            url_value = getattr(self, url_attr, None)
            if not url_value:
                continue

            if routes_explicitly_set:
                # Explicit SERVICE_ROUTES takes precedence over *_SERVICE_URL
                if prefix not in self.SERVICE_ROUTES:
                    self.SERVICE_ROUTES[prefix] = url_value
            else:
                # When SERVICE_ROUTES is not explicitly set, *_SERVICE_URL populates routes
                self.SERVICE_ROUTES[prefix] = url_value

        # Synchronize canonical GATEWAY_BFF_SERVICE_API_KEY with legacy API_GATEWAY_SERVICE_API_KEY
        if not self.GATEWAY_BFF_SERVICE_API_KEY and self.API_GATEWAY_SERVICE_API_KEY:
            self.GATEWAY_BFF_SERVICE_API_KEY = self.API_GATEWAY_SERVICE_API_KEY
        elif self.GATEWAY_BFF_SERVICE_API_KEY and not self.API_GATEWAY_SERVICE_API_KEY:
            self.API_GATEWAY_SERVICE_API_KEY = self.GATEWAY_BFF_SERVICE_API_KEY

        if self.CLICKHOUSE_DATABASE and "CLICKHOUSE_DB" not in self.model_fields_set:
            self.CLICKHOUSE_DB = self.CLICKHOUSE_DATABASE

    @property
    def service_api_key(self) -> str | None:
        """Return the canonical service API key configured for Gateway BFF."""
        return self.GATEWAY_BFF_SERVICE_API_KEY or self.API_GATEWAY_SERVICE_API_KEY

    model_config = SettingsConfigDict(
        env_file=(
            Path(__file__).resolve().parent.parent.parent / ".env",
            ".env",
        ),
        extra="ignore",
    )


# Singleton settings instance
settings = Settings()
