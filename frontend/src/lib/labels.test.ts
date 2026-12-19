import { expect, it } from "vitest";
import { label } from "./labels";

it("labels API keys", () => {
  expect(label("mf_folio")).toBe("Mutual funds");
  expect(label("needs_password")).toBe("Needs password");
  expect(label("amazon_pay")).toBe("Amazon Pay");
  expect(label("bank_alerts")).toBe("Bank alerts"); // unknown keys are title-cased
});
