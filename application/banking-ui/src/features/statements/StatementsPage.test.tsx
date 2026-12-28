import { describe, expect, it, vi } from "vitest";
import { screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { http, HttpResponse } from "msw";
import { server } from "../../test/server";
import { renderRoute } from "../../test/render";
import { StatementsPage } from "./StatementsPage";
import { isoDate } from "./period";

const API = "http://api.test/api/v1";
const today = isoDate(new Date());
const monthAgo = isoDate(new Date(Date.now() - 30 * 86_400_000));

function open(url: string) {
  return renderRoute(<StatementsPage />, { path: "/statements", url });
}


describe("StatementsPage", () => {
  it("shows opening, totals and closing, and only posted transfers, oldest first with running balances", async () => {
    open(`/statements?account=ACC1001&from=${monthAgo}&to=${today}`);
    const table = await screen.findByRole("table");
    const rows = within(table).getAllByRole("row").slice(1) as HTMLTableRowElement[];
    // ACC1001's mock activity: -250 to ACC1002, +60 from ACC2001, +1200 from ACC1002. The FAILED and
    // PENDING_REVIEW transfers moved no money and are absent.
    expect(rows.map((r) => r.cells[1].textContent)).toEqual([
      "Transfer to •••• 1002",
      "Transfer from •••• 2001",
      "Transfer from •••• 1002",
    ]);
    expect(rows.map((r) => r.cells[4].textContent)).toEqual(["$1,190.75", "$1,250.75", "$2,450.75"]);
    const figures = screen.getByLabelText("Summary");
    expect(figures).toHaveTextContent("Opening balance$1,440.75");
    expect(figures).toHaveTextContent("Money in (2)$1,260.00");
    expect(figures).toHaveTextContent("Money out (1)$250.00");
    expect(figures).toHaveTextContent("Closing balance$2,450.75");
    expect(table).not.toHaveTextContent(/ACC\d{4}/);
  });

  it("links each line to its transfer", async () => {
    const user = userEvent.setup();
    open(`/statements?account=ACC1001&from=${monthAgo}&to=${today}`);
    await user.click(await screen.findByRole("link", { name: "Transfer from •••• 2001" }));
    expect(await screen.findByText(/^Transfer detail page /)).toBeInTheDocument();
  });

  it("opens this month straight away from an account link", async () => {
    open("/statements?account=ACC1002");
    expect(await screen.findByRole("heading", { name: /Statement for/ })).toHaveTextContent("•••• 1002");
  });

  it("validates the period locally and requests nothing", async () => {
    const user = userEvent.setup();
    let requested = false;
    server.use(http.get(`${API}/accounts/:id/statement`, () => { requested = true; return HttpResponse.json({}); }));
    open("/statements");
    await screen.findByRole("option", { name: "•••• 1001" });

    await user.clear(screen.getByLabelText("From"));
    await user.type(screen.getByLabelText("From"), "2026-10-05");
    await user.clear(screen.getByLabelText("To"));
    await user.type(screen.getByLabelText("To"), "2026-10-01");
    await user.click(screen.getByRole("button", { name: "View statement" }));

    expect(screen.getByRole("alert")).toHaveTextContent("The start date must be on or before the end date.");
    expect(requested).toBe(false);
  });

  it("a quick period fills the dates and loads the statement", async () => {
    const user = userEvent.setup();
    open("/statements");
    await screen.findByRole("option", { name: "•••• 1001" });
    await user.click(screen.getByRole("button", { name: "This month" }));
    expect(await screen.findByRole("heading", { name: /Statement for/ })).toBeInTheDocument();
    expect(screen.getByLabelText("To")).toHaveValue(today);
  });

  it("says so when no money moved", async () => {
    open("/statements?account=ACC1003&from=" + monthAgo + "&to=" + today);
    expect(await screen.findByText("No money moved in this period")).toBeInTheDocument();
    expect(screen.getByLabelText("Summary")).toHaveTextContent("Opening balance$500.00");
  });

  it("shows the server's message when the range has too many entries", async () => {
    server.use(
      http.get(`${API}/accounts/:id/statement`, () =>
        HttpResponse.json({ code: "STATEMENT_TOO_LARGE", message: "The statement has too many entries. Choose a shorter date range.",
          correlationId: "c", timestamp: "" }, { status: 422 }),
      ),
    );
    open(`/statements?account=ACC1001&from=${monthAgo}&to=${today}`);
    expect(await screen.findByText("The statement has too many entries. Choose a shorter date range.")).toBeInTheDocument();
  });

  it("another customer's account is not found", async () => {
    open(`/statements?account=ACC2001&from=${monthAgo}&to=${today}`);
    expect(await screen.findByText("The requested resource was not found.")).toBeInTheDocument();
  });

  it("downloads the CSV without another request", async () => {
    const user = userEvent.setup();
    const created: Blob[] = [];
    const original = URL.createObjectURL;
    URL.createObjectURL = (b: Blob) => { created.push(b); return "blob:x"; };
    URL.revokeObjectURL = () => {};
    const click = vi.spyOn(HTMLAnchorElement.prototype, "click").mockImplementation(() => {}); // jsdom cannot navigate
    open(`/statements?account=ACC1001&from=${monthAgo}&to=${today}`);
    await screen.findByRole("table");
    await user.click(screen.getByRole("button", { name: "Download CSV" }));
    await waitFor(() => expect(created).toHaveLength(1));
    const text = await new Promise<string>((resolve) => {
      const reader = new FileReader();
      reader.onload = () => resolve(String(reader.result));
      reader.readAsText(created[0]);
    });
    expect(text).toContain('"Transfer from •••• 2001","60.00"');
    expect(click).toHaveBeenCalledOnce();
    URL.createObjectURL = original;
    click.mockRestore();
  });
});
