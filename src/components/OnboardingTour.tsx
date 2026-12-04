import { useEffect, useState } from "react";
import type { CSSProperties } from "react";
import type { OnboardingMode, OnboardingPlacement, OnboardingRunMode, OnboardingStep } from "../ui-types";

export function OnboardingTour({
  mode,
  knowledgeModeEnabled = true,
  steps,
  stepIndex,
  onStart,
  onSkip,
  onNext,
  onPrevious
}: {
  mode: OnboardingMode;
  knowledgeModeEnabled?: boolean;
  steps: OnboardingStep[];
  stepIndex: number;
  onStart: (mode: OnboardingRunMode) => void;
  onSkip: () => void;
  onNext: () => void;
  onPrevious: () => void;
}) {
  const step = mode === "brief" || mode === "detailed" ? steps[stepIndex] : null;
  const [targetRect, setTargetRect] = useState<{ top: number; left: number; width: number; height: number } | null>(null);
  const [targetMissing, setTargetMissing] = useState(false);

  useEffect(() => {
    if (!step?.targetId || typeof window === "undefined") {
      setTargetRect(null);
      setTargetMissing(false);
      return;
    }
    let cancelled = false;
    const updateTarget = (scrollIntoView = false) => {
      const target = document.querySelector<HTMLElement>(`[data-tour-id="${step.targetId}"]`);
      if (!target) {
        if (!cancelled) {
          setTargetRect(null);
          setTargetMissing(true);
        }
        return;
      }
      if (scrollIntoView) {
        target.scrollIntoView({ block: "center", inline: "center", behavior: "smooth" });
      }
      const rect = target.getBoundingClientRect();
      if (!cancelled) {
        setTargetMissing(false);
        setTargetRect({
          top: rect.top,
          left: rect.left,
          width: rect.width,
          height: rect.height
        });
      }
    };
    const first = window.setTimeout(() => updateTarget(true), 80);
    const second = window.setTimeout(() => updateTarget(false), 360);
    const handleViewportChange = () => updateTarget(false);
    window.addEventListener("resize", handleViewportChange);
    window.addEventListener("scroll", handleViewportChange, true);
    return () => {
      cancelled = true;
      window.clearTimeout(first);
      window.clearTimeout(second);
      window.removeEventListener("resize", handleViewportChange);
      window.removeEventListener("scroll", handleViewportChange, true);
    };
  }, [step?.id, step?.targetId]);

  useEffect(() => {
    if (!mode || mode === "intro") {
      return;
    }
    const handleKeyDown = (event: KeyboardEvent) => {
      if (event.key === "Escape") {
        event.preventDefault();
        onSkip();
      } else if (event.key === "ArrowRight") {
        event.preventDefault();
        onNext();
      } else if (event.key === "ArrowLeft") {
        event.preventDefault();
        onPrevious();
      }
    };
    window.addEventListener("keydown", handleKeyDown);
    return () => window.removeEventListener("keydown", handleKeyDown);
  }, [mode, onNext, onPrevious, onSkip]);

  if (!mode) {
    return null;
  }

  if (mode === "intro") {
    return (
      <div className="onboarding-layer onboarding-intro-layer" role="dialog" aria-modal="true" aria-label="新手指引">
        <section className="onboarding-welcome-card">
          <div className="onboarding-welcome-heading">
            <span>欢迎使用</span>
            <h2>艾瑞德新手指引</h2>
            <p>{knowledgeModeEnabled ? "这个平台覆盖文献导入、PDF 精读、批注翻译、AI 问答、知识库、外部发现和研究主题。你可以选择完整了解，也可以只看最常用流程。" : "基础阅读模式覆盖文献导入、外部发现、PDF 精读、批注翻译、单篇问答和阅读报告。你可以选择完整了解，也可以只看最常用流程。"}</p>
          </div>
          <div className="onboarding-choice-grid">
            <button className="onboarding-choice-card primary" type="button" onClick={() => onStart("detailed")}>
              <strong>详细版</strong>
              <span>{knowledgeModeEnabled ? "完整介绍平台功能，包含发现、研究主题、设置、知识库、阅读器和报告。" : "完整介绍基础阅读模式，包含发现、文献管理、设置、阅读器、问答和报告。"}</span>
            </button>
            <button className="onboarding-choice-card" type="button" onClick={() => onStart("brief")}>
              <strong>简短版</strong>
              <span>只介绍最高频流程：导入文献、筛选、打开阅读、翻译批注、问答和设置。</span>
            </button>
            <button className="onboarding-choice-card quiet" type="button" onClick={onSkip}>
              <strong>跳过指引</strong>
              <span>直接进入工作台；后续可在设置中重新播放新手指引。</span>
            </button>
          </div>
        </section>
      </div>
    );
  }

  if (!step) {
    return null;
  }

  const total = steps.length;
  const isLast = stepIndex >= total - 1;
  const cardStyle = onboardingCardStyle(targetRect, step.placement ?? "bottom");
  const highlightStyle = targetRect
    ? {
        top: targetRect.top - 7,
        left: targetRect.left - 7,
        width: targetRect.width + 14,
        height: targetRect.height + 14
      }
    : undefined;
  const progress = Math.round(((stepIndex + 1) / total) * 100);

  return (
    <div className="onboarding-layer" role="dialog" aria-modal="true" aria-label="新手指引步骤">
      {!targetRect && <div className="onboarding-center-scrim" aria-hidden="true" />}
      {highlightStyle && <div className="onboarding-highlight" style={highlightStyle} aria-hidden="true" />}
      <section className={`onboarding-card ${targetRect ? "" : "centered"}`} style={cardStyle}>
        <div className="onboarding-step-meta">
          <span>{mode === "detailed" ? "详细版" : "简短版"}</span>
          <span>
            {stepIndex + 1} / {total}
          </span>
        </div>
        <h2>{step.title}</h2>
        <p>{step.body}</p>
        {targetMissing && step.targetId && (
          <small className="onboarding-missing-note">
            当前区域暂时不可见，可能需要先导入或打开论文；你仍然可以继续下一步。
          </small>
        )}
        <div className="onboarding-progress" aria-hidden="true">
          <span style={{ width: `${progress}%` }} />
        </div>
        <footer className="onboarding-actions">
          <button type="button" onClick={onSkip}>
            跳过
          </button>
          <div>
            <button type="button" onClick={onPrevious} disabled={stepIndex === 0}>
              上一步
            </button>
            <button className="primary-action" type="button" onClick={onNext}>
              {isLast ? "完成" : "下一步"}
            </button>
          </div>
        </footer>
      </section>
    </div>
  );
}

