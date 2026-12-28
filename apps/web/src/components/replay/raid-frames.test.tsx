import { act, cleanup, fireEvent, render as rtlRender, screen, within } from "@testing-library/react";
import type { ReactElement } from "react";
import { afterEach, describe, expect, it, vi } from "vitest";

import type { MechanicFacts } from "@/components/shared/mechanic-tip";
import { TooltipProvider } from "@/components/ui/tooltip";
import { commitPlayhead, resetPlayheadForTests } from "@/lib/playhead";

import type { DebuffInterval } from "./debuffs";
import { createLinkStore } from "./link";
import { frameOrder, RaidFrames } from "./raid-frames";
import type { Unit } from "./tracks";

vi.mock("@/components/shared/boss-art", () => ({
  useSpellIconUrls: () => ({ "77": "/art/spell/77.jpg" }),
  useImageFailed: () => [false, () => {}],
}));
vi.mock("next/navigation", () => ({
  usePathname: () => "/r/A/p/1",
  useSearchParams: () => new URLSearchParams(),
  useRouter: () => ({ replace: () => {} }),
}));

afterEach(() => {
  cleanup();
  resetPlayheadForTests();
});

const player = (id: number, name: string, role: Unit["role"], extra: Partial<Unit> = {}): Unit => ({
  key: String(id),
  actorId: id,
  instance: null,
  name,
  kind: "player",
  className: "Warrior",
  role,
  track: { t_ms: [0, 60_000], x: [0, 0], y: [0, 0], uimap_id: [1, 1] },
  health: { t_ms: [0, 10_000], pct: [100, 64] },
  deaths: [],
  ...extra,
});

const interval = (ability: number, mechanic: string, start: number, end: number, stacks: Array<[number, number]> = [], reapplied: number | null = null): DebuffInterval => ({
  ability_id: ability,
  mechanic_id: mechanic,
  start_ms: start,
  end_ms: end,
  stacks: (stacks.length ? stacks : ([[start, 1]] as Array<[number, number]>)).map(([t_ms, n]) => ({ t_ms, n })),
  reapplied_ms: reapplied,
  outcome: "unknown",
});

const players = [
  player(1, "Tankyboi", "tank"),
  player(2, "Healz", "healer"),
  player(3, "Alphadps", "damage", { deaths: [8000], track: { t_ms: [0, 7000], x: [0, 0], y: [0, 0], uimap_id: [1, 1] } }),
  player(4, "Betadps", null),
];
const positions = {
  debuffs: [
    { actor_id: 1, intervals: [interval(900601, "curse", 14_000, 30_000)] },
    { actor_id: 2, intervals: [interval(77, "venom", 10_000, 40_000, [[10_000, 1], [12_000, 2]], 12_000)] },
    {
      actor_id: 4,
      intervals: [
        interval(11, "a", 10_000, 40_000),
        interval(12, "b", 11_000, 40_000),
        interval(13, "c", 12_000, 40_000),
        interval(14, "d", 13_000, 40_000),
      ],
    },
    { actor_id: 3, intervals: [interval(900601, "curse", 5000, 30_000)] },
  ],
};
const names: Record<string, string> = { curse: "Curse", venom: "Stone Venom", a: "Alpha", b: "Beta", c: "Gamma", d: "Delta" };

/** Normal lengths: a dispel ends the curse 4 s early, and Alpha to Delta have none. */
const LENGTHS: Record<number, number> = { 900601: 20_000, 77: 30_000 };
const lengthMs = (id: number) => LENGTHS[id] ?? null;

const render = (ui: ReactElement) => rtlRender(<TooltipProvider delayDuration={0}>{ui}</TooltipProvider>);

const facts = (id: string): MechanicFacts => ({
  id,
  name: names[id] ?? id,
  description: id === "venom" ? "Stacking poison on the healers." : null,
  failureSummary: id === "venom" ? "Failed at 3 stacks or more" : null,
  abilityIds: [],
  iconAbilityId: null,
  kind: null,
  severity: null,
});

