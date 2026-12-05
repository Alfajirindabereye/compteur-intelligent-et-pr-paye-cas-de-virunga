import { describe, expect, it } from "vitest";
import { formatKeypadInput, groupKeypadCode, isCompleteKeypadCode } from "./keypadCode";

describe("keypadCode", () => {
  it("groups the 20 digits by four for reading and dictation", () => {
    expect(groupKeypadCode("17298857019043611650")).toBe("1729 8857 0190 4361 1650");
  });

  it("keeps only digits while typing, at most 20", () => {
    expect(formatKeypadInput("1729-8857 01a90")).toBe("1729 8857 0190");
    expect(formatKeypadInput("1".repeat(25)).replace(/ /g, "")).toHaveLength(20);
  });

  it("is complete only with 20 digits, or an old VSE token", () => {
    expect(isCompleteKeypadCode("1729 8857 0190 4361 165")).toBe(false);
    expect(isCompleteKeypadCode("1729 8857 0190 4361 1650")).toBe(true);
    expect(isCompleteKeypadCode("VSE.abc.def")).toBe(true);
    expect(formatKeypadInput(" VSE.abc.def ")).toBe("VSE.abc.def");
  });
});