export function onboardingCardStyle(
  rect: { top: number; left: number; width: number; height: number } | null,
  placement: OnboardingPlacement
): CSSProperties {
  if (!rect || typeof window === "undefined" || placement === "center") {
    return {};
  }
  const width = Math.min(380, window.innerWidth - 32);
  const gap = 16;
  const clamp = (value: number, min: number, max: number) => Math.min(Math.max(value, min), max);
  const centeredLeft = clamp(rect.left + rect.width / 2 - width / 2, 16, window.innerWidth - width - 16);
  const centeredTop = clamp(rect.top + rect.height / 2 - 140, 16, window.innerHeight - 300);
  if (placement === "right") {
    const right = rect.left + rect.width;
    const left = right + gap + width <= window.innerWidth ? right + gap : centeredLeft;
    return { width, left, top: centeredTop };
  }
  if (placement === "left") {
    const left = rect.left - gap - width >= 0 ? rect.left - gap - width : centeredLeft;
    return { width, left, top: centeredTop };
  }
  if (placement === "top") {
    const top = rect.top - gap - 250 >= 0 ? rect.top - gap - 250 : rect.top + rect.height + gap;
    return { width, left: centeredLeft, top: clamp(top, 16, window.innerHeight - 300) };
  }
  const top = rect.top + rect.height + gap + 260 <= window.innerHeight ? rect.top + rect.height + gap : rect.top - gap - 250;
  return { width, left: centeredLeft, top: clamp(top, 16, window.innerHeight - 300) };
}
