import { afterEach, describe, expect, it, vi } from "vitest";
import { agentApi } from "./agent-api";
import type { AgentSseEvent } from "../types";

afterEach(() => {
  vi.unstubAllGlobals();
});

describe("agentApi.streamTurn SSE resilience", () => {
  it("wraps mid-stream reader network errors with actionable diagnostic context", async () => {
    const encoder = new TextEncoder();
    let reads = 0;
    const fakeReader = {
      read: vi.fn(async () => {
        reads += 1;
        if (reads === 1) {
          return {
            done: false,
            value: encoder.encode(
              'event: turn_start\ndata: {"sessionId":"s1","turnId":"t1","userMessageId":1,"assistantMessageId":2,"approvalMode":"confirm"}\n\n'
            )
          };
        }
        throw new TypeError("network error");
      }),
      cancel: vi.fn(async () => undefined)
    };

    vi.stubGlobal(
      "fetch",
      vi.fn(async () => ({
        ok: true,
        status: 200,
        body: { getReader: () => fakeReader }
      }))
    );

    const seenEvents: AgentSseEvent[] = [];
    await expect(
      agentApi.streamTurn("s1", { input: "测试流中断" }, (evt) => {
        seenEvents.push(evt);
      })
    ).rejects.toThrow(/流式响应连接中断.*原始错误：network error/);

    expect(seenEvents).toHaveLength(1);
    expect(seenEvents[0].event).toBe("turn_start");
  });

  it("ignores SSE comment keepalive frames without error", async () => {
    const encoder = new TextEncoder();
    let reads = 0;
    const fakeReader = {
      read: vi.fn(async () => {
        reads += 1;
        if (reads === 1) {
          return {
            done: false,
            value: encoder.encode(
              ': keepalive\n\nevent: delta\ndata: {"text":"ok"}\n\n'
            )
          };
        }
        return { done: true, value: undefined };
      }),
      cancel: vi.fn(async () => undefined)
    };

    vi.stubGlobal(
      "fetch",
      vi.fn(async () => ({
        ok: true,
        status: 200,
        body: { getReader: () => fakeReader }
      }))
    );

    const seenEvents: AgentSseEvent[] = [];
    await agentApi.streamTurn("s1", { input: "测试心跳" }, (evt) => {
      seenEvents.push(evt);
    });

    expect(seenEvents).toEqual([{ event: "delta", data: { text: "ok" } }]);
  });
});
