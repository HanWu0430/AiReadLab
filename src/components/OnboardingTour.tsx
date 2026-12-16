import { useEffect, useLayoutEffect, useRef, useState } from "react";
import type { CSSProperties } from "react";
import { ArrowRight, BookOpen, Download, FilePlus2, Highlighter, Sparkles, Wand2, Zap } from "lucide-react";
import { BRIEF_ONBOARDING_STEPS, DETAILED_ONBOARDING_STEPS } from "../constants";
import type { OnboardingMode, OnboardingPlacement, OnboardingRunMode, OnboardingStep } from "../ui-types";
import appIcon from "../../src-tauri/icons/icon.png";

type TargetRect = Pick<DOMRect, "top" | "left" | "width" | "height">;

function useTourTarget(targetId?: string) {
  const [rect, setRect] = useState<TargetRect | null>(null);

  useLayoutEffect(() => {
    if (!targetId) {
      setRect(null);
      return;
    }
    let target: HTMLElement | null = null;
    let frame = 0;
    const measure = () => {
      frame = 0;
      const next = document.querySelector<HTMLElement>(`[data-tour-id="${targetId}"]`);
      if (next !== target) {
        resize.disconnect();
        target = next;
        if (target) {
          target.scrollIntoView({ block: "center", inline: "nearest", behavior: "instant" });
          resize.observe(target);
        }
      }
      if (!target) {
        setRect(null);
        return;
      }
      const { top, left, width, height } = target.getBoundingClientRect();
      setRect((prev) => {
        if (!width || !height) return null;
        if (prev && prev.top === top && prev.left === left && prev.width === width && prev.height === height) return prev;
        return { top, left, width, height };
      });
    };
    const schedule = () => {
      if (!frame) frame = window.requestAnimationFrame(measure);
    };
    // Settings, discovery subviews and the reader mount after the step changes.
    const resize = new ResizeObserver(schedule);
    const mutations = new MutationObserver(schedule);
    mutations.observe(document.body, { childList: true, subtree: true });
    window.addEventListener("animationend", schedule, true);
    window.addEventListener("transitionend", schedule, true);
    window.addEventListener("resize", schedule);
    window.addEventListener("scroll", schedule, true);
    measure();
    return () => {
      resize.disconnect();
      mutations.disconnect();
      window.cancelAnimationFrame(frame);
      window.removeEventListener("animationend", schedule, true);
      window.removeEventListener("transitionend", schedule, true);
      window.removeEventListener("resize", schedule);
      window.removeEventListener("scroll", schedule, true);
    };
  }, [targetId]);

  return rect;
}

const examplePrompts = {
  compare: "/compare 对比这个集合中各篇论文的数据集和评价指标，标出来源。",
  ask: "这一页的消融实验说明了什么？请引用表格中的数据。",
  report: "/notes 把我的批注整理成阅读报告草稿，单列还需要验证的问题。"
};

function ZoomPreview({ kind }: { kind: NonNullable<OnboardingStep["preview"]> }) {
  return (
    <div className="onboarding-zoom-preview">
      {kind === "import" ? (
        <>
          <span><FilePlus2 size={14} />导入元数据</span>
          <span className="preview-active"><Download size={14} />导入+PDF</span>
        </>
      ) : kind === "selection" ? (
        <>
          <span><Wand2 size={14} />翻译</span>
          <span className="preview-active"><Highlighter size={14} />翻译并保存</span>
        </>
      ) : (
        <div className="onboarding-prompt"><Sparkles size={15} /><span>{examplePrompts[kind]}</span></div>
      )}
    </div>
  );
}

