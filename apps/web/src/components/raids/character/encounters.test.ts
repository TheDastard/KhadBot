import { afterEach, describe, expect, it, vi } from "vitest";

import { fetchEncounterList, type EncounterList } from "./encounters";

const get = vi.hoisted(() => vi.fn());
vi.mock("@/lib/api", () => ({ api: () => ({ GET: get }) }));

const LIST: EncounterList = { seasons: [] };
const answer = (data: unknown) => ({ data, error: undefined, response: new Response(null, { status: 200 }) });

afterEach(() => get.mockReset());

describe("fetchEncounterList", () => {
  it("takes the list as the API sends it", async () => {
    get.mockResolvedValueOnce(answer(LIST));
    await expect(fetchEncounterList()).resolves.toEqual(LIST);
    expect(get).toHaveBeenCalledTimes(1);
  });

  it("fetches past the browser's cache when a copy has the old shape", async () => {
    get.mockResolvedValueOnce(answer({ zones: [] })).mockResolvedValueOnce(answer(LIST));
    await expect(fetchEncounterList()).resolves.toEqual(LIST);
    expect(get).toHaveBeenLastCalledWith("/v1/encounters", { cache: "no-cache" });
  });
});