function renderFrames(followKey: string | null = null, onFollow = vi.fn()) {
  render(
    <RaidFrames
      positions={positions}
      players={players}
      followKey={followKey}
      onFollow={onFollow}
      mechanicName={(id) => names[id] ?? id}
      mechanicFacts={facts}
      mechanicOfAbility={null}
      lengthMs={lengthMs}
      link={createLinkStore()}
    />,
  );
  return onFollow;
}

const frame = (name: RegExp) => within(screen.getByTestId("replay-roster")).getByRole("button", { name });

describe("RaidFrames", () => {
  it("orders tanks, healers, then the rest", () => {
    expect(frameOrder(players).map((u) => u.name)).toEqual(["Tankyboi", "Healz", "Alphadps", "Betadps"]);
  });

  it("names each frame's player, role, health and debuffs, with the time left of a normal length alone", () => {
    // The curse was dispelled at 0:30, 4 s early; the venom gained a stack; nothing says how long the others last.
    act(() => commitPlayhead(20_000));
    renderFrames();
    expect(frame(/^Tankyboi/).querySelector("[data-frame-label]")?.textContent).toBe("Tankyboi, Tank, 64% health, Curse, 14.0 s left");
    expect(frame(/^Healz/).querySelector("[data-frame-label]")?.textContent).toBe("Healz, Healer, 64% health, Stone Venom, 2 stacks");
    expect(frame(/^Alphadps/).querySelector("[data-frame-label]")?.textContent).toBe("Alphadps, Damage, dead");
    expect(frame(/^Betadps/).querySelector("[data-frame-label]")?.textContent).toMatch(/^Betadps, 64% health, Delta; Gamma/);
  });

  it("marks tanks with the shield and healers with the cross, never damage dealers, and names the role in words", () => {
    act(() => commitPlayhead(20_000));
    renderFrames();
    expect(frame(/^Tankyboi/).querySelector("[data-role-icon]")?.getAttribute("data-role-icon")).toBe("shield");
    expect(frame(/^Healz/).querySelector("[data-role-icon]")?.getAttribute("data-role-icon")).toBe("cross");
    expect(frame(/^Alphadps/).querySelector("[data-role-icon]")).toBeNull();
    expect(frame(/^Betadps/).querySelector("[data-role-icon]")).toBeNull();
    expect(frame(/^Tankyboi, Tank,/)).toBeTruthy();
    expect(frame(/^Healz, Healer,/)).toBeTruthy();
  });

  it("links a frame to its marker on hover and focus, and highlights the frame linked from the floor", () => {
    act(() => commitPlayhead(20_000));
    const link = createLinkStore();
    const links = vi.fn();
    link.subscribe(() => links(link.get()));
    render(
      <TooltipProvider delayDuration={0}>
        <RaidFrames
          positions={positions}
          players={players}
          followKey={null}
          onFollow={vi.fn()}
          mechanicName={(id) => names[id] ?? id}
          mechanicOfAbility={null}
          lengthMs={lengthMs}
          link={link}
        />
      </TooltipProvider>,
    );
    const healz = frame(/^Healz/);
    fireEvent.pointerEnter(healz);
    fireEvent.pointerLeave(healz);
    fireEvent.focus(healz);
    fireEvent.blur(healz);
    const key = players.find((u) => u.name === "Healz")!.key;
    expect(links.mock.calls).toEqual([[key], [null], [key], [null]]);
    expect(healz.hasAttribute("data-linked")).toBe(false);
    act(() => link.set(key));
    expect(frame(/^Healz/).hasAttribute("data-linked")).toBe(true);
    expect(frame(/^Tankyboi/).hasAttribute("data-linked")).toBe(false);
    act(() => link.set(null));
    expect(frame(/^Healz/).hasAttribute("data-linked")).toBe(false);
  });

  it("draws the states: none at the playhead, stacks, several at once, dead", () => {
    act(() => commitPlayhead(9000));
    renderFrames();
    expect(frame(/^Tankyboi/).querySelector("[data-frame-label]")?.textContent).toBe("Tankyboi, Tank, 100% health, no encounter debuffs");
    cleanup();
    act(() => commitPlayhead(20_000));
    renderFrames();
    const healz = frame(/^Healz/);
    expect(healz.querySelector("[data-icon-ability-id='77']")?.getAttribute("data-art")).toBe("image");
    expect(within(healz).getByText("2")).toBeTruthy();
    const beta = frame(/^Betadps/);
    expect(beta.querySelectorAll("[data-icon-ability-id]")).toHaveLength(3);
    expect(within(beta).getByText("+1")).toBeTruthy();
    expect(beta.querySelector("[data-icon-ability-id='11']")).toBeNull(); // the oldest is the one left out
    const alpha = frame(/^Alphadps/);
    expect(within(alpha).getByText("Dead")).toBeTruthy();
    expect(alpha.querySelectorAll("[data-icon-ability-id]")).toHaveLength(0);
  });

  it("follows on a click and lists the followed player's debuffs in a card", () => {
    act(() => commitPlayhead(20_000));
    const onFollow = renderFrames("2");
    fireEvent.click(frame(/^Tankyboi/));
    expect(onFollow).toHaveBeenCalledWith(expect.objectContaining({ name: "Tankyboi" }));
    expect(frame(/^Healz/).getAttribute("aria-pressed")).toBe("true");
    const card = screen.getByTestId("followed-card");
    expect(card.textContent).toContain("Healz");
    expect(card.textContent).toContain("Warrior · Healer");
    expect(card.textContent).toContain("Stone Venom");
    expect(card.textContent).toContain("2 stacks");
    expect(card.textContent).not.toContain("left");
    cleanup();
    renderFrames("1");
    expect(screen.getByTestId("followed-card").textContent).toContain("14.0 s left");
  });

  it("draws two applications of one ability from the same moment as two icons", () => {
    // A log can apply one debuff twice at once (two casters): each is its own entry, with no key clash.
    const errors = vi.spyOn(console, "error").mockImplementation(() => {});
    act(() => commitPlayhead(20_000));
    const twice = { debuffs: [{ actor_id: 1, intervals: [interval(900601, "curse", 14_000, 30_000), interval(900601, "curse", 14_000, 26_000)] }] };
    render(
      <RaidFrames
        positions={twice}
        players={players}
        followKey="1"
        onFollow={vi.fn()}
        mechanicName={(id) => names[id] ?? id}
        mechanicOfAbility={null}
        lengthMs={lengthMs}
        link={createLinkStore()}
      />,
    );
    expect(frame(/^Tankyboi/).querySelectorAll("[data-icon-ability-id='900601']")).toHaveLength(2);
    expect(screen.getByTestId("followed-card").querySelectorAll("li")).toHaveLength(2);
    expect(errors.mock.calls.filter((c) => String(c[0]).includes("same key"))).toEqual([]);
    errors.mockRestore();
  });

  it("keys the encounter debuffs and says player auras are hidden", () => {
    act(() => commitPlayhead(20_000));
    renderFrames();
    const key = screen.getByTestId("debuff-key");
    expect(key.textContent).toContain("Curse");
    expect(key.textContent).toContain("Stone Venom");
    expect(key.textContent).toContain("Encounter debuffs only. Player buffs and other debuffs are hidden in this view.");
  });

  it("names each debuff's spell in the key and the followed card with a Wowhead link", () => {
    act(() => commitPlayhead(20_000));
    renderFrames("2");
    const keyLink = within(screen.getByTestId("debuff-key")).getByRole("link", { name: "Stone Venom" });
    expect(keyLink.getAttribute("href")).toBe("https://www.wowhead.com/spell=77");
    const cardLink = within(screen.getByTestId("followed-card")).getByRole("link", { name: "Stone Venom" });
    expect(cardLink.getAttribute("data-ability-id")).toBe("77");
  });

  it("opens a tooltip on a frame's debuff icon with the mechanic, stacks and rule", async () => {
    act(() => commitPlayhead(20_000));
    renderFrames();
    const icon = frame(/^Healz/).querySelector("[data-icon-ability-id='77']")!;
    expect(icon.getAttribute("title")).toBeNull();
    fireEvent.pointerMove(icon);
    const tip = await screen.findByRole("tooltip");
    expect(tip.textContent).toContain("Stone Venom");
    expect(tip.textContent).toContain("2 stacks");
    expect(tip.textContent).not.toContain("left");
    expect(tip.textContent).toContain("Stacking poison on the healers.");
    expect(tip.textContent).toContain("Failed at 3 stacks or more");
  });
});
