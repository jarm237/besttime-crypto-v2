import { describe, expect, it } from "vitest";
import { describeDataState, formatDate, formatFraction, formatPrice, formatShock, humanReason, usable } from "./viText";

describe("Định dạng tiếng Việt và bảo vệ dữ liệu", () => {
  it("không biến dữ liệu thiếu thành số 0", () => {
    expect(formatPrice(null)).toBe("Chưa có số liệu");
    expect(formatFraction(undefined)).toBe("Chưa có số liệu");
    expect(formatPrice(Number.NaN)).toBe("Chưa có số liệu");
    expect(usable({status:"INSUFFICIENT_DATA", value: 0} as never)).toBe(false);
    expect(usable({status:"VALID", value: 0} as never)).toBe(true);
  });
  it("chỉ định dạng đơn vị số đã tính ở Python", () => {
    expect(formatFraction(0.011)).toContain("1,1");
    expect(formatShock(-10)).toContain("-10");
    expect(formatPrice(59983.7)).toContain("59.983,70");
  });
  it("không mô tả dữ liệu lịch sử là dữ liệu trực tiếp", () => {
    expect(describeDataState("HISTORICAL_REPLAY").title).toBe("Dữ liệu lịch sử");
    expect(describeDataState("STALE").tone).toBe("warning");
    expect(humanReason("MISSING_AVAILABILITY_TIMESTAMP")).toMatch(/Thiếu thời điểm/);
    expect(formatDate("2026-11-30T00:00:00Z")).toContain("30/11/2026");
  });
});
