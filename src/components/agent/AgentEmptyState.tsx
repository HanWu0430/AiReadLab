import {
  ArrowUpRight,
  BookOpenText,
  Columns3,
  Compass,
  FileSearch,
  Highlighter,
  Lightbulb,
  ListTree,
  Search,
  Sparkles,
  TextQuote
} from "lucide-react";
import type { AgentScopeType, AgentSkill } from "../../types";

export type StarterTask = {
  id: string;
  title: string;
  hint: string;
  prompt: string;
  icon: typeof Sparkles;
};

type TaskContext = {
  scopeType: AgentScopeType;
  pageNumber?: number | null;
  hasSelection?: boolean;
  libraryFocus?: string;
};

/** A short, scope-aware list of high-frequency tasks (max three on first screen). */
export function buildStarterTasks({ scopeType, pageNumber, hasSelection, libraryFocus }: TaskContext): StarterTask[] {
  if (scopeType === "paper") {
    const explain: StarterTask = hasSelection
      ? {
          id: "explain-selection",
          title: "解释选中内容",
          hint: "结合上下文解读划词段落",
          prompt: "请结合论文上下文，解释我选中的这段内容，并指出其中的关键概念。",
          icon: TextQuote
        }
      : pageNumber
        ? {
            id: "explain-page",
            title: `解释第 ${pageNumber} 页`,
            hint: "梳理本页要点与关键概念",
            prompt: `请解释第 ${pageNumber} 页的主要内容和关键概念。`,
            icon: BookOpenText
          }
        : {
            id: "explain-method",
            title: "解释核心方法",
            hint: "方法流程、适用条件与局限",
            prompt: "请解释这篇论文的核心方法，并说明适用条件和局限。",
            icon: BookOpenText
          };
    return [
      {
        id: "paper-overview",
        title: "论文速览",
        hint: "研究问题、方法、贡献与局限",
        prompt: "请速览这篇论文：研究问题、核心方法、主要贡献和局限分别是什么？",
        icon: Sparkles
      },
      explain,
      {
        id: "organize-notes",
        title: "整理批注与笔记",
        hint: "按主题归纳我的阅读标记",
        prompt: "请整理我在这篇论文中的批注和笔记，按主题归纳要点。",
        icon: Highlighter
      }
    ];
  }
  if (scopeType === "library") {
    return [
      {
        id: "compare-papers",
        title: "跨文献比较",
        hint: "对比方法、数据集与结论",
        prompt: libraryFocus
          ? `比较「${libraryFocus}」范围内文献的主要方法、数据集和结论，并列出关键差异。`
          : "比较文献库中相关文献的主要方法、数据集和结论，并列出关键差异。",
        icon: Columns3
      },
      {
        id: "search-library",
        title: "检索相关文献",
        hint: libraryFocus ? `围绕「${libraryFocus}」查找` : "按研究问题查找并说明相关性",
        prompt: libraryFocus
          ? `在文献库中检索与「${libraryFocus}」相关的论文，并说明各自的相关性。`
          : "帮我在文献库中检索与我的研究问题相关的论文，并说明各自的相关性。",
        icon: FileSearch
      },
      {
        id: "find-gaps",
        title: "发现研究空白",
        hint: "归纳尚未解决的问题",
        prompt: "基于当前文献，归纳尚未解决的问题和值得继续探索的方向。",
        icon: Lightbulb
      }
    ];
  }
  if (scopeType === "topic") {
    return [
      {
        id: "topic-outline",
        title: "梳理主题脉络",
        hint: "核心问题与发展路径",
        prompt: "梳理这个研究主题的核心问题与发展脉络。",
        icon: ListTree
      },
      {
        id: "topic-compare",
        title: "比较主题文献",
        hint: "方法、实验设置与结论",
        prompt: "比较该主题下文献的方法、实验设置和结论。",
        icon: Columns3
      },
      {
        id: "topic-next",
        title: "建议下一步阅读",
        hint: "按优先级推荐并说明理由",
        prompt: "根据当前主题，推荐下一步优先阅读的文献并说明理由。",
        icon: Compass
      }
    ];
  }
  return [
    {
      id: "global-plan",
      title: "梳理研究问题",
      hint: "把想法拆成可执行的问题",
      prompt: "帮我梳理当前研究方向的核心问题，并拆成可以逐步验证的子问题。",
      icon: ListTree
    },
    {
      id: "global-search",
      title: "查找相关文献",
      hint: "跨文献库检索并比较",
      prompt: "帮我查找与当前研究方向相关的文献，并比较它们的方法。",
      icon: Search
    }
  ];
}

const HEADLINES: Record<AgentScopeType, { title: string; body: string }> = {
  paper: { title: "一起读懂这篇论文", body: "从论文速览开始，也可以选中原文提问。" },
  library: { title: "从文献到研究线索", body: "选择一项任务，或直接输入研究问题。" },
  topic: { title: "推进这个研究主题", body: "梳理文献脉络，规划下一步阅读。" },
  global: { title: "让研究思路更进一步", body: "查找相关文献，梳理研究思路。" }
};

export function AgentEmptyState({
  scopeType,
  tasks,
  skills,
  disabled,
  onPickTask,
  onRunSkill
}: {
  scopeType: AgentScopeType;
  tasks: StarterTask[];
  skills: AgentSkill[];
  disabled: boolean;
  onPickTask: (task: StarterTask) => void;
  onRunSkill: (skill: AgentSkill) => void;
}) {
  const headline = HEADLINES[scopeType];
  return (
    <div className="agd-empty">
      <div className="agd-empty-head">
        <span className="agd-ai-mark is-lg" aria-hidden="true">
          <Sparkles size={16} />
        </span>
        <h3>{headline.title}</h3>
        <p>{headline.body}</p>
      </div>

      <div className="agd-empty-section">
        <div className="agd-section-label">推荐任务</div>
        <div className="agd-task-list">
          {tasks.map((task) => {
            const Icon = task.icon;
            return (
              <button key={task.id} type="button" className="agd-task" disabled={disabled} onClick={() => onPickTask(task)}>
                <span className="agd-task-icon" aria-hidden="true">
                  <Icon size={14} />
                </span>
                <span className="agd-task-text">
                  <span className="agd-task-title">{task.title}</span>
                  <span className="agd-task-hint">{task.hint}</span>
                </span>
                <ArrowUpRight size={14} className="agd-task-arrow" aria-hidden="true" />
              </button>
            );
          })}
        </div>
      </div>

      {skills.length > 0 && (
        <div className="agd-empty-section">
          <div className="agd-section-label">
            快捷技能
            <span className="agd-section-aside">点击直接运行</span>
          </div>
          <div className="agd-skill-pills">
            {skills.map((skill) => (
              <button
                key={skill.id}
                type="button"
                className="agd-skill-pill"
                disabled={disabled}
                title={skill.description}
                aria-description={skill.description}
                onClick={() => onRunSkill(skill)}
              >
                <Sparkles size={12} />
                <span>{skill.name}</span>
                {skill.slash && <code>{skill.slash}</code>}
              </button>
            ))}
          </div>
        </div>
      )}
    </div>
  );
}
