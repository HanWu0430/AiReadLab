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

  it("renders display math blocks ($$...$$ and \\[...\\]) and inline math ($...$ and \\(...\\)) with KaTeX", () => {
    const sample = [
      "公式解析",
      "",
      "$$ \\text{Score}(q, d) = \\text{Score}_{\\text{text}}(q, d) + \\lambda \\cdot \\text{Score}_{\\text{image}}(q, d) $$",
      "",
      "\\[",
      "E = mc^2",
      "\\]",
      "",
      "- $T_q$ 和 $T_d$ 是向量，复杂度为 \\(O(N^2)\\)。",
      "- **权重 $\\alpha$** 与 $I_{proxy}$。"
    ].join("\n");

    const { container } = render(<MarkdownContent content={sample} />);

    expect(container.querySelectorAll(".markdown-math-block .katex-display")).toHaveLength(2);
    expect(container.querySelectorAll(".markdown-math-inline .katex")).toHaveLength(5);
    const renderedHtmlText = Array.from(container.querySelectorAll(".katex-html"))
      .map((node) => node.textContent ?? "")
      .join(" ");
    expect(renderedHtmlText).toContain("Score");
    expect(renderedHtmlText).toContain("λ");
    expect(renderedHtmlText).not.toContain("\\text{Score}");
    expect(renderedHtmlText).not.toContain("\\lambda");
  });

  it("keeps code blocks, inline code, and currency literals untouched", () => {
    const sample = [
      "预算从 $10 到 $20，单价 $100，行内代码 `$T_q$` 不应渲染。",
      "",
      "```latex",
      "$$ \\alpha + \\beta $$",
      "```"
    ].join("\n");

    const { container } = render(<MarkdownContent content={sample} />);

    expect(container.querySelectorAll(".katex")).toHaveLength(0);
    expect(screen.getByText("$T_q$").tagName.toLowerCase()).toBe("code");
    expect(screen.getByText("$$ \\alpha + \\beta $$").closest("pre")).not.toBeNull();
    expect(container.textContent).toContain("$10 到 $20");
    expect(container.textContent).toContain("$100");
  });

  it("handles malformed LaTeX gracefully and preserves search highlighting", () => {
    const sample = "检索分数公式 $\\frac{1}{$ 与关键词 Score：\n\n$$ \\text{Score}(q, d) = \\alpha $$";
    const { container } = render(<MarkdownContent content={sample} highlight="Score" />);

    expect(container.querySelector(".katex-error")).not.toBeNull();
    expect(container.querySelector(".markdown-math-block.markdown-math-highlight")).not.toBeNull();
    const marks = screen.getAllByText(/Score/i).filter((node) => node.tagName.toLowerCase() === "mark");
    expect(marks).toHaveLength(1);
  });

  it("parses single-line and multi-line math blocks deterministically", () => {
    expect(
      parseMarkdownBlocks("$$ a + b $$\n\n$$\nc = d\n$$\n\n\\[ e = f \\]\n\n\\[\ng = h\n\\]")
    ).toEqual([
      { type: "math", text: "a + b" },
      { type: "math", text: "c = d" },
      { type: "math", text: "e = f" },
      { type: "math", text: "g = h" }
    ]);
  });

  it("renders GFM pipe tables with bold, inline math, citations, and horizontal rules", () => {
    const sample = [
      "### 7. 整体命名的逻辑链条",
      "| 命名部分 | 对应问题 | 对应方法 | 论文位置 |",
      "|---------|---------|---------|---------|",
      "| **Visual** | 多模态查询与纯图像索引的分布不匹配 | 外部视觉记忆库 $B$ 构建子空间 | 第3页 [1] |",
      "| **Inertia** | 参考图的背景/风格干扰（残留局部惯性） | 参考惯性子空间 $C^-$ + Woodbury白化 | 第3-4页 |",
      "| **Subspace** | 如何同时处理目标特征和干扰特征 | 双子空间架构（$C^+$ 和 $C^-$） | 第3页 |",
      "",
      "---"
    ].join("\n");

    const { container } = render(
      <MarkdownContent
        content={sample}
        highlight="Woodbury"
        renderCitation={(indices, key) => (
          <button key={key} type="button" data-testid={`cite-${indices.join(",")}`}>
            [{indices.join(",")}]
          </button>
        )}
      />
    );

    expect(screen.getByRole("heading", { name: "7. 整体命名的逻辑链条" })).toBeInTheDocument();
    const table = container.querySelector(".markdown-table-wrap table");
    expect(table).not.toBeNull();
    expect(table?.querySelectorAll("thead th")).toHaveLength(4);
    expect(table?.querySelectorAll("tbody tr")).toHaveLength(3);
    expect(screen.getByText("Visual").tagName.toLowerCase()).toBe("strong");
    expect(screen.getByTestId("cite-1")).toHaveTextContent("[1]");
    expect(container.querySelectorAll("tbody .markdown-math-inline .katex")).toHaveLength(4);
    const mark = screen.getByText("Woodbury");
    expect(mark.tagName.toLowerCase()).toBe("mark");
    expect(container.querySelector("hr")).not.toBeNull();
    expect(container.textContent).not.toContain("|---------|");
  });

  it("parses table alignments, escaped pipes, math/code pipes, <br>, and adjacent paragraphs cleanly", () => {
    const sample = [
      "对比如下：",
      "Left | Center | Right | Default",
      ":--- | :---: | ---: | ---",
      "`a | b` | $P(A | B)$ & $\\|x\\|_2$ | c \\| d | line1<br/>line2",
      "| only two | cells |",
      "注：以上为表后段落。",
      "***"
    ].join("\n");

    const blocks = parseMarkdownBlocks(sample);
    expect(blocks).toEqual([
      { type: "paragraph", text: "对比如下：" },
      {
        type: "table",
        headers: ["Left", "Center", "Right", "Default"],
        alignments: ["left", "center", "right", null],
        rows: [
          ["`a | b`", "$P(A | B)$ & $\\|x\\|_2$", "c | d", "line1<br/>line2"],
          ["only two", "cells", "", ""]
        ]
      },
      { type: "paragraph", text: "注：以上为表后段落。" },
      { type: "hr" }
    ]);

    const { container } = render(<MarkdownContent content={sample} />);
    const ths = Array.from(container.querySelectorAll("thead th")) as HTMLElement[];
    expect(ths.map((th) => th.style.textAlign)).toEqual(["left", "center", "right", ""]);
    expect(screen.getByText("a | b").tagName.toLowerCase()).toBe("code");
    expect(container.querySelectorAll("tbody td .katex")).toHaveLength(2);
    expect(screen.getByText("c | d")).toBeInTheDocument();
    expect(container.querySelector("tbody td br")).not.toBeNull();
    expect(screen.getByText("注：以上为表后段落。")).toBeInTheDocument();
    expect(container.querySelector("hr")).not.toBeNull();
  });

  it("does not misparse code blocks, math blocks, or plain pipe text without a delimiter row as tables", () => {
    const sample = [
      "普通文本中提到 $P(A | B)$ 不应成为表格。",
      "",
      "```markdown",
      "| col1 | col2 |",
      "| --- | --- |",
      "| val1 | val2 |",
      "```"
    ].join("\n");

    const blocks = parseMarkdownBlocks(sample);
    expect(blocks.map((b) => b.type)).toEqual(["paragraph", "code"]);
    const { container } = render(<MarkdownContent content={sample} />);
    expect(container.querySelector("table")).toBeNull();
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
    await user.click(screen.getByRole("button", { name: /完整版/ }));
    expect(onStart).toHaveBeenCalledWith("detailed");

    await user.click(screen.getByRole("button", { name: /快速版/ }));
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
