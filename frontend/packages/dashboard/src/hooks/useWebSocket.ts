import { useCallback, useEffect, useRef, useState } from "react";
import type {
  AlertMessage,
  AnalyticsEventEnvelope,
  WebSocketMessage,
} from "../types/forecast";
import { mapAnalyticsEventToAlert } from "../utils/alertMapper";
import {
  getAuthSession,
  refreshAuthSession,
  type AuthSession,
} from "../api/auth";
import type { IncidentEvent } from "../types/incident";
import {
  zAnalyticsEventEnvelope,
  zAnomalyIncidentEvent,
  zInventoryUpdate,
} from "../api/websocketSchemas";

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

const SUPPORTED_INCIDENT_TYPES = [
  "spike",
  "drop",
  "shipment_delay",
  "systemic",
];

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

  const reconnectTimerRef = useRef<ReturnType<typeof setTimeout> | null>(
    null,
  );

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

        if (!isUnmounted) {
          connect();
        }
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
          const delay = Math.min(
            1000 * 2 ** retryCountRef.current,
            30000,
          );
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
        if (isUnmounted) return;

        let parsed: unknown;

        try {
          parsed = JSON.parse(String(event.data));
        } catch {
          console.warn("Ignoring invalid WebSocket JSON.");
          return;
        }

        // Validate inventory updates first.
        const inventoryResult = zInventoryUpdate.safeParse(parsed);

        if (inventoryResult.success) {
          onMessageRef.current(inventoryResult.data);
          return;
        }

        // Validate the common analytics event envelope.
        const envelopeResult = zAnalyticsEventEnvelope.safeParse(parsed);

        if (!envelopeResult.success) {
          console.warn("Ignoring invalid WebSocket event.");
          return;
        }

        const data = envelopeResult.data;

        // Handle Anomaly Detector incident events separately.
        if (data.event_type === "anomaly.incident") {
          const incidentType = data.payload.type;

          // Ignore unknown incident types for forward compatibility.
          if (
            typeof incidentType !== "string" ||
            !SUPPORTED_INCIDENT_TYPES.includes(incidentType)
          ) {
            return;
          }

          const incidentResult = zAnomalyIncidentEvent.safeParse(data);

          if (!incidentResult.success) {
            console.warn("Ignoring invalid anomaly incident event.");
            return;
          }

          if (isDuplicateEvent(data, seenEventIdsRef.current)) {
            return;
          }

          const incident: IncidentEvent = incidentResult.data;
          onMessageRef.current(incident);
          return;
        }

        // Preserve existing deduplication for ordinary analytics events.
        if (isDuplicateEvent(data, seenEventIdsRef.current)) {
          return;
        }

        const alert: AlertMessage | null =
          mapAnalyticsEventToAlert(data);

        if (alert) {
          onMessageRef.current(alert);
        }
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

              console.error("[C3 WS] Authentication refresh failed.");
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
        const delay = Math.min(
          1000 * 2 ** retryCountRef.current,
          30000,
        );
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
    retryConnection,
  };
}
