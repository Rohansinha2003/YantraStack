import { fireEvent, render, screen, within } from "@testing-library/react";
import { useState } from "react";
import { describe, expect, it, vi } from "vitest";
import { LineChart } from "@/components/charts/line-chart";
import { ParamFields } from "@/components/machine/param-fields";
import { Checks, summary } from "@/components/machine/checks";
import { Button } from "@/components/ui/button";
import { Segmented } from "@/components/ui/input";
import { Dialog, TooltipProvider } from "@/components/ui/overlay";
import { Loaded, Meter, State } from "@/components/ui/panel";
import type { Param } from "@/lib/api";
import { fill, type Form } from "@/lib/params";

const param = (p: Partial<Param>): Param => ({ type: "number", unit: null, frame: null, required: false, help: "", min: null, max: null, length: null, enum: null, default: null, ...p }) as Param;

describe("fields for arguments", () => {
  const params = { object_id: param({ type: "string", help: "What to pick up" }), pick: param({ type: "vector3", unit: "m", frame: "world" }), yaw: param({ unit: "rad", help: "Turn of the gripper", min: -Math.PI, max: Math.PI }) };
  function Demo({ onForm }: { onForm: (form: Form) => void }) {
    const [form, setForm] = useState(() => fill(params, { length: "mm", angle: "deg" })), [chosen, setChosen] = useState<string[]>([]);
    return <TooltipProvider><ParamFields params={params} form={form} onChange={(f) => { setForm(f); onForm(f); }} groups={[["object_id", "pick"]]} chosen={chosen} onChoose={setChosen} problems={{ yaw: "Enter a number" }} /></TooltipProvider>;
  }
  it("have names, units and explanations, and say what is wrong", () => {
    const seen = vi.fn();
    render(<Demo onForm={seen} />);
    const yaw = screen.getByLabelText(/^Yaw/);
    expect(yaw.getAttribute("aria-invalid")).toBe("true");
    expect(document.getElementById(yaw.getAttribute("aria-describedby")!)!.textContent).toBe("Enter a number");
    fireEvent.change(yaw, { target: { value: "45" } });
    expect(seen).toHaveBeenLastCalledWith(expect.objectContaining({ yaw: "45" }));
  });
  it("ask for one of several ways to say the same", () => {
    render(<Demo onForm={() => {}} />);
    expect(screen.getByLabelText("Object")).toBeTruthy();
    expect(screen.queryByLabelText("Pick x")).toBeNull();
    fireEvent.click(screen.getByRole("radio", { name: "Pick at a point" }));
    expect(screen.queryByLabelText("Object")).toBeNull();
    expect(screen.getByLabelText("Pick y")).toBeTruthy();
  });
});

describe("charts", () => {
  it("can be read with the keyboard", () => {
    const plain = globalThis.ResizeObserver;
    globalThis.ResizeObserver = class { constructor(private readonly tell: ResizeObserverCallback) {} observe() { this.tell([{ contentRect: { width: 600 } } as ResizeObserverEntry], this as unknown as ResizeObserver); } unobserve() {} disconnect() {} };
    const at = Date.UTC(2026, 0, 1), points = [20, 21, 25].map((value, i) => ({ at: at + i * 1000, value }));
    render(<LineChart label="Temperature" unit="degC" lines={[{ name: "Temperature", slot: 1, points }]} />);
    const chart = screen.getByRole("img", { name: /Temperature/ });
    fireEvent.keyDown(chart, { key: "ArrowLeft" });
    expect(screen.getByRole("status").textContent).toContain("21\u202f°C");
    fireEvent.keyDown(chart, { key: "Escape" });
    expect(screen.queryByRole("status")).toBeNull();
    globalThis.ResizeObserver = plain;
  });
});

describe("states", () => {
  it("are never told by colour alone", () => {
    const { container } = render(<><State tone="crit">Fault</State><State tone="good">Online</State></>);
    expect(container.textContent).toBe("FaultOnline");
    expect(container.querySelector("svg")!.getAttribute("aria-hidden")).toBe("true");
  });
  it("of checks put problems first", () => {
    const items = [{ check: "disk", result: "ok", message: "" }, { check: "api", result: "fail", message: "It is missing." }, { check: "camera", result: "skip", message: "" }];
    render(<Checks items={items} />);
    expect(screen.getAllByRole("listitem")[0]!.textContent).toContain("API and Studio");
    expect(summary(items)).toBe("1 failed");
  });
  it("meters stay inside their limits", () => {
    render(<Meter value={1.7} label="Memory" />);
    expect(screen.getByRole("meter", { name: "Memory" }).getAttribute("aria-valuenow")).toBe("100");
  });
  it("tell apart loading, failed, empty and there", () => {
    const again = vi.fn(), show = (query: { data: number[] | undefined; error: Error | null }) => render(<Loaded query={{ ...query, refetch: again }} what="The list" empty={<p>Nothing</p>}>{(d) => <p>{d.length} items</p>}</Loaded>);
    expect(show({ data: undefined, error: null }).container.querySelector("[role=status]")).toBeTruthy();
    show({ data: undefined, error: new Error("No answer.") });
    fireEvent.click(screen.getByRole("button", { name: "Try again" }));
    expect(again).toHaveBeenCalledOnce();
    show({ data: [], error: null });
    expect(screen.getByText("Nothing")).toBeTruthy();
    show({ data: [1, 2], error: new Error("old") });
    expect(screen.getByText("2 items")).toBeTruthy();
  });
});

describe("controls", () => {
  it("are blocked while they work", () => {
    const click = vi.fn();
    render(<Button busy onClick={click}>Save</Button>);
    fireEvent.click(screen.getByRole("button"));
    expect(click).not.toHaveBeenCalled();
  });
  it("show which of a few choices is active", () => {
    const change = vi.fn();
    render(<Segmented label="Units" value="mm" onChange={change} options={[{ value: "mm", label: "Millimetres" }, { value: "m", label: "Metres" }]} />);
    expect(within(screen.getByRole("radiogroup", { name: "Units" })).getByRole("radio", { name: "Millimetres" }).getAttribute("aria-checked")).toBe("true");
    fireEvent.click(screen.getByRole("radio", { name: "Metres" }));
    expect(change).toHaveBeenCalledWith("m");
  });
  it("dialogs start at the first field and close with Escape", () => {
    const change = vi.fn();
    render(<Dialog open onOpenChange={change} title="Add a person"><input aria-label="Name" /></Dialog>);
    expect(document.activeElement).toBe(screen.getByLabelText("Name"));
    fireEvent.keyDown(document.activeElement!, { key: "Escape" });
    expect(change).toHaveBeenCalledWith(false);
  });
});