export function OnboardingTour({
  mode,
  steps,
  stepIndex,
  paperAction,
  onDiscover,
  onConfigure,
  onStart,
  onSkip,
  onNext,
  onPrevious
}: {
  mode: OnboardingMode;
  steps: OnboardingStep[];
  stepIndex: number;
  paperAction?: string;
  onDiscover?: () => void;
  onConfigure?: () => void;
  onStart: (mode: OnboardingRunMode) => void;
  onSkip: () => void;
  onNext: () => void;
  onPrevious: () => void;
}) {
  const step = mode === "brief" || mode === "detailed" ? steps[stepIndex] : null;
  const dialog = useRef<HTMLDialogElement>(null);
  const card = useRef<HTMLElement>(null);
  const [cardHeight, setCardHeight] = useState(260);
  const targetRect = useTourTarget(onDiscover ? "library-add" : step?.targetId);
  const visible = mode === "intro" || Boolean(step);

  useLayoutEffect(() => {
    const element = dialog.current;
    if (!element) return;
    if (element.showModal) element.showModal();
    else element.open = true;
    return () => element.close?.();
  }, [visible]);

  useLayoutEffect(() => {
    const element = card.current;
    if (!element) return;
    element.scrollTop = 0;
    const measure = () => setCardHeight(element.scrollHeight + 2);
    const observer = new ResizeObserver(measure);
    observer.observe(element);
    measure();
    return () => observer.disconnect();
  }, [step]);

  useEffect(() => {
    if (!mode) return;
    const handleKeyDown = (event: KeyboardEvent) => {
      if (event.key === "Escape") onSkip();
      else if (step && event.key === "ArrowRight") onNext();
      else if (step && event.key === "ArrowLeft") onPrevious();
      else return;
      event.preventDefault();
      event.stopPropagation();
    };
    window.addEventListener("keydown", handleKeyDown, true);
    return () => window.removeEventListener("keydown", handleKeyDown, true);
  }, [mode, step, onNext, onPrevious, onSkip]);

  if (!visible) return null;

  const total = steps.length;
  const isLast = stepIndex === total - 1;
  const progress = step ? ((stepIndex + 1) / total) * 100 : 0;
  return (
    <dialog
      ref={dialog}
      className={`onboarding-layer${step ? "" : " onboarding-intro-layer"}`}
      aria-modal="true"
      aria-label={step ? "新手指引步骤" : "新手指引"}
      onCancel={(event) => {
        event.preventDefault();
        onSkip();
      }}
    >
      {!step ? (
        <section className="onboarding-welcome-card">
          <img src={appIcon} width="44" height="44" alt="" />
          <h2>艾瑞德新手指引</h2>
          <p>从找到第一篇论文开始，一起试试 AI 精读。</p>
          <div className="onboarding-choice-grid">
            <button className="onboarding-choice-card" type="button" onClick={() => onStart("brief")}>
              <span className="onboarding-choice-title"><Zap size={16} />快速版<small>{BRIEF_ONBOARDING_STEPS.length} 步</small></span>
              <span>检索和导入论文，接入 AI，跟着 PDF 学习翻译、提问和整理报告。</span>
              <strong>快速上手 <ArrowRight size={14} /></strong>
            </button>
            <button className="onboarding-choice-card" type="button" onClick={() => onStart("detailed")}>
              <span className="onboarding-choice-title"><BookOpen size={16} />完整版<small>{DETAILED_ONBOARDING_STEPS.length} 步</small></span>
              <span>在精读基础上，继续了解方向订阅、文献同步、模型路由和跨论文对比。</span>
              <strong>完整体验 <ArrowRight size={14} /></strong>
            </button>
          </div>
          <footer>
            <small>在「设置 → 基础设置 → 界面偏好」可重新播放。</small>
            <button type="button" onClick={onSkip}>跳过指引</button>
          </footer>
        </section>
      ) : (
        <>
          {targetRect ? (
            <div
              className="onboarding-highlight"
              style={{
                top: targetRect.top - 5,
                left: targetRect.left - 5,
                width: targetRect.width + 10,
                height: targetRect.height + 10
              }}
              aria-hidden="true"
            >
              <span className="onboarding-hotspot" />
            </div>
          ) : <div className="onboarding-center-scrim" aria-hidden="true" />}
          <section
            className={`onboarding-card${targetRect && step.placement !== "center" ? "" : " centered"}`}
            ref={card}
            style={onboardingCardStyle(targetRect, step.placement ?? "bottom", cardHeight)}
          >
            <div className="onboarding-step-meta">
              <span>{mode === "detailed" ? "完整版" : "快速版"}</span>
              <span>{stepIndex + 1} / {total}</span>
            </div>
            <div aria-live="polite">
              <h2>{onDiscover ? "现在添加第一篇论文" : step.title}</h2>
              <p>{onDiscover ? "去「发现」搜索论文并选择「导入+PDF」，或者从电脑里选一份 PDF 文件。" : step.body}</p>
              {step.preview && <ZoomPreview key={step.id} kind={step.preview} />}
              {paperAction && <p className="onboarding-resume-note">指引会在这里暂停，打开论文后自动继续。</p>}
            </div>
            <div className="onboarding-progress" aria-hidden="true">
              <span style={{ width: `${progress}%` }} />
            </div>
            <footer>
              <button type="button" onClick={onSkip}>跳过</button>
              <button type="button" onClick={onPrevious} disabled={stepIndex === 0}>上一步</button>
              {onDiscover && <button type="button" onClick={onDiscover}>去检索</button>}
              {onConfigure && <button type="button" onClick={onConfigure}>现在配置</button>}
              <button className="onboarding-next" type="button" onClick={onNext}>
                {paperAction ?? (isLast ? "完成" : "下一步")}
              </button>
            </footer>
          </section>
        </>
      )}
    </dialog>
  );
}

export function onboardingCardStyle(
  rect: TargetRect | null,
  placement: OnboardingPlacement,
  height = 260
): CSSProperties {
  if (!rect || placement === "center") return {};
  const margin = 16;
  const gap = 18;
  const sideSpace = Math.max(rect.left, window.innerWidth - rect.left - rect.width) - gap - margin;
  const fitBeside = (placement === "left" || placement === "right") && sideSpace >= 260;
  const width = Math.min(380, fitBeside ? sideSpace : window.innerWidth - 2 * margin);
  const maxLeft = window.innerWidth - width - margin;
  const maxTop = window.innerHeight - height - margin;
  const clamp = (value: number, max: number) => Math.max(margin, Math.min(value, max));
  const centerX = clamp(rect.left + (rect.width - width) / 2, maxLeft);
  const centerY = clamp(rect.top + (rect.height - height) / 2, maxTop);
  const positions = {
    right: { left: rect.left + rect.width + gap, top: centerY },
    left: { left: rect.left - width - gap, top: centerY },
    bottom: { left: centerX, top: rect.top + rect.height + gap },
    top: { left: centerX, top: rect.top - height - gap }
  };
  const candidates = [positions[placement], positions.bottom, positions.top, positions.right, positions.left];
  const best = candidates.find(({ left, top }) => left >= margin && left <= maxLeft && top >= margin && top <= maxTop);
  if (best) return { width, ...best };
  const above = rect.top - margin - gap;
  const below = window.innerHeight - rect.top - rect.height - margin - gap;
  const maxHeight = Math.max(above, below);
  if (maxHeight >= 200) {
    return { width, left: centerX, top: above > below ? margin : positions.bottom.top, maxHeight };
  }
  return { width, left: clamp(positions[placement].left, maxLeft), top: clamp(positions[placement].top, maxTop) };
}
