import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { act, cleanup, render, screen } from "@testing-library/react";
import { afterEach, beforeEach, expect, it, vi } from "vitest";

import { queryKeys } from "@/lib/queries";

import { QUIET_MS, useMechanicsToLookAt } from "./queries";

const get = vi.fn();
vi.mock("@/lib/api", () => ({ api: () => ({ GET: get }) }));

function Tab({ open }: { open: boolean }) {
  return <p>number: {useMechanicsToLookAt("A", 1, open) ?? "none"}</p>;
}

let client: QueryClient;
const show = (open: boolean) =>
  render(
    <QueryClientProvider client={client}>
      <Tab open={open} />
    </QueryClientProvider>,
  );
/** Something the open page reads, answered when the returned function is called. */
function read(name: string): () => void {
  let answer = () => {};
  const queryFn = () => new Promise<string>((resolve) => (answer = () => resolve(name)));
  client.fetchQuery({ queryKey: [...queryKeys.pull("A", 1), name], queryFn }).catch(() => {}); // cleared at the end
  return () => answer();
}
const wait = (ms: number) => act(() => vi.advanceTimersByTimeAsync(ms));

beforeEach(() => {
  vi.useFakeTimers();
  client = new QueryClient();
  get.mockResolvedValue({
    data: { mechanics: [{ group: "listed" }, { group: "clean" }, { group: "listed" }] },
    response: new Response(null, { status: 200 }),
  });
});
afterEach(() => {
  cleanup();
  client.clear();
  vi.useRealTimers();
  get.mockReset();
});

it("waits for another tab's page to load, one read after another, before asking for the number", async () => {
  const story = read("story");
  show(false);
  await wait(QUIET_MS * 3);
  expect(get).not.toHaveBeenCalled();
  story();
  await wait(QUIET_MS - 100);
  const health = read("health");
  await wait(QUIET_MS * 3);
  expect(get).not.toHaveBeenCalled();
  health();
  await wait(QUIET_MS);
  await wait(10);
  expect(get).toHaveBeenCalledTimes(1);
  expect(screen.getByText("number: 2")).toBeTruthy();
});

it("asks before the network has been quiet for half a second, so nothing the reader does next seems to ask for it", async () => {
  show(false);
  await wait(400);
  expect(get).toHaveBeenCalledTimes(1);
});

it("asks at once on the Mechanics tab", async () => {
  read("story");
  show(true);
  await wait(0);
  expect(get).toHaveBeenCalledTimes(1);
});
