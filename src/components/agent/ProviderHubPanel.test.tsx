import { render, screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { beforeEach, describe, expect, it, vi } from "vitest";
import type { LLMProviderListResult, LLMProviderProfile, LLMRoutingConfig } from "../../types";

const mockAgentApi = vi.hoisted(() => ({
  listProviders: vi.fn(),
  createProvider: vi.fn(),
  updateProvider: vi.fn(),
  deleteProvider: vi.fn(),
  testProvider: vi.fn(),
  testAllProviders: vi.fn(),
  fetchProviderModels: vi.fn(),
  getRouting: vi.fn(),
  saveRouting: vi.fn(),
  exportProviders: vi.fn(),
  importProviders: vi.fn()
}));

vi.mock("../../lib/agent-api", () => ({
  agentApi: mockAgentApi
}));

import { ProviderHubPanel } from "./ProviderHubPanel";

const deepseekProvider: LLMProviderProfile = {
  id: "p-deepseek",
  name: "DeepSeek 官方",
  preset: "deepseek",
  protocol: "openai_compatible",
  baseUrl: "https://api.deepseek.com/v1",
  apiKeySet: true,
  apiMode: "chat_completions",
  apiPath: "",
  authHeaderName: "Authorization",
  authHeaderPrefix: "Bearer",
  extraHeaders: "",
  extraBody: "",
  defaultModel: "deepseek-chat",
  models: [
    { id: "deepseek-chat", label: "deepseek-chat", tiers: ["fast", "balanced"], enabled: true },
    { id: "deepseek-reasoner", label: "deepseek-reasoner", tiers: ["reasoning"], enabled: true }
  ],
  enabled: true,
  sortOrder: 1,
  lastStatus: "ok",
  lastLatencyMs: 210,
  lastError: "",
  lastCheckedAt: "2026-12-03T00:00:00Z",
  createdAt: "2026-12-03T00:00:00Z",
  updatedAt: "2026-12-03T00:00:00Z"
};

const initialRouting: LLMRoutingConfig = {
  defaultTier: "balanced",
  autoRoutingEnabled: true,
  slots: {
    fast: { providerId: "p-deepseek", model: "deepseek-chat" },
    balanced: { providerId: "p-deepseek", model: "deepseek-chat" },
    reasoning: { providerId: "p-deepseek", model: "deepseek-reasoner" }
  },
  translation: { providerId: "", model: "" },
  fallbacks: []
};

const listPayload: LLMProviderListResult = {
  items: [deepseekProvider],
  total: 1,
  presets: [
    {
      id: "openai",
      name: "OpenAI 官方",
      protocol: "openai_compatible",
      baseUrl: "https://api.openai.com/v1",
      apiMode: "chat_completions",
      suggestedModels: ["gpt-4.1-mini", "o3-mini"]
    }
  ],
  routing: initialRouting
};

beforeEach(() => {
  vi.clearAllMocks();
  mockAgentApi.listProviders.mockResolvedValue(listPayload);
  mockAgentApi.createProvider.mockResolvedValue({
    ...deepseekProvider,
    id: "p-openai",
    name: "OpenAI 官方",
    preset: "openai",
    baseUrl: "https://api.openai.com/v1",
    defaultModel: "gpt-4.1-mini"
  });
  mockAgentApi.testAllProviders.mockResolvedValue({
    items: [{ ok: true, providerId: "p-deepseek", providerName: "DeepSeek 官方", latencyMs: 145, message: "ok" }]
  });
  mockAgentApi.saveRouting.mockImplementation(async (cfg: LLMRoutingConfig) => cfg);
});

describe("ProviderHubPanel", () => {
  it("renders providers, creates a new provider from preset, runs test-all, and saves routing with fallback", async () => {
    const user = userEvent.setup();
    const setMessage = vi.fn();

    render(<ProviderHubPanel setMessage={setMessage} />);

    expect(await screen.findByText("210ms")).toBeInTheDocument();
    expect(screen.getAllByText("DeepSeek 官方").length).toBeGreaterThanOrEqual(1);

    // Test all providers
    await user.click(screen.getByRole("button", { name: /全渠道测活/ }));
    await waitFor(() => expect(mockAgentApi.testAllProviders).toHaveBeenCalledTimes(1));

    // Create provider from preset
    await user.click(screen.getByRole("button", { name: /\+ OpenAI 官方/ }));
    expect(screen.getByTestId("provider-editor")).toBeInTheDocument();
    await user.click(screen.getByRole("button", { name: /保存渠道/ }));
    await waitFor(() =>
      expect(mockAgentApi.createProvider).toHaveBeenCalledWith(
        expect.objectContaining({
          name: "OpenAI 官方",
          preset: "openai",
          baseUrl: "https://api.openai.com/v1",
          defaultModel: "gpt-4.1-mini"
        })
      )
    );

    // Add fallback chain entry and save routing
    await user.click(screen.getByRole("button", { name: /添加备用线路/ }));
    await user.click(screen.getByRole("button", { name: /保存路由与回退配置/ }));
    await waitFor(() =>
      expect(mockAgentApi.saveRouting).toHaveBeenCalledWith(
        expect.objectContaining({
          autoRoutingEnabled: true,
          translation: { providerId: "", model: "" },
          fallbacks: [{ providerId: "p-deepseek", model: "deepseek-chat" }]
        })
      )
    );
  });

  it("allows specifying a dedicated translation provider and model or following fast tier", async () => {
    const user = userEvent.setup();
    const setMessage = vi.fn();

    render(<ProviderHubPanel setMessage={setMessage} />);

    const trProviderSelect = await screen.findByLabelText("划词翻译供应商");
    const trModelInput = screen.getByLabelText("划词翻译模型");
    expect(trProviderSelect).toHaveValue("");
    expect(trModelInput).toBeDisabled();

    await user.selectOptions(trProviderSelect, "p-deepseek");
    expect(trModelInput).toBeEnabled();
    expect(trModelInput).toHaveValue("deepseek-chat");

    await user.clear(trModelInput);
    await user.type(trModelInput, "deepseek-reasoner");
    await user.click(screen.getByRole("button", { name: /保存路由与回退配置/ }));

    await waitFor(() =>
      expect(mockAgentApi.saveRouting).toHaveBeenCalledWith(
        expect.objectContaining({
          translation: { providerId: "p-deepseek", model: "deepseek-reasoner" }
        })
      )
    );

    await user.selectOptions(trProviderSelect, "");
    expect(trModelInput).toBeDisabled();
  });
});
