import { render, screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { describe, expect, it, vi } from "vitest";
import { AgentEmptyState, buildStarterTasks } from "./AgentEmptyState";

describe("AgentEmptyState", () => {
  it.each(["paper", "library", "topic", "global"] as const)("keeps %s recommendations editable before sending", async (scopeType) => {
    const user = userEvent.setup();
    const tasks = buildStarterTasks({ scopeType });
    const onPickTask = vi.fn();
    const onRunSkill = vi.fn();
    render(<AgentEmptyState scopeType={scopeType} tasks={tasks} skills={[]} disabled={false}
      onPickTask={onPickTask} onRunSkill={onRunSkill} />);
    expect(tasks.length).toBeLessThanOrEqual(3);
    expect(screen.getAllByRole("button")).toHaveLength(tasks.length);
    await user.click(screen.getByRole("button", { name: new RegExp(tasks[0].title) }));
    expect(onPickTask).toHaveBeenCalledWith(tasks[0]);
    expect(onRunSkill).not.toHaveBeenCalled();
  });

  it("uses the current selection or attached page in paper recommendations", () => {
    expect(buildStarterTasks({ scopeType: "paper", pageNumber: 8, hasSelection: true })[1].id).toBe("explain-selection");
    expect(buildStarterTasks({ scopeType: "paper", pageNumber: 8 })[1].title).toBe("解释第 8 页");
    expect(buildStarterTasks({ scopeType: "paper" })[1].id).toBe("explain-method");
  });

  it("disables recommendations while the conversation is unavailable", () => {
    render(<AgentEmptyState scopeType="library" tasks={buildStarterTasks({ scopeType: "library" })}
      skills={[]} disabled onPickTask={vi.fn()} onRunSkill={vi.fn()} />);
    for (const button of screen.getAllByRole("button")) expect(button).toBeDisabled();
  });
});
