import { afterEach, describe, expect, it, vi } from "vitest";
import { checkedKickoff, currentCard, ops, type Board, type LaunchTarget, type TaskCard } from "@/lib/ops";

const card: TaskCard = {
  id: "board-0", text: "Frame print", raw_line: "- [ ] Frame print", column: "Ready",
  checked: false, cancelled: false, line_no: 1, completed_date: null, blockers: [],
  notes: [], due: null, priority: null, overdue_days: null, task_note: null, kind: "card",
};
const target: LaunchTarget = {
  board_name: "Studio", board_file: "Studio.md", kind: "task", card,
  title: card.text, ui_label: "Studio", kicker: "", color: "",
};
const kickoff = 'Discuss "Frame print" (board `Studio.md`, line 1).';
const packet = {
  launch_id: "ref1", intent: "task.discuss" as const, item: card,
  area: { board_name: "Studio", board_file: "Studio.md" },
};
function boards(...cards: TaskCard[]) {
  return vi.spyOn(ops, "boards").mockResolvedValue({
    errors: [], boards: [{ ...packet.area, ui_label: "Studio", color: "", mtime: 1,
      columns: { Ready: { count: cards.length, cards, collapsed: false } },
      open_count: 1, overdue_count: 0, waiting_count: 0, in_progress_count: 1,
    } satisfies Board],
  });
}
afterEach(() => vi.restoreAllMocks());
describe("Today handoffs to the selected Command Center chat", () => {
  it("preserves a validated launch reference and asks the receiving agent to recheck", async () => {
    const text = await checkedKickoff({ kickoff, packet }, target, "task.discuss");
    expect(text).toContain("ref1");
    expect(text).toContain("board-0");
    expect(text).toContain("Recheck");
  });
  it("does not accept an older same-ID task or crossed packet even with a valid prompt", async () => {
    const spy = boards(card);
    for (const wrong of [
      { ...packet, item: { ...card, raw_line: "- [ ] Other" } },
      { ...packet, item: { ...card, task_note: "Other.md" } },
      { ...packet, item: { ...card, checked: true } },
      { ...packet, intent: "task.complete" as const },
      { ...packet, area: { ...packet.area, board_file: "Other.md" } },
      { ...packet, launch_id: "ref2" },
    ]) await expect(checkedKickoff({ kickoff, packet: wrong, launch_id: "ref1" }, target, "task.discuss")).rejects.toThrow(/verify/);
    expect(spy).not.toHaveBeenCalled();
  });
  it("supports a legacy response only with a literal, current card and board", async () => {
    boards(card);
    await expect(checkedKickoff({ kickoff }, target, "task.discuss")).resolves.toBe(kickoff);
    await expect(checkedKickoff({ kickoff: kickoff.replace("line 1", "line 10") }, target, "task.discuss")).rejects.toThrow(/verify/);
    await expect(checkedKickoff({ kickoff: "Frame print" }, target, "task.discuss")).rejects.toThrow(/verify/);
  });
  it("rejects changed or duplicated source rows on retry without a second launch", async () => {
    const launch = vi.spyOn(ops, "launch");
    for (const cards of [[], [card,card], [{ ...card, due: "2027-01-01" }], [{ ...card, blockers: ["wait"] }]]) {
      const spy = boards(...cards);
      await expect(currentCard(target)).rejects.toThrow(/verify/);
      spy.mockRestore();
    }
    expect(launch).not.toHaveBeenCalled();
  });
});
