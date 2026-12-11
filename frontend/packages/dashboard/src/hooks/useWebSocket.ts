import { useCallback, useEffect, useRef, useState } from "react";
import type {
  AlertMessage,
  AnalyticsEventEnvelope,
  InventoryItem,
  InventoryUpdate,
  WebSocketMessage,
} from "../types/forecast";
import { mapAnalyticsEventToAlert } from "../utils/alertMapper";
import { getAuthSession, refreshAuthSession, type AuthSession } from "../api/auth";
import type { IncidentEvent } from "../types/incident";
interface UseWebSocketOptions {
  url: string;
  onMessage: (data: WebSocketMessage | IncidentEvent) => void;
  onError?: (error: Event) => void;
  onAuthSessionRefreshed?: (session: AuthSession) => void;
  /** false = no automatic reconnect after a drop. A 4401 still refreshes the JWT and reconnects once. */
  autoReconnect?: boolean;
  maxRetries?: number;
  /** false = connect without a token (mock auth only). */
  requireToken?: boolean;
}

function isRecord(value: unknown): value is Record<string, unknown> {
  return typeof value === "object" && value !== null;
}

function isInventoryItem(value: unknown): value is InventoryItem {
  if (!isRecord(value)) return false;

  return (
    typeof value.sku_id === "string" &&
    typeof value.product_name === "string" &&
    typeof value.category === "string" &&
    typeof value.warehouse_id === "string" &&
    typeof value.quantity_on_hand === "number" &&
    typeof value.reorder_point === "number" &&
    typeof value.needs_reorder === "boolean" &&
    typeof value.avg_daily_demand === "number"
  );
}

function isInventoryUpdate(value: unknown): value is InventoryUpdate {
  return (
    isRecord(value) &&
    value.type === "inventory_update" &&
    isInventoryItem(value.item)
  );
}


function isSupportedEventVersion(value: unknown): boolean {
  return value === 1 || value === "1" || value === "1.0";
}


function isAnalyticsEvent(value: unknown): value is AnalyticsEventEnvelope {
  return (
    isRecord(value) &&
    typeof value.event_id === "string" &&
    typeof value.event_type === "string" &&
    isSupportedEventVersion(value.event_version) &&
    typeof value.occurred_at === "string" &&
    typeof value.producer === "string" &&
    isRecord(value.payload) &&
    (value.trace_id === undefined ||
      value.trace_id === null ||
      typeof value.trace_id === "string")
  );
}

function isValidUuid(value: unknown): value is string {
  return (
    typeof value === "string" &&
    /^[0-9a-f]{8}-[0-9a-f]{4}-4[0-9a-f]{3}-[89ab][0-9a-f]{3}-[0-9a-f]{12}$/i.test(
      value,
    )
  );
}

function isValidDateOnly(value: unknown): value is string {
  if (typeof value !== "string" || !/^\d{4}-\d{2}-\d{2}$/.test(value)) {
    return false;
  }

  try {
    return (
      new Date(`${value}T00:00:00.000Z`).toISOString().slice(0, 10) === value
    );
  } catch {
    return false;
  }
}


function isIncidentEvent(value: unknown): value is IncidentEvent {
  if (!isRecord(value) || !isRecord(value.payload)) {
    return false;
  }

  const payload = value.payload;

  return (
    value.event_type === "anomaly.incident" &&
    value.event_version === 1 &&
    value.producer === "anomaly-detection-service" &&
    isValidUuid(value.event_id) &&
    typeof value.occurred_at === "string" &&
    Number.isFinite(Date.parse(value.occurred_at)) &&
    typeof payload.incident_id === "string" &&
    /^INC-[0-9a-f]{12}$/.test(payload.incident_id) &&
    typeof payload.sku_id === "string" &&
    /^SKU-\d{6}$/.test(payload.sku_id) &&
    typeof payload.warehouse_id === "string" &&
    /^WH-[A-Z]{3}-\d{2}$/.test(payload.warehouse_id) &&
    (payload.type === "spike" || payload.type === "drop") &&
    typeof payload.state === "string" &&
    payload.state.length > 0 &&
    (payload.severity === "high" ||
      payload.severity === "medium" ||
      payload.severity === "low") &&
    isValidDateOnly(payload.first_seen) &&
    isValidDateOnly(payload.last_seen) &&
    payload.last_seen >= payload.first_seen &&
    Number.isInteger(payload.anomaly_count) &&
    (payload.anomaly_count as number) >= 1
  );
}

