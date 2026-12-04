import { render, screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { describe, expect, it, vi } from "vitest";
import { LinkImportDialog } from "./LinkImportDialog";
import { OnboardingTour } from "./OnboardingTour";
import { KnowledgeQaProgressToast } from "./KnowledgeQaProgressToast";
import { MarkdownContent, parseMarkdownBlocks } from "./MarkdownContent";
import { useConfirm } from "./ConfirmDialog";

function ConfirmHarness() {
  const confirm = useConfirm();
  const onConfirm = vi.fn();
  return (
    <div>
      <button onClick={() => confirm.ask({ title: "测试确认", detail: "确认执行吗？", confirmLabel: "执行" }, onConfirm)}>打开</button>
      {confirm.dialog}
    </div>
  );
}

describe("ConfirmDialog", () => {
  it("opens and cancels without running the handler", async () => {
    const user = userEvent.setup();
    render(<ConfirmHarness />);
    await user.click(screen.getByRole("button", { name: "打开" }));
    expect(screen.getByRole("alertdialog")).toBeInTheDocument();
    expect(screen.getByText("确认执行吗？")).toBeInTheDocument();
    await user.click(screen.getByRole("button", { name: "取消" }));
    expect(screen.queryByRole("alertdialog")).not.toBeInTheDocument();
  });

  it("confirm action dismisses the dialog", async () => {
    const user = userEvent.setup();
    render(<ConfirmHarness />);
    await user.click(screen.getByRole("button", { name: "打开" }));
    await user.click(screen.getByRole("button", { name: "执行" }));
    expect(screen.queryByRole("alertdialog")).not.toBeInTheDocument();
  });
});

describe("MarkdownContent", () => {
  it("renders an empty placeholder for blank content", () => {
    render(<MarkdownContent content={"  \n\n"} />);

    expect(screen.getByText("暂无内容。")).not.toBeNull();
  });

  it("renders headings, lists, quotes, code, and inline formatting", () => {
    render(
      <MarkdownContent
        content={`# 标题\n\n段落 **加粗** *斜体* \`代码\` [链接](https://example.com)\n\n- 条目一\n- 条目二\n\n1. 第一步\n2. 第二步\n\n> 引用内容\n\n\`\`\`\nconst answer = 42;\n\`\`\``}
      />
    );

    expect(screen.getByRole("heading", { name: "标题" })).not.toBeNull();
    expect(screen.getByText("加粗").tagName.toLowerCase()).toBe("strong");
    expect(screen.getByText("斜体").tagName.toLowerCase()).toBe("em");
    expect(screen.getByText("代码").tagName.toLowerCase()).toBe("code");
    expect(screen.getByRole("link", { name: "链接" }).getAttribute("href")).toBe("https://example.com");
    expect(screen.getByText("条目一").closest("ul")).not.toBeNull();
    expect(screen.getByText("第一步").closest("ol")).not.toBeNull();
    expect(screen.getByText("引用内容").closest("blockquote")).not.toBeNull();
    expect(screen.getByText("const answer = 42;").closest("pre")).not.toBeNull();
  });

  it("highlights text inside inline formatting", () => {
    render(<MarkdownContent content="这里有 **Important Evidence** 和普通 evidence" highlight="evidence" />);

    const marks = screen.getAllByText(/Evidence/i).filter((node) => node.tagName.toLowerCase() === "mark");
    expect(marks).toHaveLength(2);
    expect(marks[0].closest("strong")).not.toBeNull();
  });

  it("parses markdown blocks deterministically", () => {
    expect(parseMarkdownBlocks("## A\n\n- one\n- two\n\nplain")).toEqual([
      { type: "heading", level: 2, text: "A" },
      { type: "list", items: ["one", "two"] },
      { type: "paragraph", text: "plain" }
    ]);
  });
});

describe("KnowledgeQaProgressToast", () => {
  const baseProgress = {
    question: "材料充分性如何判断？",
    sourceType: "text",
    stage: 2,
    startedAt: 1
  };

  it("renders active progress state with the current step", () => {
    const { container } = render(<KnowledgeQaProgressToast progress={baseProgress} />);

    expect(screen.getByText("正在进行全库问答")).not.toBeNull();
    expect(screen.getByText("PDF 正文")).not.toBeNull();
    expect(screen.getByText("混合召回证据")).not.toBeNull();
    expect(screen.getByText("材料充分性如何判断？")).not.toBeNull();
    expect(container.querySelectorAll(".knowledge-progress-steps i.active")).toHaveLength(1);
    expect(container.querySelectorAll(".knowledge-progress-steps i.done")).toHaveLength(2);
  });

  it("renders completed state with evidence count and warning hint", () => {
    const { container } = render(<KnowledgeQaProgressToast progress={{ ...baseProgress, stage: 99, completed: true, evidenceCount: 3, warning: "semantic fallback" }} />);

    expect(screen.getByText("全库问答完成")).not.toBeNull();
    expect(screen.getByText(/已整理 3 条证据/)).not.toBeNull();
    expect(container.querySelector(".knowledge-progress-toast-content.done")).not.toBeNull();
    expect(container.querySelectorAll(".knowledge-progress-steps i.done")).toHaveLength(6);
  });

  it("renders error state", () => {
    const { container } = render(<KnowledgeQaProgressToast progress={{ ...baseProgress, error: true }} />);

    expect(screen.getByText("全库问答失败")).not.toBeNull();
    expect(screen.getByText("执行失败，请查看错误提示后调整问题或索引状态。")).not.toBeNull();
    expect(container.querySelector(".knowledge-progress-toast-content.error")).not.toBeNull();
  });
});

describe("LinkImportDialog", () => {
  it("submits trimmed DOI/link text and closes via buttons", async () => {
    const user = userEvent.setup();
    const onClose = vi.fn();
    const onSubmit = vi.fn();
    render(<LinkImportDialog busy={false} onClose={onClose} onSubmit={onSubmit} />);

    const submit = screen.getByRole("button", { name: /导入并打开/ });
    expect(submit.hasAttribute("disabled")).toBe(true);

    await user.type(screen.getByLabelText(/DOI、arXiv ID 或论文链接/), "  10.48550/arXiv.2103.14030  ");
    expect(submit.hasAttribute("disabled")).toBe(false);
    await user.click(submit);
    expect(onSubmit).toHaveBeenCalledWith("10.48550/arXiv.2103.14030");

    await user.click(screen.getByRole("button", { name: "取消" }));
    expect(onClose).toHaveBeenCalledTimes(1);
  });

  it("disables controls while busy", () => {
    render(<LinkImportDialog busy={true} onClose={vi.fn()} onSubmit={vi.fn()} />);

    expect(screen.getByRole("button", { name: "关闭" }).hasAttribute("disabled")).toBe(true);
    expect(screen.getByRole("button", { name: /导入并打开/ }).hasAttribute("disabled")).toBe(true);
  });

  it("submits with Ctrl+Enter", async () => {
    const user = userEvent.setup();
    const onSubmit = vi.fn();
    render(<LinkImportDialog busy={false} onClose={vi.fn()} onSubmit={onSubmit} />);

    await user.type(screen.getByLabelText(/DOI、arXiv ID 或论文链接/), "https://arxiv.org/abs/2103.14030");
    await user.keyboard("{Control>}{Enter}{/Control}");
    expect(onSubmit).toHaveBeenCalledWith("https://arxiv.org/abs/2103.14030");
  });
});

describe("OnboardingTour", () => {
  it("renders intro choices and calls start/skip callbacks", async () => {
    const user = userEvent.setup();
    const onStart = vi.fn();
    const onSkip = vi.fn();
    render(<OnboardingTour mode="intro" steps={[]} stepIndex={0} onStart={onStart} onSkip={onSkip} onNext={vi.fn()} onPrevious={vi.fn()} />);

    expect(screen.getByRole("dialog", { name: "新手指引" })).not.toBeNull();
    await user.click(screen.getByRole("button", { name: /详细版/ }));
    expect(onStart).toHaveBeenCalledWith("detailed");

    await user.click(screen.getByRole("button", { name: /简短版/ }));
    expect(onStart).toHaveBeenCalledWith("brief");

    await user.click(screen.getByRole("button", { name: /跳过指引/ }));
    expect(onSkip).toHaveBeenCalledTimes(1);
  });

  it("renders a step card and calls navigation callbacks", async () => {
    const user = userEvent.setup();
    const onNext = vi.fn();
    const onPrevious = vi.fn();
    const onSkip = vi.fn();
    render(
      <OnboardingTour
        mode="brief"
        steps={[{ id: "one", title: "第一步", body: "说明内容", placement: "center" }]}
        stepIndex={0}
        onStart={vi.fn()}
        onSkip={onSkip}
        onNext={onNext}
        onPrevious={onPrevious}
      />
    );

    expect(screen.getByRole("dialog", { name: "新手指引步骤" })).not.toBeNull();
    expect(screen.getByText("1 / 1")).not.toBeNull();
    expect(screen.getByRole("button", { name: "上一步" }).hasAttribute("disabled")).toBe(true);
    await user.click(screen.getByRole("button", { name: "完成" }));
    expect(onNext).toHaveBeenCalledTimes(1);
    await user.click(screen.getByRole("button", { name: "跳过" }));
    expect(onSkip).toHaveBeenCalledTimes(1);
  });

  it("supports keyboard navigation in active tours", async () => {
    const user = userEvent.setup();
    const onNext = vi.fn();
    const onPrevious = vi.fn();
    const onSkip = vi.fn();
    render(
      <OnboardingTour
        mode="detailed"
        steps={[{ id: "one", title: "第一步", body: "说明内容", placement: "center" }]}
        stepIndex={0}
        onStart={vi.fn()}
        onSkip={onSkip}
        onNext={onNext}
        onPrevious={onPrevious}
      />
    );

    await user.keyboard("{ArrowRight}");
    await user.keyboard("{ArrowLeft}");
    await user.keyboard("{Escape}");
    expect(onNext).toHaveBeenCalledTimes(1);
    expect(onPrevious).toHaveBeenCalledTimes(1);
    expect(onSkip).toHaveBeenCalledTimes(1);
  });
});
