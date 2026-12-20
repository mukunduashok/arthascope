import { describe, expect, it } from "vitest";
import { type EntryForm, formFrom, toBody } from "./model";

describe("recurring entry form", () => {
  const form: EntryForm = {
    name: " Rent ",
    direction: "payment",
    amount: "20000",
    frequency: "monthly",
    due_on: "2026-12-05",
    category_id: "",
  };

  it("signs the amount by direction and trims the name", () => {
    expect(toBody(form)).toEqual({
      name: "Rent",
      amount: "-20000",
      frequency: "monthly",
      due_on: "2026-12-05",
      category_id: null,
    });
    expect(toBody({ ...form, direction: "income", category_id: "7" })).toMatchObject({
      amount: "20000",
      category_id: 7,
    });
  });

  it("says what is missing instead of sending it", () => {
    expect(toBody({ ...form, name: " " })).toBeTypeOf("string");
    expect(toBody({ ...form, amount: "0" })).toBeTypeOf("string");
    expect(toBody({ ...form, amount: "-5" })).toBeTypeOf("string");
    expect(toBody({ ...form, due_on: "" })).toBeTypeOf("string");
  });

  it("opens a transaction or an entry as a payment or income without the sign", () => {
    const debit = formFrom({
      name: "Netflix",
      amount: "-649.00",
      frequency: "monthly",
      due_on: "2026-12-05",
    });
    expect(debit).toMatchObject({ direction: "payment", amount: "649", category_id: "" });
    const entry = { name: "Salary", amount: "90000", frequency: "monthly" as const, due_on: "2026-12-31" };
    expect(formFrom({ ...entry, category_id: 7 })).toMatchObject({
      direction: "income",
      amount: "90000",
      category_id: "7",
    });
  });
});