function getDedupKey(event: AnalyticsEventEnvelope): string {
  const episodeId = event.payload.episode_id;

  return event.event_type === "iot.anomaly.detected" &&
    typeof episodeId === "string"
    ? `iot.anomaly.detected:${episodeId}`
    : event.event_id;
}

function isDuplicateEvent(
  event: AnalyticsEventEnvelope,
  seenEventIds: Set<string>,
): boolean {
  const dedupKey = getDedupKey(event);

  if (seenEventIds.has(dedupKey)) {
    return true;
  }

  seenEventIds.add(dedupKey);

  if (seenEventIds.size > 100) {
    const oldestId = seenEventIds.values().next().value;

    if (oldestId !== undefined) {
      seenEventIds.delete(oldestId);
    }
  }

  return false;
}

// Real token expiries are minutes apart. A second 4401 within this window
// means a fresh token was rejected too, so stop instead of looping.
const AUTH_REFRESH_MIN_GAP_MS = 60_000;

export function useWebSocket({
  url,
  onMessage,
  onError,
  onAuthSessionRefreshed,
  autoReconnect = true,
  maxRetries = 5,
  requireToken = true,
}: UseWebSocketOptions) {
  const [connected, setConnected] = useState(false);
  const [isConnecting, setIsConnecting] = useState(false);
  const [failed, setFailed] = useState(false);

  const socketRef = useRef<WebSocket | null>(null);

  const retryCountRef = useRef(0);

  const reconnectTimerRef = useRef<ReturnType<typeof setTimeout> | null>(null);

  const onMessageRef = useRef(onMessage);
  const onErrorRef = useRef(onError);
  const onAuthSessionRefreshedRef = useRef(onAuthSessionRefreshed);

  useEffect(() => {
    onAuthSessionRefreshedRef.current = onAuthSessionRefreshed;
  }, [onAuthSessionRefreshed]);

  const connectRef = useRef<(() => void) | null>(null);
  const seenEventIdsRef = useRef(new Set<string>());
  const intentionalCloseRef = useRef(false);
  const lastAuthRefreshAtRef = useRef<number | null>(null);
  
  useEffect(() => {
    onMessageRef.current = onMessage;
  }, [onMessage]);

  useEffect(() => {
    onErrorRef.current = onError;
  }, [onError]);

  const retryConnection = useCallback(() => {
    if (!url) return;

    retryCountRef.current = 0;
    lastAuthRefreshAtRef.current = null;
    setFailed(false);
    intentionalCloseRef.current = true;

    if (reconnectTimerRef.current !== null) {
      clearTimeout(reconnectTimerRef.current);
      reconnectTimerRef.current = null;
    }

    const socket = socketRef.current;
    socketRef.current = null;

    if (socket) {
      socket.onopen = null;
      socket.onmessage = null;
      socket.onerror = null;
      socket.onclose = null;
      socket.close();
    }

    intentionalCloseRef.current = false;
    connectRef.current?.();
  }, [url]);

  useEffect(() => {
    if (!url) {
      return;
    }
    let isUnmounted = false;

    const clearReconnectTimer = () => {
      if (reconnectTimerRef.current !== null) {
        clearTimeout(reconnectTimerRef.current);
        reconnectTimerRef.current = null;
      }
    };

    const scheduleReconnect = (delay: number) => {
      if (isUnmounted) return;

      if (retryCountRef.current >= maxRetries) {
        setFailed(true);
        setIsConnecting(false);
        return;
      }

      retryCountRef.current += 1;
      setIsConnecting(false);

      reconnectTimerRef.current = setTimeout(() => {
        reconnectTimerRef.current = null;
        if (!isUnmounted) connect();
      }, delay);
    };

    const connect = () => {
      if (isUnmounted) {
        return;
      }

      clearReconnectTimer();
      setFailed(false);
      setIsConnecting(true);

      let socket: WebSocket;
      try {
        const token = getAuthSession()?.access_token;

        if (!token && requireToken) {
          console.error("[C3 WS] No valid access token. Connection skipped.");
          setConnected(false);
          setIsConnecting(false);
          setFailed(true);
          return;
        }
        const wsUrl = new URL(url);

        if (token) {
          wsUrl.searchParams.set("token", token);
        }
        
        socket = new WebSocket(wsUrl.toString());
      } catch {
        // Don't log the error object because its message can contain the token.
        console.error("[C3 WS] Could not create the WebSocket connection.");
        setConnected(false);
        setIsConnecting(false);

        if (autoReconnect) {
          const delay = Math.min(1000 * 2 ** retryCountRef.current, 30000);
          scheduleReconnect(delay);
        } else {
          setFailed(true);
        }

        return;
      }

      socketRef.current = socket;

      socket.onopen = () => {
        if (isUnmounted) return;

        setConnected(true);
        setIsConnecting(false);
        setFailed(false);
        retryCountRef.current = 0;
      };

      socket.onmessage = (event: MessageEvent) => {
        if (isUnmounted) {
          return;
        }
        let data: unknown;
        try {
          data = JSON.parse(String(event.data)) as unknown;
        } catch {
          console.error("Ignoring invalid WebSocket JSON.");
          return;
        }

        if (isInventoryUpdate(data)) {
          onMessageRef.current(data);
          return;
        }

        // Ignore malformed R15-M1 envelopes.
        if (!isAnalyticsEvent(data)) {
          console.error("Ignoring malformed analytics event:", data);
          return;
        }

        // Handle C5 incident events separately from ordinary alerts.
        if (data.event_type === "anomaly.incident") {
          if (!isIncidentEvent(data)) {
            console.error("Ignoring malformed anomaly incident event.");
            return;
          }

          if (isDuplicateEvent(data, seenEventIdsRef.current)) return;

          onMessageRef.current(data);
          return;
        }

        // Preserve existing C4 deduplication for ordinary analytics events.
        if (isDuplicateEvent(data, seenEventIdsRef.current)) return;

        const alert: AlertMessage | null = mapAnalyticsEventToAlert(data);

        // Unknown event types map to a generic alert (C6); the null check
        // only guards the type.
        if (alert) onMessageRef.current(alert);
      };

      socket.onerror = (error: Event) => {
        if (isUnmounted) return;
        
        // Don't log the event: event.target.url contains the token.
        console.error("[C3 WS] Gateway WebSocket error:");
        onErrorRef.current?.(error);
      };

      socket.onclose = (event: CloseEvent) => {
        if (isUnmounted) return;

        socketRef.current = null;
        setConnected(false);
        setIsConnecting(false);

        if (event.code !== 1000 && event.code !== 1001) {
          console.warn("[C3 WS] Gateway WebSocket closed:", {
            code: event.code,
            reason: event.reason,
          });
        }

        if (intentionalCloseRef.current || event.code === 1000) {
          return;
        }

        // Forbidden: do not retry automatically.
        if (event.code === 4403) {
          setFailed(true);
          return;
        }

       // Unauthorized: refresh the JWT before reconnecting.
        if (event.code === 4401) {
          const now = Date.now();
          const lastRefreshAt = lastAuthRefreshAtRef.current;

          if (
            !requireToken ||
            (lastRefreshAt !== null &&
              now - lastRefreshAt < AUTH_REFRESH_MIN_GAP_MS)
          ) {
            setFailed(true);
            return;
          }

          lastAuthRefreshAtRef.current = now;
          setIsConnecting(true);

          void refreshAuthSession()
            .then((refreshedSession) => {
              if (isUnmounted) return;

              onAuthSessionRefreshedRef.current?.(refreshedSession);
              connect();
            })
            .catch(() => {
              if (isUnmounted) return;

              console.error(
                "[C3 WS] Authentication refresh failed."
              );
              setFailed(true);
              setIsConnecting(false);
            });

          return;
        }

        if (!autoReconnect) {
          setFailed(true);
          return;
        }

        // Rate limited: wait 60 seconds before trying again.
        if (event.code === 4429) {
          scheduleReconnect(60000);
          return;
        }

        // Abnormal closure: exponential backoff, capped at 30 seconds.
        const delay = Math.min(1000 * 2 ** retryCountRef.current, 30000);
        scheduleReconnect(delay);
      };
    };

    connectRef.current = connect;
    connect();

    return () => {
      isUnmounted = true;
      connectRef.current = null;
      clearReconnectTimer();

      const socket = socketRef.current;
      socketRef.current = null;

      if (socket) {
        socket.onopen = null;
        socket.onmessage = null;
        socket.onerror = null;
        socket.onclose = null;
        socket.close(1000, "Component unmounted");
      }
    };
  }, [url, autoReconnect, maxRetries, requireToken]);

  return {
    connected: Boolean(url) && connected,
    isConnecting: Boolean(url) && isConnecting,
    failed: Boolean(url) && failed,
    retryConnection
  };
}
