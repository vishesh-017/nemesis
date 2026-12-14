import { useCallback, useEffect, useRef, useState } from 'react';
import type { TerminalStateSnapshot } from '../types/nemesis';

export type WsConnectionState = 'CONNECTING' | 'CONNECTED' | 'RECONNECTING';

export async function apiRequest<T>(path: string, options?: RequestInit): Promise<T> {
  const res = await fetch(path, {
    headers: { 'Content-Type': 'application/json' },
    ...options,
  });
  if (!res.ok) {
    const errText = await res.text();
    let msg = `Request failed (${res.status})`;
    try {
      const parsed = JSON.parse(errText);
      if (parsed.detail) msg = String(parsed.detail);
    } catch {
      if (errText) msg = errText;
    }
    throw new Error(msg);
  }
  return (await res.json()) as T;
}

export function useNemesisSocket() {
  const [snapshot, setSnapshot] = useState<TerminalStateSnapshot | null>(null);
  const [wsState, setWsState] = useState<WsConnectionState>('CONNECTING');
  const [error, setError] = useState<string | null>(null);
  const wsRef = useRef<WebSocket | null>(null);
  const reconnectTimer = useRef<number | null>(null);

  const refreshState = useCallback(async () => {
    try {
      const data = await apiRequest<TerminalStateSnapshot>('/api/state');
      setSnapshot(data);
      setError(null);
    } catch (err) {
      setError(err instanceof Error ? err.message : 'Failed to connect');
    }
  }, []);

  useEffect(() => {
    let disposed = false;

    const connect = () => {
      if (disposed) return;
      const proto = window.location.protocol === 'https:' ? 'wss:' : 'ws:';
      const wsUrl = `${proto}//${window.location.host}/ws/stream`;
      setWsState((prev) => (prev === 'CONNECTED' ? 'CONNECTED' : 'CONNECTING'));

      const ws = new WebSocket(wsUrl);
      wsRef.current = ws;

      ws.onopen = () => {
        if (!disposed) {
          setWsState('CONNECTED');
          setError(null);
        }
      };

      ws.onmessage = (event) => {
        if (disposed) return;
        try {
          const msg = JSON.parse(event.data);
          if (msg.type === 'SNAPSHOT' && msg.payload) {
            setSnapshot(msg.payload as TerminalStateSnapshot);
          }
        } catch {
          // Ignore keepalive frames
        }
      };

      ws.onerror = () => {
        if (!disposed) setWsState('RECONNECTING');
      };

      ws.onclose = () => {
        if (disposed) return;
        setWsState('RECONNECTING');
        reconnectTimer.current = window.setTimeout(connect, 1800);
      };
    };

    refreshState();
    const delay = window.setTimeout(connect, 30);
    const ping = window.setInterval(() => {
      if (wsRef.current && wsRef.current.readyState === WebSocket.OPEN) {
        wsRef.current.send('PING');
      }
    }, 15000);

    return () => {
      disposed = true;
      window.clearTimeout(delay);
      window.clearInterval(ping);
      if (reconnectTimer.current !== null) window.clearTimeout(reconnectTimer.current);
      if (wsRef.current) wsRef.current.close();
    };
  }, [refreshState]);

  const applySnapshot = useCallback((next: TerminalStateSnapshot) => {
    setSnapshot(next);
  }, []);

  return { snapshot, wsState, error, setError, refreshState, applySnapshot };
}
