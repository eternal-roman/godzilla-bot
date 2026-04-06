export interface WsMessage {
  type: string;
  ts: string;
  data: Record<string, unknown>;
}
