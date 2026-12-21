import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { createElement } from "react";
import { renderToStaticMarkup } from "react-dom/server";
import { apiBase, getLocalMarket, marketQuery, postLocalPosition } from "./localApi";
import { LocalApiPanel } from "../components/LocalApiPanel";

vi.mock("../types/riskContract", () => ({
  parseRiskWebBundle: (input: unknown) => input,
}));

const market = {
  venue: "binance_um" as const,
  instrument_type: "usd_m_perpetual" as const,
  symbol: "BTCUSDT", horizon: "24H" as const,
  max_age_seconds: 900,
};

beforeEach(() => vi.stubGlobal("fetch", vi.fn()));
afterEach(() => vi.unstubAllGlobals());

describe("P4 local-only API client", () => {
  it("rejects invalid ports and builds only a literal 127.0.0.1 endpoint", () => {
    expect(apiBase(8765)).toBe("http://127.0.0.1:8765/api/v1");
    for (const p of [0, -1, 65536, 1.5, NaN]) {
      expect(() => apiBase(p)).toThrow();
    }
    expect(marketQuery(market)).toContain("max_age_seconds=900");
    expect(marketQuery(market)).not.toContain("as_of_utc");
  });

  it("retains the exact API raw JSON for download and manual file import", async () => {
    const raw = '{\n  "snapshot_digest": "snap_fixture",\n  "live_trading": "DISABLED"\n}\n';
    const fetchMock = vi.mocked(fetch);
    fetchMock.mockResolvedValueOnce({
      ok: true, status: 200, text: async () => raw,
    } as Response);
    const result = await getLocalMarket(8765, market);
    expect(result.rawText).toBe(raw);
    expect(result.bundle.snapshot_digest).toBe("snap_fixture");
    expect(fetchMock).toHaveBeenCalledWith(
      "http://127.0.0.1:8765/api/v1/market-risk?" + marketQuery(market),
      expect.objectContaining({ method: "GET", cache: "no-store" }),
    );
  });

  it("POST sends only explicitly entered hypothetical position fields", async () => {
    const fetchMock = vi.mocked(fetch);
    fetchMock.mockResolvedValueOnce({
      ok: true, status: 200, text: async () => '{"snapshot_digest":"pos"}\n',
    } as Response);
    await postLocalPosition(8765, {
      ...market, decision_origin: "HYPOTHETICAL_USER_PLAN",
      position: { side: "LONG", entry_price: 60000, quantity_base: 0.1 },
    });
    const [, options] = fetchMock.mock.calls[0];
    expect(options?.method).toBe("POST");
    const body = JSON.parse(String(options?.body));
    expect(body).not.toHaveProperty("as_of_utc");
    expect(body).not.toHaveProperty("cost_assumptions");
    expect(body.position.entry_price).toBe(60000);
  });

  it("rejects HTTP 503 instead of presenting a fabricated market bundle", async () => {
    vi.mocked(fetch).mockResolvedValueOnce({
      ok: false, status: 503, text: async () => '{"error":{"code":"SOURCE_UNAVAILABLE"}}',
    } as Response);
    await expect(getLocalMarket(8765, market)).rejects.toThrow("Native-PIT");
  });

  it("does not initiate API access or disable P3 upload by default", () => {
    const html = renderToStaticMarkup(createElement(LocalApiPanel, {
      selection: { symbol: "BTCUSDT", instrumentType: "usd_m_perpetual", horizon: "24H" },
      onLoaded: () => undefined, onError: () => undefined,
    }));
    expect(html).toContain("Bật API");
    expect(html).not.toContain("Làm mới thủ công");
    expect(fetch).not.toHaveBeenCalled();
  });
});
